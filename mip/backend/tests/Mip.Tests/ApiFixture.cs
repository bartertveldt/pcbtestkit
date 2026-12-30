using System.Collections.Concurrent;
using System.Net.Http.Json;
using System.Text.Json.Nodes;
using System.Threading.Channels;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Mip.Application.Audit;
using Mip.Application.Files;
using Mip.Application.Machines;
using Mip.Application.Operations;
using Mip.Application.Security;
using Mip.Application.Twins;
using Mip.Domain;
using Mip.Infrastructure.Mongo;

namespace Mip.Tests;

/// <summary>
/// A second implementation of the twin backend. That the whole application runs on it unchanged is the proof that nothing
/// above the two interfaces depends on Ditto.
/// </summary>
public sealed class InMemoryTwins : ITwinRepository, ITwinEventSource
{
    private readonly Lock _gate = new();
    private readonly Dictionary<string, (long Revision, JsonObject State)> _twins = [];
    private Channel<TwinStreamItem> _stream = Channel.CreateUnbounded<TwinStreamItem>();
    public volatile bool IsDown;
    /// <summary>What happens around storing a desired state: before it (a slow backend) and after it (a lost answer).</summary>
    public Func<Task>? BeforeMerge, AfterMerge;
    public readonly ConcurrentQueue<(string DeviceId, string Subject, string Payload)> Messages = [];

    public void Stop() { IsDown = true; _stream.Writer.TryComplete(new TwinUnavailableException("The test stopped the twin backend.")); }
    public void Start() => IsDown = false;
    private void Check() { if (IsDown) throw new TwinUnavailableException("The test stopped the twin backend."); }

    public JsonObject? State(string id) { lock (_gate) return _twins.TryGetValue(id, out var t) ? (JsonObject)t.State.DeepClone() : null; }

    /// <summary>What a device does: report one feature.</summary>
    public void Report(string id, string feature, object value) => Change(id, TwinAction.Modified, ["features", feature, "reported"], TestData.Json(value));

    private void Change(string id, TwinAction action, string[] path, JsonNode value)
    {
        lock (_gate)
        {
            var (revision, state) = _twins[id];
            _twins[id] = (revision + 1, (JsonObject)JsonChanges.Apply(state, path, action, value)!);
            _stream.Writer.TryWrite(new TwinEvent(id, revision + 1, action, path, value.DeepClone()));
        }
    }

    public Task<IReadOnlyList<TwinEntity>> GetAsync(IReadOnlyCollection<string> ids, CancellationToken ct)
    {
        Check();
        lock (_gate) return Task.FromResult<IReadOnlyList<TwinEntity>>(ids.Where(_twins.ContainsKey).Select(i => new TwinEntity(i, _twins[i].Revision, (JsonObject)_twins[i].State.DeepClone())).ToList());
    }
    public Task<IReadOnlyList<string>> ListDeviceIdsAsync(CancellationToken ct) { Check(); lock (_gate) return Task.FromResult<IReadOnlyList<string>>(_twins.Keys.ToList()); }
    public Task<IReadOnlyList<string>> SearchMachinesAsync(string text, CancellationToken ct)
    {
        Check();
        lock (_gate) return Task.FromResult<IReadOnlyList<string>>(_twins.Where(t => !t.Key.Contains('.') && t.Value.State.ToJsonString().Contains(text, StringComparison.OrdinalIgnoreCase)).Select(t => t.Key).ToList());
    }
    public Task ProvisionAsync(string machineId, IReadOnlyList<RegistryEntry> entries, CancellationToken ct)
    {
        Check();
        lock (_gate)
            foreach (var e in entries)
                if (_twins.ContainsKey(e.DeviceId)) Change(e.DeviceId, TwinAction.Modified, ["registry"], e.Registry);
                else
                {
                    _twins[e.DeviceId] = (1, new JsonObject { ["registry"] = e.Registry.DeepClone(), ["features"] = new JsonObject() });
                    _stream.Writer.TryWrite(new TwinEvent(e.DeviceId, 1, TwinAction.Created, [], _twins[e.DeviceId].State.DeepClone()));
                }
        return Task.CompletedTask;
    }
    public Task RemoveAsync(IReadOnlyCollection<string> ids, CancellationToken ct) { Check(); lock (_gate) foreach (var i in ids) _twins.Remove(i); return Task.CompletedTask; }
    public async Task MergeDesiredAsync(string id, string feature, JsonObject desired, CancellationToken ct)
    {
        Check();
        if (BeforeMerge is not null) await BeforeMerge();
        ct.ThrowIfCancellationRequested();
        Change(id, TwinAction.Merged, ["features", feature, "desired"], desired);
        if (AfterMerge is not null) await AfterMerge();
    }
    public Task SendMessageAsync(string id, string subject, JsonNode payload, CancellationToken ct) { Check(); Messages.Enqueue((id, subject, payload.ToJsonString())); return Task.CompletedTask; }

