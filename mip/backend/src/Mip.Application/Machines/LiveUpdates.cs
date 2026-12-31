using System.Collections.Concurrent;
using System.Runtime.CompilerServices;
using Mip.Application.Files;
using Mip.Application.Maintenance;
using Mip.Application.Operations;
using Mip.Application.Twins;
using Mip.Domain;

namespace Mip.Application.Machines;

public abstract record LiveUpdate(string Type);
/// <param name="Structural">True when more than status and telemetry changed, so that views derived from it are out of date.</param>
public sealed record ComponentUpdate(ComponentLive Component, bool Structural) : LiveUpdate("component");
public sealed record MachineUpdate(string MachineId) : LiveUpdate("machine");
public sealed record LinkUpdate(TwinLink Link) : LiveUpdate("link");
public sealed record OperationUpdate(Operation Operation) : LiveUpdate("operation");
public sealed record FilesUpdate(string MachineId) : LiveUpdate("files");
public sealed record Heartbeat(DateTimeOffset At) : LiveUpdate("heartbeat");

/// <summary>
/// Pushes changes to browsers. Each subscriber has its own buffer that keeps only the newest update per subject, so a slow
/// client gets fewer updates instead of a growing queue.
/// </summary>
public sealed class LiveUpdates : IDisposable
{
    private static readonly TimeSpan Interval = TimeSpan.FromMilliseconds(250);
    private static readonly TimeSpan HeartbeatInterval = TimeSpan.FromSeconds(10);

    private readonly ConcurrentDictionary<Guid, Subscriber> _subscribers = new();
    private readonly TwinStore _store;
    private readonly MachineQueries _queries;
    private readonly DefinitionService _definitions;
    private readonly OperationRegistry _operations;
    private readonly EngineeringFiles _files;
    private readonly ConditionHistory _conditions;
    private readonly TimeProvider _time;

    public LiveUpdates(TwinStore store, MachineQueries queries, DefinitionService definitions, OperationRegistry operations, EngineeringFiles files, ConditionHistory conditions, TimeProvider time)
    {
        (_store, _queries, _definitions, _operations, _files, _conditions, _time) = (store, queries, definitions, operations, files, conditions, time);
        store.Changed += OnTwin;
        store.LinkChanged += OnLink;
        operations.Changed += OnOperation;
        definitions.DefinitionChanged += OnMachine;
        files.Changed += OnFiles;
        conditions.Changed += OnMachine;
    }

    private void OnTwin(TwinChange change)
    {
        if (_subscribers.IsEmpty) return;
        var (machineId, componentId) = DeviceId.Split(change.Twin.DeviceId);
        if (_definitions.Find(machineId) is null) return;
        if (componentId is null) Publish($"machine:{machineId}", new MachineUpdate(machineId));
        else Publish($"component:{change.Twin.DeviceId}", new ComponentUpdate(_queries.Live(machineId, change.Twin), !change.OnlyTelemetry));
    }

    private void OnLink(TwinLink link) => Publish("link", new LinkUpdate(link));
    private void OnOperation(Operation operation) => Publish($"operation:{operation.Id}", new OperationUpdate(operation));
    private void OnMachine(string machineId) => Publish($"machine:{machineId}", new MachineUpdate(machineId));

    private void OnFiles(string machineId) => Publish($"files:{machineId}", new FilesUpdate(machineId));

    private void Publish(string key, LiveUpdate update) { foreach (var s in _subscribers.Values) s.Add(key, update); }

    private readonly HashSet<string> _silent = [];

    /// <summary>
    /// A device that stops reporting causes no event. Called regularly, this tells browsers when a state becomes stale
    /// just because time passed.
    /// </summary>
    public void CheckFreshness()
    {
        foreach (var deviceId in _store.DeviceIds)
        {
            var (machineId, componentId) = DeviceId.Split(deviceId);
            if (componentId is null || _definitions.Find(machineId) is null || _store.Find(deviceId) is not { } twin) continue;
            var live = _queries.Live(machineId, twin);
            var changed = live.Freshness.Reason == StaleReason.NoRecentReport ? _silent.Add(deviceId) : _silent.Remove(deviceId);
            if (changed) Publish($"component:{deviceId}", new ComponentUpdate(live, true));
        }
    }

    public async IAsyncEnumerable<LiveUpdate> SubscribeAsync([EnumeratorCancellation] CancellationToken ct)
    {
        var subscriber = new Subscriber();
        var id = Guid.NewGuid();
        _subscribers[id] = subscriber;
        try
        {
            yield return new LinkUpdate(_store.Link);
            var lastSent = _time.GetUtcNow();
            while (!ct.IsCancellationRequested)
            {
                await Task.Delay(Interval, _time, ct).ConfigureAwait(ConfigureAwaitOptions.SuppressThrowing);
                foreach (var update in subscriber.Take())
                {
                    lastSent = _time.GetUtcNow();
                    yield return update;
                }
                if (_time.GetUtcNow() - lastSent < HeartbeatInterval) continue;
                lastSent = _time.GetUtcNow();
                yield return new Heartbeat(lastSent);
            }
        }
        finally { _subscribers.TryRemove(id, out _); }
    }

    public void Dispose()
    {
        _store.Changed -= OnTwin;
        _store.LinkChanged -= OnLink;
        _operations.Changed -= OnOperation;
        _definitions.DefinitionChanged -= OnMachine;
        _files.Changed -= OnFiles;
        _conditions.Changed -= OnMachine;
    }

    private sealed class Subscriber
    {
        private readonly Lock _gate = new();
        private Dictionary<string, LiveUpdate> _pending = [];

        public void Add(string key, LiveUpdate update)
        {
            lock (_gate)
            {
                // Coalescing must not lose that something structural changed in between.
                if (update is ComponentUpdate { Structural: false } c && _pending.GetValueOrDefault(key) is ComponentUpdate { Structural: true })
                    update = c with { Structural = true };
                _pending[key] = update;
            }
        }

        public IReadOnlyCollection<LiveUpdate> Take()
        {
            lock (_gate)
            {
                if (_pending.Count == 0) return [];
                var taken = _pending;
                _pending = [];
                return taken.Values;
            }
        }
    }
}

public sealed class FreshnessMonitor(LiveUpdates live, TimeProvider time) : Microsoft.Extensions.Hosting.BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        while (!stoppingToken.IsCancellationRequested)
        {
            live.CheckFreshness();
            await Task.Delay(TimeSpan.FromSeconds(5), time, stoppingToken).ConfigureAwait(ConfigureAwaitOptions.SuppressThrowing);
        }
    }
}
