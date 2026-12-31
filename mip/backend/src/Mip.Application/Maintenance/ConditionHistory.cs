using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using System.Threading.Channels;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using Mip.Application.Twins;
using Mip.Domain;

namespace Mip.Application.Maintenance;

/// <summary>Averages over at most an hour in which the component ran. Time it stood still is not in it.</summary>
public sealed record ConditionSample
{
    public required DateTimeOffset From { get; init; }
    public required DateTimeOffset Until { get; init; }
    public required double Hours { get; init; }
    public required IReadOnlyDictionary<string, double> Values { get; init; }
    /// <summary>Settings and firmware, as a fingerprint: only values measured with the same ones can be compared.</summary>
    public string Setup { get; init; } = "";
    /// <summary>Made up for a simulated device, not received from it.</summary>
    public bool Simulated { get; init; }
}

public sealed record MaintenanceRecord
{
    public required string Id { get; init; }
    public required DateTimeOffset At { get; init; }
    public required string By { get; init; }
    public string? TaskId { get; init; }
    public required string Work { get; init; }
    public string? Note { get; init; }
    /// <summary>The signals whose wear the work removed: their trend starts again here.</summary>
    public IReadOnlyList<string> Signals { get; init; } = [];
    /// <summary>Another unit took the place: everything starts again.</summary>
    public string? SerialNumber { get; init; }
}

public sealed record ConditionEntry(ConditionSample? Sample = null, MaintenanceRecord? Record = null);

/// <summary>Where the history is kept. One device's entries are only appended, except when old ones are dropped.</summary>
public interface IConditionStore
{
    Task<IReadOnlyDictionary<string, IReadOnlyList<ConditionEntry>>> LoadAsync(CancellationToken ct);
    Task AppendAsync(string deviceId, IReadOnlyList<ConditionEntry> entries, CancellationToken ct);
    Task ReplaceAsync(string deviceId, IReadOnlyList<ConditionEntry> entries, CancellationToken ct);
}

/// <summary>
/// The twins know the present. This is their memory: hourly averages of what they reported while running, for months, so
/// that slow changes become visible. It also knows when work or another unit made things new.
/// </summary>
public sealed class ConditionHistory(IConditionStore store, TimeProvider time)
{
    public const int KeptDays = 180;
    private static readonly TimeSpan SampleLength = TimeSpan.FromHours(1);
    /// <summary>After a start or work on the device the first values say little.</summary>
    private static readonly TimeSpan Settling = TimeSpan.FromSeconds(30);
    /// <summary>Devices report at least every 10 s; a longer silence is not running time.</summary>
    private static readonly TimeSpan LongestGap = TimeSpan.FromSeconds(15);

    private sealed class Device
    {
        public readonly List<ConditionSample> Samples = [];
        public readonly List<MaintenanceRecord> Records = [];
        public DateTimeOffset Opened, SettledAt;
        public DateTimeOffset? Last;
        public readonly Dictionary<string, (double Sum, double Seconds)> Sums = [];
        public double Seconds;
        public string Setup = "";
    }

    private readonly Lock _gate = new();
    private readonly Dictionary<string, Device> _devices = [];

    /// <summary>A machine's records changed.</summary>
    public event Action<string>? Changed;

    public async Task LoadAsync(CancellationToken ct)
    {
        var oldest = time.GetUtcNow().AddDays(-KeptDays);
        foreach (var (id, entries) in await store.LoadAsync(ct))
        {
            var kept = entries.Where(e => e.Sample is null || e.Sample.Until >= oldest).ToList();
            if (kept.Count < entries.Count * 0.8) await store.ReplaceAsync(id, kept, ct);
            lock (_gate) Fill(Of(id), kept);
        }
    }

    public bool Knows(string machineId) { lock (_gate) return _devices.Keys.Any(id => DeviceId.Split(id).MachineId == machineId); }

    /// <summary>Gives a simulated device a past. What was recorded of it is replaced.</summary>
    public async Task SimulateAsync(string machineId, ComponentDefinition component, IReadOnlyList<Wear> wear, double days, CancellationToken ct)
    {
        if (!component.Simulated) throw new InvalidOperationException("Only simulated components have a simulated past.");
        var id = DeviceId.For(machineId, component.Id);
        var now = time.GetUtcNow();
        var entries = new List<ConditionEntry>();
        if (component.Telemetry.Count > 0)
            for (var at = now.AddDays(-days); at < now; at += SampleLength)
                entries.Add(new ConditionEntry(new ConditionSample { From = at, Until = at + SampleLength, Hours = 1, Values = SimulatedPast.Hour(component, wear, at), Simulated = true }));
        // Which unit is installed stays known.
        string? serial;
        lock (_gate) serial = _serials.GetValueOrDefault(id);
        if (serial is not null && serial != component.SerialNumber) entries.Insert(0, new ConditionEntry(Record: Replacement(now.AddDays(-days), component.SerialNumber, serial)));
        await store.ReplaceAsync(id, entries, ct);
        lock (_gate)
        {
            var device = new Device();
            Fill(device, entries);
            _devices[id] = device;
        }
        Changed?.Invoke(machineId);
    }

