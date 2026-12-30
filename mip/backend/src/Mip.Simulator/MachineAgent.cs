using System.Buffers;
using System.Net.Security;
using System.Reflection;
using System.Security.Cryptography.X509Certificates;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading.Channels;
using Mip.Devices;
using Mip.Domain;
using MQTTnet;
using MQTTnet.Protocol;

namespace Mip.Simulator;

public sealed class AgentOptions
{
    public string BrokerHost { get; set; } = "mosquitto";
    public int BrokerPort { get; set; } = 8883;
    public string CaCertificateFile { get; set; } = "/run/secrets/mip-ca.crt";
    public string Namespace { get; set; } = "mip.assets";
    public string DefinitionsPath { get; set; } = "/app/definitions/machines";
    /// <summary>One file per machine, named after its ID, with the agent's MQTT password.</summary>
    public string CredentialsPath { get; set; } = "/run/devices";
    public string StatePath { get; set; } = "/data";
}

/// <summary>
/// The machine-side agent: reads devices through their adapters and reports what changed, and passes on requests. One
/// outbound MQTT connection, no open ports, no database. Only the devices behind it are simulated.
/// </summary>
public sealed partial class MachineAgent : IAsyncDisposable
{
    private static readonly TimeSpan TelemetryHeartbeat = TimeSpan.FromSeconds(10);
    private const double Deadband = 0.005;

    private sealed class Device(IDeviceAdapter adapter)
    {
        public readonly IDeviceAdapter Adapter = adapter;
        public readonly Channel<DeviceCommand> Requests = Channel.CreateUnbounded<DeviceCommand>();
        public readonly Dictionary<string, JsonObject> Reported = [];
        public DateTimeOffset LastFull, LastTelemetry;
        public volatile ExecutionReport? Execution;
    }

    private sealed record AgentMemory
    {
        public Dictionary<string, SimulatedDeviceMemory> Devices { get; init; } = [];
        public List<string> HandledOperations { get; init; } = [];
    }

    private readonly MachineDefinition _machine;
    private readonly AgentOptions _options;
    private readonly TimeProvider _time;
    private readonly ILogger _logger;
    private readonly Dictionary<string, Device> _devices;
    private readonly List<string> _handled = [];
    private readonly IMqttClient _client = new MqttClientFactory().CreateMqttClient();
    private readonly SemaphoreSlim _wake = new(0, 1);
    private readonly SemaphoreSlim _publishing = new(1, 1);
    private DateTimeOffset _connectedSince, _lastAgentReport;
    private string? _savedMemory;

    public MachineAgent(MachineDefinition machine, AgentOptions options, DeviceAdapterRegistry adapters, TimeProvider time, ILogger logger)
    {
        (_machine, _options, _time, _logger) = (machine, options, time, logger);
        _devices = machine.Components.ToDictionary(c => c.Id, c => new Device(adapters.Create(machine, c)));
        LoadMemory();
        _client.ApplicationMessageReceivedAsync += e => { Receive(e.ApplicationMessage.Payload.ToArray()); return Task.CompletedTask; };
    }

    public Task RunAsync(CancellationToken ct) => Task.WhenAll(_devices.Values.Select(d => HandleRequestsAsync(d, ct)).Append(ReportAsync(ct)).Append(ConnectAsync(ct)));

    // --- connection ---------------------------------------------------------------------------------------------------