    public async IAsyncEnumerable<TwinStreamItem> ReadAsync([System.Runtime.CompilerServices.EnumeratorCancellation] CancellationToken ct)
    {
        Check();
        lock (_gate) _stream = Channel.CreateUnbounded<TwinStreamItem>();
        yield return new TwinStreamOpened();
        await foreach (var item in _stream.Reader.ReadAllAsync(ct)) yield return item;
    }
}

public sealed class InMemoryStores : IUserStore, IOperationStore, IDefinitionStore, IAuditStore, ISnapshotStore
{
    private readonly ConcurrentDictionary<string, User> _users = [];
    private readonly ConcurrentDictionary<string, Operation> _operations = [];
    private readonly ConcurrentDictionary<(string, int), DefinitionVersion> _definitions = [];
    private readonly ConcurrentQueue<AuditEntry> _audit = [];

    public Task<User?> FindAsync(string name, CancellationToken ct) => Task.FromResult(_users.GetValueOrDefault(name));
    public Task<IReadOnlyList<User>> ListAsync(CancellationToken ct) => Task.FromResult<IReadOnlyList<User>>(_users.Values.OrderBy(u => u.Name).ToList());
    public Task<bool> TryAddAsync(User user, CancellationToken ct) => Task.FromResult(_users.TryAdd(user.Name, user));
    public Task UpdateAsync(User user, CancellationToken ct) { _users[user.Name] = user; return Task.CompletedTask; }

    public Task SaveAsync(Operation operation, CancellationToken ct) { _operations[operation.Id] = operation; return Task.CompletedTask; }
    public Task<IReadOnlyList<Operation>> QueryAsync(OperationQuery q, CancellationToken ct) => Task.FromResult<IReadOnlyList<Operation>>(_operations.Values
        .Where(o => (q.MachineId is null || o.MachineId == q.MachineId) && (q.ComponentId is null || o.ComponentId == q.ComponentId) && (q.Kind is null || o.Kind == q.Kind))
        .OrderByDescending(o => o.RequestedAt).Take(q.Limit).ToList());
    public Task<IReadOnlyList<Operation>> LoadOpenAsync(CancellationToken ct) => Task.FromResult<IReadOnlyList<Operation>>(_operations.Values.Where(o => !o.IsFinished).ToList());

    public Task<IReadOnlyList<DefinitionVersion>> LoadCurrentAsync(CancellationToken ct) =>
        Task.FromResult<IReadOnlyList<DefinitionVersion>>(_definitions.Values.GroupBy(d => d.Definition.Id).Select(g => g.MaxBy(d => d.Version)!).ToList());
    public Task<bool> TryAddAsync(DefinitionVersion v, CancellationToken ct) => Task.FromResult(_definitions.TryAdd((v.Definition.Id, v.Version), v));
    public Task<IReadOnlyList<DefinitionVersionInfo>> HistoryAsync(string id, CancellationToken ct) => Task.FromResult<IReadOnlyList<DefinitionVersionInfo>>(
        _definitions.Values.Where(d => d.Definition.Id == id).OrderByDescending(d => d.Version).Select(d => new DefinitionVersionInfo(d.Version, d.SavedAt, d.SavedBy, d.Comment)).ToList());

    public Task AppendAsync(AuditEntry entry, CancellationToken ct) { _audit.Enqueue(entry); return Task.CompletedTask; }
    public Task<IReadOnlyList<AuditEntry>> QueryAsync(AuditQuery q, CancellationToken ct) => Task.FromResult<IReadOnlyList<AuditEntry>>(_audit.Reverse()
        .Where(e => (q.MachineId is null || e.MachineId == q.MachineId) && (q.Action is null || e.Action == q.Action) && (q.Actor is null || e.Actor == q.Actor)).Take(q.Limit).ToList());

    public Task<IReadOnlyList<TwinSnapshot>> LoadAsync(CancellationToken ct) => Task.FromResult<IReadOnlyList<TwinSnapshot>>([]);
    public Task SaveAsync(IReadOnlyCollection<TwinSnapshot> snapshots, CancellationToken ct) => Task.CompletedTask;
    public Task RemoveAsync(IReadOnlyCollection<string> deviceIds, CancellationToken ct) => Task.CompletedTask;
}

public sealed class FakeKicad : IKicadService
{
    public bool IsConfigured => true;
    public Func<string, IReadOnlyDictionary<string, byte[]>> Answer = _ => new Dictionary<string, byte[]> { ["result.json"] = "{}"u8.ToArray(), ["board-front.svg"] = "<svg/>"u8.ToArray(), ["../../escape.svg"] = "x"u8.ToArray() };
    public Task<IReadOnlyDictionary<string, byte[]>> ConvertAsync(string fileName, Stream content, CancellationToken ct) => Task.FromResult(Answer(fileName));
}

/// <summary>The real application with only the databases and the twin backend replaced.</summary>
public sealed class ApiFixture : WebApplicationFactory<Program>
{
    public const string Machine = "filling-line-01", Password = "a long test password";
    public readonly InMemoryTwins Twins = new();
    public readonly InMemoryStores Stores = new();
    public readonly FakeKicad Kicad = new();
    public readonly string FilesPath = Directory.CreateTempSubdirectory("mip-test").FullName;

