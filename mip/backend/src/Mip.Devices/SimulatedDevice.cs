using System.Text.Json.Nodes;
using Mip.Domain;

namespace Mip.Devices;

/// <summary>What a simulated device keeps when it "loses power" (the simulator restarts).</summary>
public sealed record SimulatedDeviceMemory
{
    public required DeviceIdentity Identity { get; init; }
    public required string FirmwareVersion { get; init; }
    public required ConfigurationState Configuration { get; init; }
    /// <summary>Null in memories from before devices could wear.</summary>
    public IReadOnlyList<Wear>? Wear { get; init; }
}

public enum SimulationScenario
{
    Disconnect, Reconnect, TemperatureWarning, Fault, Recover, ReplaceComponent, LocalConfigurationChange, CorruptNextFirmware, Wear, Maintain
}

public sealed class SimulatedAdapterFactory(TimeProvider time, int? seed = null) : IDeviceAdapterFactory
{
    private int _created;

    /// <summary>Durations of the simulated steps are multiplied by this; tests use a small value.</summary>
    public double TimeScale { get; init; } = 1;

    public SimulatedPast Past { get; init; } = new();

    public bool Supports(ComponentDefinition component) => component.Simulated;

    public IDeviceAdapter Create(MachineDefinition machine, ComponentDefinition component) =>
        new SimulatedDevice(component, time, new Random(seed is { } s ? s + _created++ : Random.Shared.Next()), TimeScale, Past.Of(machine.Id, component.Id, time.GetUtcNow()));
}

/// <summary>
/// A device that exists only in memory. It behaves like hardware where it matters for the platform: values move gradually,
/// a command takes time, can fail, and waits while the device is disconnected.
/// </summary>
public sealed class SimulatedDevice : IDeviceAdapter, IConfigurableDevice, IFirmwareUpdatableDevice
{
    private readonly Lock _gate = new();
    private readonly TimeProvider _time;
    private readonly Random _random;
    private readonly double _timeScale;
    private readonly Dictionary<string, double> _values = [];
    private readonly Dictionary<string, DeviceError> _errors = [];
    private DeviceIdentity _identity;
    private string _firmware;
    private ConfigurationState _configuration;
    private bool _connected = true, _overheating, _updating, _corruptNext;
    private string? _blockedBy;
    private IReadOnlyList<Wear> _wear;
    private TaskCompletionSource _connection = Completed();

    public SimulatedDevice(ComponentDefinition definition, TimeProvider time, Random random, double timeScale = 1, IReadOnlyList<Wear>? wear = null)
    {
        _wear = wear ?? [];
        Definition = definition;
        _time = time;
        _random = random;
        _timeScale = timeScale;
        _identity = new DeviceIdentity
        {
            Manufacturer = definition.Manufacturer, Model = definition.Model, SerialNumber = definition.SerialNumber,
            HardwareRevision = definition.HardwareRevision, Simulated = true,
        };
        _firmware = definition.FirmwareVersion;
        _configuration = new ConfigurationState { Values = definition.Configuration.ToDictionary(p => p.Key, p => p.Default) };
        foreach (var s in definition.Telemetry) _values[s.Key] = Noisy(s.Nominal);
    }

    public ComponentDefinition Definition { get; }

    public SimulatedDeviceMemory Memory
    {
        get { lock (_gate) return new SimulatedDeviceMemory { Identity = _identity, FirmwareVersion = _firmware, Configuration = _configuration, Wear = _wear }; }
    }

    public void Restore(SimulatedDeviceMemory memory)
    {
        lock (_gate)
        {
            _identity = memory.Identity;
            _firmware = memory.FirmwareVersion;
            _wear = memory.Wear ?? _wear;
            // Parameters may have been added to the definition since the memory was written.
            var values = Definition.Configuration.ToDictionary(p => p.Key, p => memory.Configuration.Values.GetValueOrDefault(p.Key) ?? p.Default);
            _configuration = memory.Configuration with { Values = values };
        }
    }

    /// <summary>Called by the machine simulation when something this device needs stops or returns.</summary>
    public void SetBlockedBy(string? componentName) { lock (_gate) _blockedBy = componentName; }

    public bool CanSupportOthers { get { lock (_gate) return _connected && !_updating && !HasFault; } }

    private bool HasFault => _errors.Values.Any(e => e.Severity == Severity.Error);

    /// <summary>Moves the physics on by one step.</summary>
    public void Tick(TimeSpan elapsed)
    {
        lock (_gate)
        {
            var share = 1 - Math.Exp(-elapsed.TotalSeconds / (4 * _timeScale));
            var stopped = !_connected || _updating || HasFault || _blockedBy is not null;
            foreach (var signal in Definition.Telemetry)
            {
                var target = Target(signal, stopped);
                _values[signal.Key] += (Noisy(target) - _values[signal.Key]) * share;
                CheckLimits(signal, _values[signal.Key]);
            }
        }
    }