    private async Task ConnectAsync(CancellationToken ct)
    {
        var password = (await File.ReadAllTextAsync(Path.Combine(_options.CredentialsPath, _machine.Id), ct)).Trim();
        var trust = new X509ChainPolicy { TrustMode = X509ChainTrustMode.CustomRootTrust, RevocationMode = X509RevocationMode.NoCheck };
        trust.CustomTrustStore.ImportFromPemFile(_options.CaCertificateFile);
        var settings = new MqttClientOptionsBuilder().WithProtocolVersion(MQTTnet.Formatter.MqttProtocolVersion.V500)
            .WithTcpServer(_options.BrokerHost, _options.BrokerPort)
            .WithTlsOptions(t => t.WithCertificateValidationHandler(c => Validate(c, trust)))
            .WithClientId($"agent-{_machine.Id}").WithCredentials(_machine.Id, password)
            // The broker keeps requests while the agent is away, and announces when it disappears without saying goodbye.
            .WithCleanStart(false).WithSessionExpiryInterval(14 * 24 * 3600).WithKeepAlivePeriod(TimeSpan.FromSeconds(10))
            .WithWillTopic(TwinProtocol.UpTopic(_machine.Id)).WithWillPayload(AgentReport(false)).WithWillQualityOfServiceLevel(MqttQualityOfServiceLevel.AtLeastOnce)
            .Build();

        var failures = 0;
        while (!ct.IsCancellationRequested)
        {
            if (!_client.IsConnected)
            {
                try
                {
                    await _client.ConnectAsync(settings, ct);
                    await _client.SubscribeAsync(new MqttClientSubscribeOptionsBuilder().WithTopicFilter(TwinProtocol.DownTopic(_machine.Id) + "/#", MqttQualityOfServiceLevel.AtLeastOnce).Build(), ct);
                    // The twin may have missed anything while the agent was away: report everything again.
                    foreach (var d in _devices.Values) d.LastFull = default;
                    _lastAgentReport = default;
                    _connectedSince = _time.GetUtcNow();
                    failures = 0;
                    LogConnected(_machine.Id);
                }
                catch (Exception e) when (!ct.IsCancellationRequested)
                {
                    failures++;
                    LogConnectFailed(_machine.Id, e.Message);
                }
            }
            var pause = failures == 0 ? TimeSpan.FromSeconds(1) : TimeSpan.FromSeconds(Math.Min(30, Math.Pow(2, Math.Min(failures, 5))));
            await Task.Delay(pause, _time, ct).ConfigureAwait(ConfigureAwaitOptions.SuppressThrowing);
        }
        if (!_client.IsConnected) return;
        try
        {
            await PublishAsync(_machine.Id, AgentReport(false), MqttQualityOfServiceLevel.AtLeastOnce, CancellationToken.None);
            await _client.DisconnectAsync();
        }
        catch (Exception e) { LogConnectFailed(_machine.Id, e.Message); }
    }

    private static bool Validate(MqttClientCertificateValidationEventArgs c, X509ChainPolicy trust)
    {
        if ((c.SslPolicyErrors & ~SslPolicyErrors.RemoteCertificateChainErrors) != 0) return false;   // wrong name or no certificate
        using var chain = new X509Chain { ChainPolicy = trust };
        return chain.Build(X509CertificateLoader.LoadCertificate(c.Certificate.GetRawCertData()));
    }

    private byte[] AgentReport(bool connected) => TwinProtocol.Report(_options.Namespace, _machine.Id, new Dictionary<string, JsonObject>
    {
        [TwinFeatures.Agent] = new()
        {
            ["connected"] = connected, ["version"] = Assembly.GetExecutingAssembly().GetName().Version!.ToString(3),
            // The last will is written before the connection exists, so it cannot know when the connection ended.
            ["since"] = connected ? _connectedSince.ToString("O") : null, ["simulated"] = true,
        },
    });

    private async Task PublishAsync(string deviceId, byte[] payload, MqttQualityOfServiceLevel qos, CancellationToken ct) =>
        await _client.PublishAsync(new MqttApplicationMessageBuilder().WithTopic(TwinProtocol.UpTopic(deviceId)).WithPayload(payload).WithQualityOfServiceLevel(qos)
            .WithContentType("application/vnd.eclipse.ditto+json").Build(), ct);

    // --- reporting ----------------------------------------------------------------------------------------------------

