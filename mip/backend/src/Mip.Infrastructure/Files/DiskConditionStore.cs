using System.Text.Json;
using System.Text.RegularExpressions;
using Mip.Application.Maintenance;
using Mip.Domain;

namespace Mip.Infrastructure.Files;

/// <summary>
/// One file per device with a line of JSON per entry. A few hundred bytes per device and hour need no time-series
/// database; an installation that has one implements <see cref="IConditionStore"/> on it.
/// </summary>
public sealed partial class DiskConditionStore(string root) : IConditionStore
{
    [GeneratedRegex(@"\A[a-z0-9-]{1,64}\z")]
    private static partial Regex Id();
    private readonly SemaphoreSlim _writing = new(1, 1);

    private string PathOf(string deviceId)
    {
        var (machine, component) = DeviceId.Split(deviceId);
        if (component is null || !Id().IsMatch(machine) || !Id().IsMatch(component)) throw new ArgumentException("Not a component's ID.", nameof(deviceId));
        return Path.Combine(root, machine, component + ".jsonl");
    }

    public async Task<IReadOnlyDictionary<string, IReadOnlyList<ConditionEntry>>> LoadAsync(CancellationToken ct)
    {
        var all = new Dictionary<string, IReadOnlyList<ConditionEntry>>();
        if (!Directory.Exists(root)) return all;
        foreach (var file in Directory.GetFiles(root, "*.jsonl", SearchOption.AllDirectories))
        {
            var entries = new List<ConditionEntry>();
            foreach (var line in await File.ReadAllLinesAsync(file, ct))
            {
                // A crash can cut a line off. It costs an hour of history, not the history.
                try { if (line.Length > 0 && JsonSerializer.Deserialize<ConditionEntry>(line, MipJson.Options) is { } e) entries.Add(e); }
                catch (JsonException) { }
            }
            all[DeviceId.For(Path.GetFileName(Path.GetDirectoryName(file))!, Path.GetFileNameWithoutExtension(file))] = entries;
        }
        return all;
    }

    // The line break comes first, so that a line that was cut off does not spoil the next one.
    private static string Lines(IReadOnlyList<ConditionEntry> entries) => string.Concat(entries.Select(e => "\n" + JsonSerializer.Serialize(e, MipJson.Options)));

    public Task AppendAsync(string deviceId, IReadOnlyList<ConditionEntry> entries, CancellationToken ct) => WriteAsync(deviceId, path => File.AppendAllTextAsync(path, Lines(entries), ct), ct);

    public Task ReplaceAsync(string deviceId, IReadOnlyList<ConditionEntry> entries, CancellationToken ct) => WriteAsync(deviceId, async path =>
    {
        await File.WriteAllTextAsync(path + ".tmp", Lines(entries), ct);
        File.Move(path + ".tmp", path, overwrite: true);
    }, ct);

    private async Task WriteAsync(string deviceId, Func<string, Task> write, CancellationToken ct)
    {
        var path = PathOf(deviceId);
        await _writing.WaitAsync(ct);
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            await write(path);
        }
        finally { _writing.Release(); }
    }
}
