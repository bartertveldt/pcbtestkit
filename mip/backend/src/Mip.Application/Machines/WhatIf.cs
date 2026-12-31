using System.Text.Json.Nodes;
using Mip.Domain;

namespace Mip.Application.Machines;

/// <summary>What to assume about a machine. Everything not named stays as it is now.</summary>
public sealed record WhatIfRequest
{
    /// <summary>Components that fail.</summary>
    public IReadOnlyList<string> Fails { get; init; } = [];
    /// <summary>Components that report a warning, for example because they run hot.</summary>
    public IReadOnlyList<string> Warns { get; init; } = [];
    /// <summary>Components that work without problems, for example after a repair.</summary>
    public IReadOnlyList<string> Works { get; init; } = [];
    /// <summary>Firmware version per component, from the catalogue.</summary>
    public IReadOnlyDictionary<string, string> Firmware { get; init; } = new Dictionary<string, string>();
    /// <summary>Changed parameters per component.</summary>
    public IReadOnlyDictionary<string, Dictionary<string, JsonNode?>> Configuration { get; init; } = new Dictionary<string, Dictionary<string, JsonNode?>>();
}

public sealed record StoppedComponent(string ComponentId, string Reason);
public sealed record WhatIfState(CapabilityReport Capabilities, IReadOnlyList<StoppedComponent> Stopped);
/// <param name="Obstacles">Why the assumed firmware could not be installed as things are.</param>
public sealed record WhatIfResult(WhatIfState Now, WhatIfState Then, IReadOnlyList<StoppedComponent> Obstacles);

public sealed record ReducedCapability(string Id, double From, double To);
/// <summary>What stops when one component of a healthy machine fails.</summary>
public sealed record Criticality(string ComponentId, IReadOnlyList<string> Lost, IReadOnlyList<ReducedCapability> Reduced, IReadOnlyList<string> Stopped);

/// <summary>
/// Answers "what would the machine still do if …" with the same rules that say what it can do now. It only calculates:
/// nothing is sent to the machine or its twin, and nothing is stored.
/// </summary>
public sealed class WhatIfService(DefinitionService definitions, MachineQueries queries, FirmwareCatalog catalog)
{
    private static readonly DeviceStatus Healthy = new() { Connectivity = Connectivity.Online, Operational = OperationalState.Running, Health = HealthState.Ok };
    private static readonly DeviceStatus Warning = Healthy with { Health = HealthState.Warning };
    private static readonly DeviceStatus Failed = new() { Connectivity = Connectivity.Online, Operational = OperationalState.Fault, Health = HealthState.Error };