    private async Task ReportAsync(CancellationToken ct)
    {
        var last = _time.GetTimestamp();
        while (!ct.IsCancellationRequested)
        {
            var now = _time.GetTimestamp();
            StepSimulation(_time.GetElapsedTime(last, now));
            last = now;
            try { await ReportAgentAsync(ct); }
            catch (Exception e) when (!ct.IsCancellationRequested) { LogReportFailed(_machine.Id, e.Message); }
            foreach (var device in _devices.Values)
            {
                try { await ReportAsync(device, ct); }
                catch (Exception e) when (!ct.IsCancellationRequested)
                {
                    device.LastFull = default;   // unknown what arrived: send everything next time
                    LogReportFailed(device.Adapter.Definition.Id, e.Message);
                }
            }
            SaveMemory();
            await ((Task)_wake.WaitAsync(TelemetryInterval(), ct)).ConfigureAwait(ConfigureAwaitOptions.SuppressThrowing);
        }
    }

    /// <summary>
    /// Everything is reported again now and then, so that the twin recovers from lost messages by itself: often after
    /// connecting (a new machine's twins may not exist yet), seldom later.
    /// </summary>
    private TimeSpan FullReportInterval => TimeSpan.FromSeconds(_time.GetUtcNow() - _connectedSince < TimeSpan.FromMinutes(1) ? 5 : 30);

    private async Task ReportAgentAsync(CancellationToken ct)
    {
        var now = _time.GetUtcNow();
        if (!_client.IsConnected || now - _lastAgentReport < FullReportInterval) return;
        await PublishAsync(_machine.Id, AgentReport(true), MqttQualityOfServiceLevel.AtLeastOnce, ct);
        _lastAgentReport = now;
    }

    private TimeSpan TelemetryInterval()
    {
        var controller = _devices[_machine.Components.Single(c => c.Type == ComponentType.MainController).Id];
        var value = controller.Reported.GetValueOrDefault(TwinFeatures.Configuration)?["values"]?["telemetryIntervalMs"] as JsonValue;
        return TimeSpan.FromMilliseconds(Math.Clamp(value is null ? 1000 : ConfigurationValidator.AsNumber(value) ?? 1000, 250, 10000));
    }

    private void StepSimulation(TimeSpan elapsed)
    {
        foreach (var (id, device) in _devices)
        {
            if (device.Adapter is not SimulatedDevice simulated) continue;
            var missing = _machine.FindComponent(id)!.Dependencies.FirstOrDefault(d => d.Required && !CanOperate(d.ComponentId, []));
            simulated.SetBlockedBy(missing is null ? null : _machine.FindComponent(missing.ComponentId)!.Name);
            simulated.Tick(elapsed);
        }
    }

    private bool CanOperate(string componentId, HashSet<string> visited) => !visited.Add(componentId)
        || (_devices[componentId].Adapter is not SimulatedDevice { CanSupportOthers: false }
            && _machine.FindComponent(componentId)!.Dependencies.Where(d => d.Required).All(d => CanOperate(d.ComponentId, visited)));

    private async Task ReportAsync(Device device, CancellationToken ct)
    {
        if (!_client.IsConnected) return;
        await _publishing.WaitAsync(ct);
        try
        {
            var now = _time.GetUtcNow();
            var full = now - device.LastFull > FullReportInterval;
            var changes = new Dictionary<string, JsonObject>();
            foreach (var (feature, state) in await ReadStateAsync(device, ct))
            {
                var before = full ? Nullable(feature) : device.Reported.GetValueOrDefault(feature) ?? Nullable(feature);
                if (feature == TwinFeatures.Telemetry && !full && now - device.LastTelemetry < TelemetryHeartbeat && !IsNoticeable(before, state)) continue;
                if (TwinProtocol.Difference(before, state) is not { } patch) continue;
                changes[feature] = patch;
                device.Reported[feature] = state;
                if (feature == TwinFeatures.Telemetry) device.LastTelemetry = now;
            }
            if (changes.Count > 0)
            {
                // Telemetry is superseded a second later; everything else has to arrive.
                var qos = changes.Count == 1 && changes.ContainsKey(TwinFeatures.Telemetry) ? MqttQualityOfServiceLevel.AtMostOnce : MqttQualityOfServiceLevel.AtLeastOnce;
                await PublishAsync(DeviceId.For(_machine.Id, device.Adapter.Definition.Id), TwinProtocol.Report(_options.Namespace, DeviceId.For(_machine.Id, device.Adapter.Definition.Id), changes), qos, ct);
            }
            if (full) device.LastFull = now;
        }
        finally { _publishing.Release(); }
    }

