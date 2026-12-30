using System.Collections.Immutable;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.Extensions.Logging;
using Mip.Application.Audit;
using Mip.Application.Twins;
using Mip.Domain;

namespace Mip.Application.Machines;

public sealed record DefinitionVersion(MachineDefinition Definition, int Version, DateTimeOffset SavedAt, string SavedBy, string Comment);
public sealed record DefinitionVersionInfo(int Version, DateTimeOffset SavedAt, string SavedBy, string Comment);

public interface IDefinitionStore
{
    /// <summary>The current version of every machine.</summary>
    Task<IReadOnlyList<DefinitionVersion>> LoadCurrentAsync(CancellationToken ct);
    /// <summary>Stores a new version; false when that version already exists (someone else was faster).</summary>
    Task<bool> TryAddAsync(DefinitionVersion version, CancellationToken ct);
    Task<IReadOnlyList<DefinitionVersionInfo>> HistoryAsync(string machineId, CancellationToken ct);
}

/// <summary>Owns the machine definitions: versions, validation, and the registry part of the twins derived from them.</summary>
public sealed partial class DefinitionService(IDefinitionStore store, ITwinRepository twins, AuditLog audit, TimeProvider time, ILogger<DefinitionService> logger)
{
    private ImmutableDictionary<string, DefinitionVersion> _current = ImmutableDictionary<string, DefinitionVersion>.Empty;

    public event Action<string>? DefinitionChanged;

    public IReadOnlyCollection<DefinitionVersion> All => _current.Values.OrderBy(d => d.Definition.Name, StringComparer.Ordinal).ToList();

    public DefinitionVersion Get(string machineId) => _current.GetValueOrDefault(machineId) ?? throw new NotFoundProblem($"Machine '{machineId}'");

    public DefinitionVersion? Find(string machineId) => _current.GetValueOrDefault(machineId);

    public (DefinitionVersion Machine, ComponentDefinition Component) GetComponent(string machineId, string componentId)
    {
        var machine = Get(machineId);
        return (machine, machine.Definition.FindComponent(componentId) ?? throw new NotFoundProblem($"Component '{componentId}'"));
    }

    public IEnumerable<string> DeviceIds => _current.Values.SelectMany(v => DevicesOf(v.Definition));

    private static IEnumerable<string> DevicesOf(MachineDefinition m) => m.Components.Select(c => DeviceId.For(m.Id, c.Id)).Prepend(m.Id);

    /// <summary>Loads the stored definitions and adds seed files for machines that are not known yet.</summary>
    public async Task InitializeAsync(IEnumerable<string> seedFiles, CancellationToken ct)
    {
        _current = (await store.LoadCurrentAsync(ct)).ToImmutableDictionary(d => d.Definition.Id);
        foreach (var file in seedFiles)
        {
            var (definition, issues) = DefinitionValidator.Read(await File.ReadAllTextAsync(file, ct));
            if (definition is null || issues.Count > 0)
            {
                LogInvalidSeed(Path.GetFileName(file), string.Join("; ", issues.Select(i => $"{i.Path}: {i.Message}")));
                continue;
            }
            if (_current.ContainsKey(definition.Id)) continue;
            var version = new DefinitionVersion(definition, 1, time.GetUtcNow(), Actor.System.Name, $"Imported from {Path.GetFileName(file)}");
            await audit.WriteAsync(Actor.System, "definition.import", AuditOutcome.Succeeded, $"Registered machine '{definition.Name}' from {Path.GetFileName(file)}.", definition.Id, ct: ct);
            if (await store.TryAddAsync(version, ct)) _current = _current.SetItem(definition.Id, version);
        }
    }

    public Task<IReadOnlyList<DefinitionVersionInfo>> HistoryAsync(string machineId, CancellationToken ct)
    {
        Get(machineId);
        return store.HistoryAsync(machineId, ct);
    }

    /// <param name="expectedVersion">The version the change was based on; 0 registers a new machine.</param>
    public async Task<DefinitionVersion> SaveAsync(MachineDefinition definition, int expectedVersion, string comment, Actor actor, CancellationToken ct)
    {
        var issues = DefinitionValidator.Validate(definition);
        if (issues.Count > 0) throw new ValidationProblem(issues);
        var current = _current.GetValueOrDefault(definition.Id);
        if ((current?.Version ?? 0) != expectedVersion)
            throw new ConflictProblem(expectedVersion == 0 ? $"Machine '{definition.Id}' already exists."
                : $"The definition was changed meanwhile (version {current?.Version ?? 0}, yours is based on {expectedVersion}). Load it again.");

        var next = new DefinitionVersion(definition, expectedVersion + 1, time.GetUtcNow(), actor.Name, comment);
        await audit.WriteAsync(actor, expectedVersion == 0 ? "definition.create" : "definition.change", AuditOutcome.Succeeded,
            $"Saved version {next.Version} of the definition of '{definition.Name}'.", definition.Id,
            details: new JsonObject { ["version"] = next.Version, ["comment"] = comment, ["changes"] = Changes(current?.Definition, definition) }, ct: ct);
        if (!await store.TryAddAsync(next, ct)) throw new ConflictProblem("The definition was changed meanwhile. Load it again.");
        ImmutableInterlocked.AddOrUpdate(ref _current, definition.Id, next, (_, _) => next);

        try { await ProvisionAsync(next, ct); }
        catch (TwinUnavailableException e) { LogProvisionLater(definition.Id, e.Message); }   // done when the twin backend returns
        DefinitionChanged?.Invoke(definition.Id);
        return next;
    }

