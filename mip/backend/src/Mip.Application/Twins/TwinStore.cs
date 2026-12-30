using System.Text.Json.Nodes;
using Mip.Domain;

namespace Mip.Application.Twins;

public enum TwinLinkState { Connecting, Connected, Disconnected }
public sealed record TwinLink(TwinLinkState State, DateTimeOffset Since, string? Problem);

/// <param name="Features">Features that changed; empty after a full load.</param>
public sealed record TwinChange(DeviceTwin Twin, IReadOnlySet<string> Features)
{
    public bool OnlyTelemetry => Features.Count == 1 && Features.Contains(TwinFeatures.Telemetry);
}

/// <summary>
/// The application's read model of all twins. Reads never go to the twin backend: they come from here, also while the
/// backend is down (then marked as stale).
/// </summary>
public sealed class TwinStore(TimeProvider time)
{
    private const int HistoryLength = 900;

    private sealed class Entry
    {
        public required JsonObject State;
        public required DeviceTwin Twin;
        public bool Dirty = true;
        public readonly Dictionary<string, Queue<TelemetrySample>> History = [];
    }

    private readonly Lock _gate = new();
    private readonly Dictionary<string, Entry> _entries = [];
    private TwinLink _link = new(TwinLinkState.Connecting, time.GetUtcNow(), null);

    public event Action<TwinChange>? Changed;
    public event Action<TwinLink>? LinkChanged;

    public TwinLink Link { get { lock (_gate) return _link; } }

    public void SetLink(TwinLinkState state, string? problem = null)
    {
        TwinLink link;
        lock (_gate)
        {
            if (_link.State == state && _link.Problem == problem) return;
            _link = link = new TwinLink(state, _link.State == state ? _link.Since : time.GetUtcNow(), problem);
        }
        LinkChanged?.Invoke(link);
    }

    public DeviceTwin? Find(string deviceId) { lock (_gate) return _entries.GetValueOrDefault(deviceId)?.Twin; }

    public IReadOnlyCollection<string> DeviceIds { get { lock (_gate) return _entries.Keys.ToList(); } }

    /// <summary>
    /// Replaces a device's state with one loaded in full. The loaded one always wins, also with a lower revision: that
    /// happens when the twin was deleted and created again. (Only the synchronizer writes here, one item at a time.)
    /// </summary>
    public void Load(TwinEntity entity, DateTimeOffset? lastReportAt = null, bool persisted = false)
    {
        TwinChange change;
        lock (_gate)
        {
            var existing = _entries.GetValueOrDefault(entity.DeviceId);
            if (existing is not null && existing.Twin.Revision == entity.Revision && JsonNode.DeepEquals(existing.State, entity.State)) return;
            var parsed = DeviceTwin.Parse(entity.DeviceId, entity.Revision, entity.State, null);
            var twin = parsed with { LastReportAt = lastReportAt ?? parsed.Telemetry?.Timestamp ?? existing?.Twin.LastReportAt };
            if (existing is null) _entries[entity.DeviceId] = existing = new Entry { State = entity.State, Twin = twin };
            existing.State = entity.State;
            existing.Twin = twin;
            existing.Dirty = !persisted;
            change = new TwinChange(twin, new HashSet<string>());
        }
        Changed?.Invoke(change);
    }

    public void Remove(string deviceId) { lock (_gate) _entries.Remove(deviceId); }

    /// <summary>Applies one event. False when events are missing before it: the device has to be loaded again.</summary>
    public bool TryApply(TwinEvent e)
    {
        TwinChange change;
        lock (_gate)
        {
            var entry = _entries.GetValueOrDefault(e.DeviceId);
            // Created again: its revisions start over, so load it.
            if (e.Path.Count == 0 && e.Action == TwinAction.Created) return false;
            if (entry is not null && e.Revision <= entry.Twin.Revision) return true;
            if (e.Path.Count == 0 && e.Action == TwinAction.Deleted) { _entries.Remove(e.DeviceId); return true; }
            if (entry is null || e.Revision != entry.Twin.Revision + 1) return false;

            entry.State = (JsonObject)(JsonChanges.Apply(entry.State, e.Path, e.Action, e.Value) ?? new JsonObject());
            var (features, reported) = Touched(e);
            var twin = DeviceTwin.Parse(e.DeviceId, e.Revision, entry.State, reported ? time.GetUtcNow() : entry.Twin.LastReportAt);
            entry.Twin = twin;
            entry.Dirty = true;
            if (features.Contains(TwinFeatures.Telemetry) && twin.Telemetry is { } telemetry) Record(entry, telemetry);
            change = new TwinChange(twin, features);
        }
        Changed?.Invoke(change);
        return true;
    }