    private static MaintenanceRecord Replacement(DateTimeOffset at, string from, string to) =>
        new() { Id = Guid.CreateVersion7().ToString("N"), At = at, By = "device", Work = $"Unit replaced: {from} by {to}", SerialNumber = to };

    private static void Fill(Device device, IEnumerable<ConditionEntry> entries)
    {
        foreach (var e in entries)
        {
            if (e.Sample is { } s) device.Samples.Add(s);
            if (e.Record is { } r) device.Records.Add(r);
        }
    }

    private Device Of(string deviceId) => _devices.TryGetValue(deviceId, out var d) ? d : _devices[deviceId] = new Device();

    private readonly Dictionary<string, string> _serials = [];

    /// <summary>Takes in a report. Returns what is complete and has to be stored.</summary>
    public IReadOnlyList<ConditionEntry> Observe(DeviceTwin twin, ComponentDefinition component)
    {
        if (twin.Telemetry is not { } telemetry) return [];
        var now = time.GetUtcNow();
        var complete = new List<ConditionEntry>();
        string? replaced = null;
        lock (_gate)
        {
            var device = Of(twin.DeviceId);
            if (twin.Identity?.SerialNumber is { Length: > 0 } serial)
            {
                var known = _serials.GetValueOrDefault(twin.DeviceId) ?? device.Records.LastOrDefault(r => r.SerialNumber is not null)?.SerialNumber ?? component.SerialNumber;
                _serials[twin.DeviceId] = serial;
                if (serial != known && device.Samples.Count + device.Seconds > 0)
                {
                    Close(device, now, complete);
                    var record = Replacement(now, known, serial);
                    device.Records.Add(record);
                    complete.Add(new ConditionEntry(Record: record));
                    replaced = DeviceId.Split(twin.DeviceId).MachineId;
                }
            }
            var setup = Fingerprint(twin, component);
            if (setup != device.Setup) { Close(device, now, complete); device.Setup = setup; }

            var running = twin.Status is { Connectivity: Connectivity.Online, Operational: OperationalState.Running };
            if (!running) device.Last = null;
            else if (device.Last is { } last)
            {
                if (now >= device.SettledAt)
                {
                    if (device.Seconds == 0) device.Opened = last;
                    var seconds = Math.Min((now - last).TotalSeconds, LongestGap.TotalSeconds);
                    device.Seconds += seconds;
                    foreach (var (key, value) in telemetry.Values)
                    {
                        var (sum, total) = device.Sums.GetValueOrDefault(key);
                        device.Sums[key] = (sum + value * seconds, total + seconds);
                    }
                }
                device.Last = now;
            }
            else { device.Last = now; device.SettledAt = now + Settling; }
            if (device.Seconds > 0 && now - device.Opened >= SampleLength) Close(device, now, complete);
        }
        if (replaced is not null) Changed?.Invoke(replaced);
        return complete;
    }

    /// <summary>What is measured but not complete yet, for storing before the application stops.</summary>
    public IReadOnlyList<(string DeviceId, IReadOnlyList<ConditionEntry> Entries)> CloseAll()
    {
        lock (_gate)
            return [.. _devices.Select(d =>
            {
                var complete = new List<ConditionEntry>();
                Close(d.Value, time.GetUtcNow(), complete);
                return (d.Key, (IReadOnlyList<ConditionEntry>)complete);
            }).Where(d => d.Item2.Count > 0)];
    }

    private static ConditionSample? Open(Device d, DateTimeOffset now) => d.Seconds <= 0 ? null : new ConditionSample
    {
        From = d.Opened, Until = now, Hours = d.Seconds / 3600, Setup = d.Setup, Values = d.Sums.Where(s => s.Value.Seconds > 0).ToDictionary(s => s.Key, s => Math.Round(s.Value.Sum / s.Value.Seconds, 3)),
    };

    private static void Close(Device d, DateTimeOffset now, List<ConditionEntry> complete)
    {
        if (Open(d, now) is { } sample)
        {
            d.Samples.Add(sample);
            complete.Add(new ConditionEntry(sample));
            d.Samples.RemoveAll(s => s.Until < now.AddDays(-KeptDays));
        }
        d.Sums.Clear();
        d.Seconds = 0;
        d.SettledAt = now + Settling;
    }