    /// <summary>Makes the twin backend's registry match every definition. Cheap when nothing changed.</summary>
    public async Task ProvisionAllAsync(CancellationToken ct)
    {
        foreach (var version in _current.Values) await ProvisionAsync(version, ct);
    }

    private async Task ProvisionAsync(DefinitionVersion version, CancellationToken ct)
    {
        var wanted = RegistryEntries(version).ToList();
        var existing = (await twins.GetAsync(wanted.Select(e => e.DeviceId).ToList(), ct)).ToDictionary(e => e.DeviceId);
        // What the previous version had and this one has not is listed in the machine's own registry entry.
        var before = existing.GetValueOrDefault(version.Definition.Id)?.State["registry"]?["components"] as JsonArray;
        var obsolete = (before ?? []).Select(n => n!.GetValue<string>()).Except(wanted.Select(w => w.DeviceId)).ToList();

        var changed = wanted.Where(w => !JsonNode.DeepEquals(existing.GetValueOrDefault(w.DeviceId)?.State["registry"], w.Registry)).ToList();
        // The machine entry comes last: while its list is old, an interrupted run is repeated.
        await twins.ProvisionAsync(version.Definition.Id, changed.OrderBy(c => c.DeviceId == version.Definition.Id).ToList(), ct);
        if (changed.Count > 0) LogProvisioned(version.Definition.Id, version.Version, changed.Count);
        if (obsolete.Count > 0) await twins.RemoveAsync(obsolete, ct);
    }

    private static IEnumerable<RegistryEntry> RegistryEntries(DefinitionVersion version)
    {
        var m = version.Definition;
        foreach (var c in m.Components)
            yield return new RegistryEntry(DeviceId.For(m.Id, c.Id), new JsonObject
            {
                ["kind"] = "component", ["machineId"] = m.Id, ["componentId"] = c.Id, ["name"] = c.Name,
                ["type"] = JsonSerializer.SerializeToNode(c.Type, MipJson.Options),
                ["parent"] = DeviceId.For(m.Id, c.ParentId),
                ["manufacturer"] = c.Manufacturer, ["model"] = c.Model, ["serialNumber"] = c.SerialNumber, ["hardwareRevision"] = c.HardwareRevision,
                ["communication"] = JsonSerializer.SerializeToNode(c.Communication, MipJson.Options),
                ["dependencies"] = new JsonArray([.. c.Dependencies.Select(d => (JsonNode)DeviceId.For(m.Id, d.ComponentId))]),
                ["capabilities"] = new JsonArray([.. c.Capabilities.Select(x => (JsonNode)x.Id)]),
                ["simulated"] = c.Simulated,
            });
        yield return new RegistryEntry(m.Id, new JsonObject
        {
            ["kind"] = "machine", ["machineId"] = m.Id, ["name"] = m.Name, ["manufacturer"] = m.Manufacturer, ["model"] = m.Model,
            ["serialNumber"] = m.SerialNumber, ["location"] = m.Location ?? "", ["simulated"] = m.Simulated,
            ["components"] = new JsonArray([.. m.Components.Select(c => (JsonNode)DeviceId.For(m.Id, c.Id))]),
        });
    }

    /// <summary>A short list of what differs, for the audit log.</summary>
    private static JsonArray Changes(MachineDefinition? before, MachineDefinition after)
    {
        var changes = new JsonArray();
        if (before is null) return changes;
        void Compare(string path, JsonNode? a, JsonNode? b)
        {
            if (changes.Count >= 50 || JsonNode.DeepEquals(a, b)) return;
            if (a is JsonObject x && b is JsonObject y)
            {
                foreach (var key in x.Select(p => p.Key).Union(y.Select(p => p.Key))) Compare($"{path}.{key}", x[key], y[key]);
            }
            else if (a is JsonArray p && b is JsonArray q && p.Count == q.Count)
            {
                for (var i = 0; i < p.Count; i++) Compare($"{path}[{i}]", p[i], q[i]);
            }
            else changes.Add(new JsonObject { ["path"] = path, ["before"] = Short(a), ["after"] = Short(b) });
        }
        static JsonNode? Short(JsonNode? n) => n is JsonArray l ? $"{l.Count} entries" : n is JsonObject ? "(object)" : n?.DeepClone();
        Compare("$", JsonSerializer.SerializeToNode(before, MipJson.Options), JsonSerializer.SerializeToNode(after, MipJson.Options));
        return changes;
    }

    [LoggerMessage(LogLevel.Error, "Ignoring the definition {File}: {Problems}")]
    private partial void LogInvalidSeed(string file, string problems);
    [LoggerMessage(LogLevel.Information, "Provisioned {MachineId} version {Version}: {Count} twins created or updated")]
    private partial void LogProvisioned(string machineId, int version, int count);
    [LoggerMessage(LogLevel.Warning, "The twins of {MachineId} are updated when the twin backend returns: {Problem}")]
    private partial void LogProvisionLater(string machineId, string problem);
}