    private double Target(SignalDefinition signal, bool stopped)
    {
        if (signal.Unit == "°C" && _overheating && signal.WarnAbove is { } warn) return warn + ((signal.ErrorAbove ?? warn * 1.2) - warn) * 0.4;
        if (stopped && signal.Unit == "°C") return 22 + (signal.Nominal - 22) * 0.5;
        if (stopped && signal.Unit is ("rpm" or "A" or "m³/h")) return 0;
        return SimulatedPast.Normal(Definition, signal, _configuration.Values) + SimulatedPast.Wandering(Definition, signal, _time.GetUtcNow()) + _wear.Where(w => w.Signal == signal.Key).Sum(w => w.At(_time.GetUtcNow()));
    }

    private void CheckLimits(SignalDefinition signal, double value)
    {
        var code = $"{signal.Key.ToUpperInvariant()}_HIGH";
        var severity = value > signal.ErrorAbove ? Severity.Error : value > signal.WarnAbove ? Severity.Warning : (Severity?)null;
        if (severity is { } s)
        {
            // A trip latches until someone resets it, as on a real drive.
            if (!_errors.TryGetValue(code, out var existing) || existing.Severity < s)
                _errors[code] = new DeviceError(code, $"{signal.Name} is above {(s == Severity.Error ? signal.ErrorAbove : signal.WarnAbove)} {signal.Unit}.", s, _time.GetUtcNow());
        }
        else if (_errors.TryGetValue(code, out var e) && e.Severity == Severity.Warning && value < signal.WarnAbove * 0.97) _errors.Remove(code);
    }

    private double Noisy(double value) => value * (1 + (_random.NextDouble() - 0.5) * 0.03);

    public void Apply(SimulationScenario scenario)
    {
        lock (_gate)
        {
            switch (scenario)
            {
                case SimulationScenario.Disconnect:
                    if (!_connected) return;
                    _connected = false;
                    _connection = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
                    break;
                case SimulationScenario.Reconnect: Reconnect(); break;
                case SimulationScenario.TemperatureWarning: _overheating = true; break;
                case SimulationScenario.Fault:
                    _errors["DEVICE_FAULT"] = new DeviceError("DEVICE_FAULT", "Internal device fault (simulated).", Severity.Error, _time.GetUtcNow());
                    break;
                case SimulationScenario.Recover:
                    _errors.Clear();
                    _overheating = false;
                    Reconnect();
                    break;
                case SimulationScenario.ReplaceComponent:
                    _identity = _identity with { SerialNumber = $"{_identity.SerialNumber.Split("-R")[0]}-R{_random.Next(1000, 9999)}" };
                    _configuration = new ConfigurationState { Values = Definition.Configuration.ToDictionary(p => p.Key, p => p.Default) };
                    _errors.Clear();
                    _overheating = false;
                    _wear = [];
                    Reconnect();
                    break;
                case SimulationScenario.Wear: _wear = SimulatedPast.Example(Definition, _time.GetUtcNow()) is { } wear ? [wear] : []; break;
                case SimulationScenario.Maintain: _wear = []; break;
                case SimulationScenario.LocalConfigurationChange:
                    if (Definition.Configuration.FirstOrDefault(p => p is { Type: ParameterType.Number, ReadOnly: false }) is not { } parameter) return;
                    var current = ConfigurationValidator.AsNumber(_configuration.Values[parameter.Key])!.Value;
                    var changed = Math.Clamp(Math.Round(current * 0.8, 1), parameter.Min ?? double.MinValue, parameter.Max ?? double.MaxValue);
                    _configuration = new ConfigurationState { Values = new Dictionary<string, JsonValue>(_configuration.Values) { [parameter.Key] = JsonValue.Create(changed) } };
                    break;
                case SimulationScenario.CorruptNextFirmware: _corruptNext = true; break;
            }
        }
    }

    private void Reconnect()
    {
        _connected = true;
        _connection.TrySetResult();
    }

    public Task<DeviceIdentity> GetDeviceInformationAsync(CancellationToken ct) { lock (_gate) return Task.FromResult(_identity); }
    public Task<IReadOnlyList<CapabilityDefinition>> GetCapabilitiesAsync(CancellationToken ct) => Task.FromResult(Definition.Capabilities);
    public Task<string> GetFirmwareVersionAsync(CancellationToken ct) { lock (_gate) return Task.FromResult(_firmware); }
    public Task<ConfigurationState> GetConfigurationAsync(CancellationToken ct) { lock (_gate) return Task.FromResult(_configuration); }

    public Task<DeviceTelemetry> GetTelemetryAsync(CancellationToken ct)
    {
        lock (_gate)
            return Task.FromResult(new DeviceTelemetry
            {
                Timestamp = _time.GetUtcNow(),
                Values = _values.ToDictionary(v => v.Key, v => Math.Round(v.Value, Math.Abs(v.Value) >= 100 ? 0 : 1)),
            });
    }

    public Task<IReadOnlyList<DeviceError>> GetDiagnosticsAsync(CancellationToken ct) { lock (_gate) return Task.FromResult(ActiveErrors()); }