    /// <summary>Members that can be absent, as present: a full report then clears them explicitly.</summary>
    private static JsonObject Nullable(string feature) => feature == TwinFeatures.Configuration ? new JsonObject { ["operationId"] = "" } : [];

    private static bool IsNoticeable(JsonObject before, JsonObject after)
    {
        if (before["values"] is not JsonObject a || after["values"] is not JsonObject b) return true;
        return b.Any(v => a[v.Key] is not { } old || Math.Abs(v.Value!.GetValue<double>() - old.GetValue<double>()) > Math.Abs(old.GetValue<double>()) * Deadband);
    }

    private static async Task<Dictionary<string, JsonObject>> ReadStateAsync(Device device, CancellationToken ct)
    {
        static JsonObject Json<T>(T value) => JsonSerializer.SerializeToNode(value, MipJson.Options)!.AsObject();
        var status = await device.Adapter.GetOperationalStateAsync(ct);
        var state = new Dictionary<string, JsonObject> { [TwinFeatures.Status] = Json(status) };
        // Everything else stays as last reported while the device cannot be asked.
        if (status.Connectivity == Connectivity.Online)
        {
            state[TwinFeatures.Identity] = Json(await device.Adapter.GetDeviceInformationAsync(ct));
            state[TwinFeatures.Firmware] = new JsonObject { ["version"] = await device.Adapter.GetFirmwareVersionAsync(ct) };
            state[TwinFeatures.Configuration] = Json(await device.Adapter.GetConfigurationAsync(ct));
            state[TwinFeatures.Telemetry] = Json(await device.Adapter.GetTelemetryAsync(ct));
        }
        if (device.Execution is { } execution) state[TwinFeatures.Execution] = Json(execution);
        return state;
    }

    // --- requests -----------------------------------------------------------------------------------------------------

    private void Receive(byte[] payload)
    {
        if (TwinProtocol.Read(payload) is not { } command) return;
        var (machineId, componentId) = DeviceId.Split(command.DeviceId);
        if (machineId != _machine.Id || componentId is null || !_devices.TryGetValue(componentId, out var device)) return;
        if (command is ScenarioCommand s)
        {
            var name = s.Scenario.Replace("-", "", StringComparison.Ordinal);
            if (!Enum.TryParse<SimulationScenario>(name, true, out var scenario) || device.Adapter is not SimulatedDevice simulated) return;
            LogScenario(scenario, command.DeviceId);
            simulated.Apply(scenario);
            Wake();
            return;
        }
        var operationId = command switch { ConfigureCommand c => c.OperationId, UpdateFirmwareCommand f => f.Target.OperationId, _ => "" };
        lock (_handled)
        {
            // "At least once" can mean twice.
            if (_handled.Contains(operationId)) return;
            _handled.Add(operationId);
            if (_handled.Count > 200) _handled.RemoveAt(0);
        }
        device.Requests.Writer.TryWrite(command);
    }