    /// <summary>Empty while the component runs as it was commissioned, which is also how the simulated past was made.</summary>
    private static string Fingerprint(DeviceTwin twin, ComponentDefinition component)
    {
        static string Text(JsonValue v) => ConfigurationValidator.AsNumber(v) is { } n ? n.ToString(CultureInfo.InvariantCulture) : v.ToJsonString();
        var reported = twin.Configuration?.Values;
        var changes = component.Configuration.Where(p => reported?.GetValueOrDefault(p.Key) is { } v && Text(v) != Text(p.Default)).Select(p => $"{p.Key}={Text(reported![p.Key])}").ToList();
        if (twin.FirmwareVersion is { } firmware && firmware != component.FirmwareVersion) changes.Add(firmware);
        return changes.Count == 0 ? "" : Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(string.Join(';', changes))))[..8];
    }

    public async Task RecordAsync(string machineId, string componentId, MaintenanceRecord record, CancellationToken ct)
    {
        var id = DeviceId.For(machineId, componentId);
        var entries = new List<ConditionEntry>();
        lock (_gate)
        {
            var device = Of(id);
            Close(device, record.At, entries);
            device.Records.Add(record);
        }
        await store.AppendAsync(id, [.. entries, new ConditionEntry(Record: record)], ct);
        Changed?.Invoke(machineId);
    }

    public IReadOnlyList<MaintenanceRecord> Records(string deviceId) { lock (_gate) return _devices.GetValueOrDefault(deviceId)?.Records.ToList() ?? []; }

    public IReadOnlyList<ConditionSample> Samples(string deviceId)
    {
        lock (_gate)
            return _devices.GetValueOrDefault(deviceId) is { } d ? Open(d, time.GetUtcNow()) is { } open ? [.. d.Samples, open] : [.. d.Samples] : [];
    }

    /// <summary>When the signal last started again; null when it never did.</summary>
    public MaintenanceRecord? Renewed(string deviceId, string signal, DateTimeOffset? before = null) =>
        Records(deviceId).LastOrDefault(r => (r.SerialNumber is not null || r.Signals.Contains(signal)) && (before is null || r.At < before));

    public static List<ConditionPoint> Points(IEnumerable<ConditionSample> samples, string signal, DateTimeOffset? from = null, DateTimeOffset? until = null) =>
        [.. samples.Where(s => s.Values.ContainsKey(signal) && (from is null || s.From >= from) && (until is null || s.Until <= until))
            .Select(s => new ConditionPoint(s.From + (s.Until - s.From) / 2, s.Values[signal], s.Hours, s.Setup))];

    public Forecast Forecast(string deviceId, SignalDefinition signal) =>
        Prognosis.Of(Points(Samples(deviceId), signal.Key, Renewed(deviceId, signal.Key)?.At), time.GetUtcNow(), signal.WarnAbove, signal.ErrorAbove);
}

/// <summary>Feeds the history from the twins and stores it.</summary>
public sealed partial class ConditionRecorder(ConditionHistory history, TwinStore twins, Machines.DefinitionService definitions, IConditionStore store, ILogger<ConditionRecorder> logger) : BackgroundService
{
    private readonly Channel<(string DeviceId, IReadOnlyList<ConditionEntry> Entries)> _complete = Channel.CreateUnbounded<(string, IReadOnlyList<ConditionEntry>)>();

    private void OnTwin(TwinChange change)
    {
        if (!change.Features.Contains(TwinFeatures.Telemetry)) return;
        var (machineId, componentId) = DeviceId.Split(change.Twin.DeviceId);
        if (componentId is null || definitions.Find(machineId)?.Definition.FindComponent(componentId) is not { } component) return;
        if (history.Observe(change.Twin, component) is { Count: > 0 } complete) _complete.Writer.TryWrite((change.Twin.DeviceId, complete));
    }

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        twins.Changed += OnTwin;
        try { await foreach (var (id, entries) in _complete.Reader.ReadAllAsync(stoppingToken)) await StoreAsync(id, entries); }
        catch (OperationCanceledException) { }
        twins.Changed -= OnTwin;
        while (_complete.Reader.TryRead(out var rest)) await StoreAsync(rest.DeviceId, rest.Entries);
        foreach (var (id, entries) in history.CloseAll()) await StoreAsync(id, entries);
    }

    private async Task StoreAsync(string deviceId, IReadOnlyList<ConditionEntry> entries)
    {
        try { await store.AppendAsync(deviceId, entries, CancellationToken.None); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { LogNotStored(deviceId, e.Message); }
    }

    [LoggerMessage(LogLevel.Error, "The condition history of {DeviceId} could not be stored: {Problem}")]
    private partial void LogNotStored(string deviceId, string problem);
}