    public Task<DeviceStatus> GetOperationalStateAsync(CancellationToken ct)
    {
        lock (_gate)
        {
            // Nobody can ask a disconnected device anything: the agent only knows that it is gone.
            if (!_connected) return Task.FromResult(new DeviceStatus { Connectivity = Connectivity.Offline });
            var errors = ActiveErrors();
            return Task.FromResult(new DeviceStatus
            {
                Connectivity = Connectivity.Online,
                Operational = _updating ? OperationalState.Updating : HasFault ? OperationalState.Fault
                    : _blockedBy is not null ? OperationalState.Stopped : OperationalState.Running,
                Health = HasFault ? HealthState.Error : errors.Any(e => e.Severity == Severity.Warning) ? HealthState.Warning : HealthState.Ok,
                Errors = errors,
            });
        }
    }

    private IReadOnlyList<DeviceError> ActiveErrors() => _errors.Values.OrderByDescending(e => e.Severity).ThenBy(e => e.Code, StringComparer.Ordinal).ToList();

    public async Task ApplyConfigurationAsync(IReadOnlyDictionary<string, JsonValue> values, string operationId, IProgress<ExecutionReport> progress, CancellationToken ct)
    {
        await WaitForConnectionAsync(ct);
        Report(progress, operationId, ExecutionPhase.Received, 0, "The device received the new configuration.");
        await StepAsync(1.0, ct);
        Report(progress, operationId, ExecutionPhase.Applying, 50, "Applying parameters.");
        await StepAsync(1.0, ct);

        // The device checks again: it must not rely on the application having done so.
        var problem = values.Select(v => (v.Key, Problem: Definition.Configuration.FirstOrDefault(p => p.Key == v.Key) is { } p
            ? ConfigurationValidator.Check(p, v.Value) : "unknown parameter")).FirstOrDefault(v => v.Problem is not null);
        if (problem.Problem is not null)
        {
            Report(progress, operationId, ExecutionPhase.Failed, 100, $"The device rejected '{problem.Key}': {problem.Problem}");
            return;
        }
        lock (_gate)
        {
            var merged = new Dictionary<string, JsonValue>(_configuration.Values);
            foreach (var (key, value) in values) merged[key] = value;
            _configuration = new ConfigurationState { Values = merged, OperationId = operationId };
        }
        Report(progress, operationId, ExecutionPhase.Succeeded, 100, "The device applied the configuration.");
    }

    public async Task UpdateFirmwareAsync(DesiredFirmware target, IProgress<ExecutionReport> progress, CancellationToken ct)
    {
        await WaitForConnectionAsync(ct);
        Report(progress, target.OperationId, ExecutionPhase.Received, 0, $"The device accepted the update to {target.Version}.");
        for (var p = 10; p <= 40; p += 10)
        {
            await StepAsync(0.6, ct);
            Report(progress, target.OperationId, ExecutionPhase.Downloading, p, "Downloading the (simulated) image.");
        }
        var image = FirmwareCompatibility.SimulatedImage(Definition.Manufacturer, Definition.Model, target.Version);
        lock (_gate)
        {
            if (_corruptNext) image[^1] ^= 0xFF;
            _corruptNext = false;
        }
        Report(progress, target.OperationId, ExecutionPhase.Verifying, 50, "Checking the image's SHA-256.");
        await StepAsync(1.0, ct);
        if (FirmwareCompatibility.Sha256(image) != target.Sha256)
        {
            Report(progress, target.OperationId, ExecutionPhase.Failed, 100,
                "The image's SHA-256 does not match the release. Nothing was installed; the device keeps its firmware.", ChecksumResult.Mismatched);
            return;
        }
        try
        {
            lock (_gate) _updating = true;
            for (var p = 60; p <= 80; p += 10)
            {
                Report(progress, target.OperationId, ExecutionPhase.Installing, p, "Installing.", ChecksumResult.Matched);
                await StepAsync(0.8, ct);
            }
            Report(progress, target.OperationId, ExecutionPhase.Restarting, 90, "Restarting with the new firmware.", ChecksumResult.Matched);
            await StepAsync(1.5, ct);
            lock (_gate) _firmware = target.Version;
        }
        finally { lock (_gate) _updating = false; }
        Report(progress, target.OperationId, ExecutionPhase.Succeeded, 100, $"The device runs {target.Version}.", ChecksumResult.Matched);
    }

    private void Report(IProgress<ExecutionReport> progress, string operationId, ExecutionPhase phase, int percent, string message, ChecksumResult checksum = default) =>
        progress.Report(new ExecutionReport
        {
            OperationId = operationId, Phase = phase, Progress = percent, Message = message, Checksum = checksum, Timestamp = _time.GetUtcNow(),
        });

    private async Task StepAsync(double seconds, CancellationToken ct)
    {
        await Task.Delay(TimeSpan.FromSeconds(seconds * _timeScale), _time, ct);
        await WaitForConnectionAsync(ct);
    }

    private Task WaitForConnectionAsync(CancellationToken ct) { lock (_gate) return _connection.Task.WaitAsync(ct); }

    private static TaskCompletionSource Completed()
    {
        var source = new TaskCompletionSource();
        source.SetResult();
        return source;
    }

    public ValueTask DisposeAsync() => ValueTask.CompletedTask;
}