    private async Task HandleRequestsAsync(Device device, CancellationToken ct)
    {
        try
        {
            await foreach (var command in device.Requests.Reader.ReadAllAsync(ct))
            {
                var progress = new SynchronousProgress(r => { device.Execution = r; Wake(); });
                var operationId = "";
                try
                {
                    switch (command)
                    {
                        case ConfigureCommand c when device.Adapter is IConfigurableDevice configurable:
                            operationId = c.OperationId;
                            await configurable.ApplyConfigurationAsync(c.Values, c.OperationId, progress, ct);
                            break;
                        case UpdateFirmwareCommand f when device.Adapter is IFirmwareUpdatableDevice updatable:
                            operationId = f.Target.OperationId;
                            await updatable.UpdateFirmwareAsync(f.Target, progress, ct);
                            break;
                    }
                }
                catch (Exception e) when (!ct.IsCancellationRequested)
                {
                    LogRequestFailed(e, command.DeviceId);
                    progress.Report(new ExecutionReport { OperationId = operationId, Phase = ExecutionPhase.Failed, Progress = 100, Message = "The device adapter failed.", Timestamp = _time.GetUtcNow() });
                }
            }
        }
        catch (OperationCanceledException) { }
    }

    private void Wake()
    {
        try { _wake.Release(); }
        catch (SemaphoreFullException) { }   // already awake
    }

    private sealed class SynchronousProgress(Action<ExecutionReport> report) : IProgress<ExecutionReport>
    {
        public void Report(ExecutionReport value) => report(value);
    }

    // --- what simulated devices remember ------------------------------------------------------------------------------

    private string MemoryFile => Path.Combine(_options.StatePath, _machine.Id + ".json");

    private void LoadMemory()
    {
        if (!File.Exists(MemoryFile)) return;
        try
        {
            var memory = JsonSerializer.Deserialize<AgentMemory>(File.ReadAllText(MemoryFile), MipJson.Options)!;
            foreach (var (id, m) in memory.Devices) if (_devices.GetValueOrDefault(id)?.Adapter is SimulatedDevice d) d.Restore(m);
            _handled.AddRange(memory.HandledOperations);
        }
        catch (Exception e) when (e is JsonException or IOException) { LogMemoryUnreadable(MemoryFile, e.Message); }
    }

    private void SaveMemory()
    {
        string json;
        lock (_handled)
            json = JsonSerializer.Serialize(new AgentMemory
            {
                Devices = _devices.Where(d => d.Value.Adapter is SimulatedDevice).ToDictionary(d => d.Key, d => ((SimulatedDevice)d.Value.Adapter).Memory), HandledOperations = [.. _handled],
            }, MipJson.Options);
        if (json == _savedMemory) return;
        try
        {
            File.WriteAllText(MemoryFile + ".tmp", json);
            File.Move(MemoryFile + ".tmp", MemoryFile, overwrite: true);
            _savedMemory = json;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { LogMemoryUnreadable(MemoryFile, e.Message); _savedMemory = json; }
    }

    public async ValueTask DisposeAsync()
    {
        foreach (var d in _devices.Values) await d.Adapter.DisposeAsync();
        _client.Dispose();
    }

    [LoggerMessage(LogLevel.Information, "Agent of {MachineId} connected")]
    private partial void LogConnected(string machineId);
    [LoggerMessage(LogLevel.Warning, "Agent of {MachineId} has no connection to the broker: {Problem}")]
    private partial void LogConnectFailed(string machineId, string problem);
    [LoggerMessage(LogLevel.Warning, "Could not report {ComponentId}: {Problem}")]
    private partial void LogReportFailed(string componentId, string problem);
    [LoggerMessage(LogLevel.Information, "Scenario {Scenario} on {DeviceId}")]
    private partial void LogScenario(SimulationScenario scenario, string deviceId);
    [LoggerMessage(LogLevel.Error, "A request to {DeviceId} failed")]
    private partial void LogRequestFailed(Exception e, string deviceId);
    [LoggerMessage(LogLevel.Warning, "Cannot use the simulator's state file {File}: {Problem}")]
    private partial void LogMemoryUnreadable(string file, string problem);
}