    public WhatIfResult Calculate(string machineId, WhatIfRequest request)
    {
        var machine = definitions.Get(machineId).Definition;
        var now = queries.Conditions(machine);
        var then = new Dictionary<string, ComponentCondition>(now);
        var issues = new List<ValidationIssue>();
        foreach (var (list, ids) in new[] { ("fails", request.Fails), ("warns", request.Warns), ("works", request.Works), ("firmware", request.Firmware.Keys), ("configuration", request.Configuration.Keys) })
            issues.AddRange(ids.Where(id => machine.FindComponent(id) is null).Select(id => new ValidationIssue(list, $"This machine has no component '{id}'.")));
        issues.AddRange(request.Fails.Intersect(request.Works).Select(id => new ValidationIssue("works", $"'{id}' cannot fail and work at the same time.")));
        issues.AddRange(request.Warns.Intersect(request.Works.Concat(request.Fails)).Select(id => new ValidationIssue("warns", $"'{id}' can be assumed to be in one state only.")));
        if (issues.Count > 0) throw new ValidationProblem(issues);

        foreach (var id in request.Warns) then[id] = then[id] with { Status = Warning, IsCurrent = true };
        foreach (var id in request.Works) then[id] = then[id] with { Status = Healthy, IsCurrent = true };
        foreach (var id in request.Fails) then[id] = then[id] with { Status = Failed, IsCurrent = true };

        var releases = new List<(ComponentDefinition Component, FirmwareRelease Release)>();
        foreach (var (id, version) in request.Firmware)
        {
            var component = machine.FindComponent(id)!;
            if (catalog.Releases.FirstOrDefault(r => r.Manufacturer == component.Manufacturer && r.Model == component.Model && r.Version == version) is not { } release)
            { issues.Add(new ValidationIssue($"firmware.{id}", $"The catalogue has no release '{version}' for {component.Model}.")); continue; }
            releases.Add((component, release));
            then[id] = then[id] with { FirmwareVersion = version };
        }
        foreach (var (id, values) in request.Configuration)
        {
            var problems = ConfigurationValidator.Validate(machine.FindComponent(id)!, values);
            issues.AddRange(problems.Select(p => p with { Path = $"configuration.{id}.{p.Path}" }));
            if (problems.Count > 0) continue;
            var changed = new Dictionary<string, JsonValue>(then[id].Configuration);
            foreach (var (key, value) in values) changed[key] = (JsonValue)value!;
            then[id] = then[id] with { Configuration = changed };
        }
        if (issues.Count > 0) throw new ValidationProblem(issues);

        // Another component may be updated in the same thought, so its assumed version counts.
        var obstacles = releases.SelectMany(r => FirmwareCompatibility.Check(r.Release, machine, r.Component, queries.HardwareRevision(machine.Id, r.Component),
                now[r.Component.Id].FirmwareVersion ?? r.Component.FirmwareVersion, other => then[other].FirmwareVersion)
            .Select(reason => new StoppedComponent(r.Component.Id, reason))).ToList();
        return new WhatIfResult(State(machine, now), State(machine, then), obstacles);
    }

    /// <summary>
    /// Lets every component fail in turn. The starting point is a machine without problems, with the firmware and
    /// configuration it has now: how critical a part is should not depend on what happens to be broken today.
    /// </summary>
    public IReadOnlyList<Criticality> Rank(string machineId)
    {
        var machine = definitions.Get(machineId).Definition;
        var healthy = queries.Conditions(machine).ToDictionary(c => c.Key, c => c.Value with { Status = Healthy, IsCurrent = true });
        var before = CapabilityEngine.Evaluate(machine, healthy).Machine.Where(c => c.Operational.Available).ToList();
        return [.. machine.Components.Select(c => Consequence(machine, healthy, before, c.Id, Failed))];
    }

    /// <summary>What an otherwise healthy machine loses when a component reports a warning, and when it fails.</summary>
    public (Criticality Warning, Criticality Failure) Consequences(string machineId, string componentId)
    {
        var machine = definitions.Get(machineId).Definition;
        var healthy = queries.Conditions(machine).ToDictionary(c => c.Key, c => c.Value with { Status = Healthy, IsCurrent = true });
        var before = CapabilityEngine.Evaluate(machine, healthy).Machine.Where(c => c.Operational.Available).ToList();
        return (Consequence(machine, healthy, before, componentId, Warning), Consequence(machine, healthy, before, componentId, Failed));
    }

    private static Criticality Consequence(MachineDefinition machine, Dictionary<string, ComponentCondition> healthy, List<MachineCapability> before, string componentId, DeviceStatus status)
    {
        var conditions = new Dictionary<string, ComponentCondition>(healthy) { [componentId] = healthy[componentId] with { Status = status } };
        var after = CapabilityEngine.Evaluate(machine, conditions).Machine.ToDictionary(c => c.Id, c => c.Operational);
        return new Criticality(componentId,
            [.. before.Where(c => !after[c.Id].Available).Select(c => c.Id)],
            [.. before.Where(c => after[c.Id].Available && after[c.Id].Max < c.Operational.Max).Select(c => new ReducedCapability(c.Id, c.Operational.Max!.Value, after[c.Id].Max!.Value))],
            [.. CapabilityEngine.Stopped(machine, conditions).Keys.Where(id => id != componentId)]);
    }

    private static WhatIfState State(MachineDefinition machine, IReadOnlyDictionary<string, ComponentCondition> conditions) =>
        new(CapabilityEngine.Evaluate(machine, conditions), [.. CapabilityEngine.Stopped(machine, conditions).Select(s => new StoppedComponent(s.Key, s.Value))]);
}