    private static (HashSet<string> Features, bool Reported) Touched(TwinEvent e)
    {
        if (e.Path.Count == 0 || e.Path[0] != "features") return ([], false);
        if (e.Path.Count >= 3) return ([e.Path[1]], e.Path[2] == "reported");
        if (e.Path.Count == 2) return ([e.Path[1]], (e.Value as JsonObject)?.ContainsKey("reported") == true);
        var value = e.Value as JsonObject;
        return (value?.Select(p => p.Key).ToHashSet() ?? [], value?.Any(p => (p.Value as JsonObject)?.ContainsKey("reported") == true) == true);
    }

    private void Record(Entry entry, DeviceTelemetry telemetry)
    {
        var at = telemetry.Timestamp ?? time.GetUtcNow();
        foreach (var (key, value) in telemetry.Values)
        {
            if (!entry.History.TryGetValue(key, out var queue)) entry.History[key] = queue = new Queue<TelemetrySample>();
            queue.Enqueue(new TelemetrySample(at, value));
            while (queue.Count > HistoryLength) queue.Dequeue();
        }
    }

    public IReadOnlyDictionary<string, IReadOnlyList<TelemetrySample>> History(string deviceId, TimeSpan window)
    {
        var from = time.GetUtcNow() - window;
        lock (_gate)
            return _entries.GetValueOrDefault(deviceId)?.History
                .ToDictionary(h => h.Key, h => (IReadOnlyList<TelemetrySample>)h.Value.Where(s => s.At >= from).ToList()) ?? [];
    }

    /// <summary>States that changed since the last call, for persisting.</summary>
    public IReadOnlyList<TwinSnapshot> TakeDirty()
    {
        lock (_gate)
        {
            var dirty = _entries.Values.Where(e => e.Dirty).ToList();
            foreach (var e in dirty) e.Dirty = false;
            return dirty.Select(e => new TwinSnapshot(e.Twin.DeviceId, e.Twin.Revision, e.State.ToJsonString(), e.Twin.LastReportAt)).ToList();
        }
    }

    public void MarkDirty(IEnumerable<string> deviceIds)
    {
        lock (_gate) foreach (var id in deviceIds) if (_entries.TryGetValue(id, out var e)) e.Dirty = true;
    }
}

public sealed record TelemetrySample(DateTimeOffset At, double Value);

public static class JsonChanges
{
    /// <summary>Applies a change at a path and returns the new root. Merge follows RFC 7396 (null removes a member).</summary>
    public static JsonNode? Apply(JsonNode? root, IReadOnlyList<string> path, TwinAction action, JsonNode? value)
    {
        if (path.Count == 0) return action == TwinAction.Merged ? Merge(root, value) : action == TwinAction.Deleted ? null : value?.DeepClone();
        var parent = root as JsonObject ?? new JsonObject();
        var node = parent;
        for (var i = 0; i < path.Count - 1; i++)
        {
            if (node[path[i]] is not JsonObject child)
            {
                if (action == TwinAction.Deleted) return parent;
                node[path[i]] = child = new JsonObject();
            }
            node = child;
        }
        var last = path[^1];
        if (action == TwinAction.Deleted || (action == TwinAction.Merged && value is null)) node.Remove(last);
        else if (action == TwinAction.Merged)
        {
            var current = node[last];
            node.Remove(last);
            node[last] = Merge(current, value);
        }
        else node[last] = value?.DeepClone();
        return parent;
    }

    public static JsonNode? Merge(JsonNode? target, JsonNode? patch)
    {
        if (patch is not JsonObject changes) return patch?.DeepClone();
        var result = target as JsonObject ?? new JsonObject();
        foreach (var (key, value) in changes)
        {
            if (value is null) { result.Remove(key); continue; }
            var current = result[key];
            result.Remove(key);
            result[key] = Merge(current, value);
        }
        return result;
    }
}