    public override async ValueTask DisposeAsync()
    {
        await base.DisposeAsync();
        Directory.Delete(FilesPath, true);
    }

    protected override void ConfigureWebHost(IWebHostBuilder builder)
    {
        builder.UseEnvironment("Production");
        foreach (var (key, value) in new Dictionary<string, string>
        {
            ["Mip:DefinitionsPath"] = TestData.DefinitionsPath, ["Mip:FilesPath"] = FilesPath, ["Mip:SeedDemoUsers"] = "true", ["Mip:EnableSimulation"] = "true",
            ["Mip:Bootstrap:AdminPassword"] = Password, ["Mip:Bootstrap:EngineerPassword"] = Password, ["Mip:Bootstrap:OperatorPassword"] = Password, ["Mip:Bootstrap:ViewerPassword"] = Password,
            ["Logging:LogLevel:Default"] = "Error", ["Logging:LogLevel:Microsoft.Hosting.Lifetime"] = "Error", ["Logging:LogLevel:Mip"] = "Error",
            ["Ditto:Reader:Password"] = "unused", ["Ditto:Service:Password"] = "unused", ["Ditto:Provisioner:Password"] = "unused",
        }) builder.UseSetting(key, value);
        builder.ConfigureTestServices(s =>
        {
            s.RemoveAll<MongoContext>();
            s.AddSingleton<IUserStore>(Stores).AddSingleton<IOperationStore>(Stores).AddSingleton<IDefinitionStore>(Stores).AddSingleton<IAuditStore>(Stores)
                .AddSingleton<ISnapshotStore>(Stores).AddSingleton<ITwinRepository>(Twins).AddSingleton<ITwinEventSource>(Twins)
                .AddSingleton<IKicadService>(Kicad);
        });
    }

    public HttpClient Anonymous(bool withHeader = true)
    {
        var client = CreateClient(new WebApplicationFactoryClientOptions { BaseAddress = new Uri("https://localhost"), AllowAutoRedirect = false });
        if (withHeader) client.DefaultRequestHeaders.Add("X-MIP-Request", "1");
        return client;
    }

    public async Task<HttpClient> SignInAsync(string user)
    {
        var client = Anonymous();
        (await client.PostAsJsonAsync("/api/v1/auth/login", new { userName = user, password = Password })).EnsureSuccessStatusCode();
        return client;
    }

    /// <summary>Everything a machine's agent reports when it starts.</summary>
    public async Task BringOnlineAsync(string machineId = Machine)
    {
        await Until(() => Services.GetRequiredService<TwinStore>().Link.State == TwinLinkState.Connected);
        var machine = Services.GetRequiredService<DefinitionService>().Get(machineId).Definition;
        Twins.Report(machineId, TwinFeatures.Agent, new AgentState { Connected = true, Version = "test", Since = DateTimeOffset.UtcNow });
        foreach (var c in machine.Components) ReportComponent(machineId, c);
        await Until(() => machine.Components.All(c => Services.GetRequiredService<TwinStore>().Find(DeviceId.For(machineId, c.Id))?.Status is { Connectivity: Connectivity.Online }));
    }

    public void ReportComponent(string machineId, ComponentDefinition c, string? firmware = null)
    {
        var id = DeviceId.For(machineId, c.Id);
        Twins.Report(id, TwinFeatures.Identity, new DeviceIdentity { Manufacturer = c.Manufacturer, Model = c.Model, SerialNumber = c.SerialNumber, HardwareRevision = c.HardwareRevision, Simulated = true });
        Twins.Report(id, TwinFeatures.Firmware, new { version = firmware ?? c.FirmwareVersion });
        Twins.Report(id, TwinFeatures.Configuration, new ConfigurationState { Values = c.Configuration.ToDictionary(p => p.Key, p => p.Default) });
        Twins.Report(id, TwinFeatures.Telemetry, new DeviceTelemetry { Timestamp = DateTimeOffset.UtcNow, Values = c.Telemetry.ToDictionary(s => s.Key, s => s.Nominal) });
        Twins.Report(id, TwinFeatures.Status, new DeviceStatus { Connectivity = Connectivity.Online, Operational = OperationalState.Running, Health = HealthState.Ok });
    }

    public void Execute(string componentId, string operationId, ExecutionPhase phase, int progress = 0, ChecksumResult checksum = default, string? message = null) =>
        Twins.Report(DeviceId.For(Machine, componentId), TwinFeatures.Execution, new ExecutionReport { OperationId = operationId, Phase = phase, Progress = progress, Checksum = checksum, Message = message, Timestamp = DateTimeOffset.UtcNow });

    public static async Task Until(Func<bool> condition) => await Until(() => Task.FromResult(condition()));
    public static async Task Until(Func<Task<bool>> condition)
    {
        var end = Environment.TickCount64 + 10_000;
        while (!await condition())
        {
            Assert.True(Environment.TickCount64 < end, "Waited 10 s in vain.");
            await Task.Delay(20);
        }
    }
}
