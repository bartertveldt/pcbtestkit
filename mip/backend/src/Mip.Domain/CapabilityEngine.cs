using System.Globalization;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Mip.Domain;

public enum CapabilityLayer { Hardware, Firmware, Configured, Operational }

/// <summary>The value of a capability after one layer, and why that layer changed it (null when it did not).</summary>
public sealed record LayerResult(bool Available, double? Max, string? Reason);

public sealed record ComponentCapability
{
    public required string ComponentId { get; init; }
    public required string CapabilityId { get; init; }
    public required string Name { get; init; }
    public required CapabilityKind Kind { get; init; }
    public string? Unit { get; init; }
    /// <summary>The parameter that limits or switches this capability.</summary>
    public string? ConfigurationKey { get; init; }
    public required LayerResult Hardware { get; init; }
    public required LayerResult Firmware { get; init; }
    public required LayerResult Configured { get; init; }
    public required LayerResult Operational { get; init; }
    /// <summary>The last layer that reduced the value; null when the full hardware capability is usable.</summary>
    public CapabilityLayer? LimitedBy { get; init; }

    public LayerResult At(CapabilityLayer layer) => layer switch
    {
        CapabilityLayer.Hardware => Hardware,
        CapabilityLayer.Firmware => Firmware,
        CapabilityLayer.Configured => Configured,
        _ => Operational,
    };
}

public sealed record MachineCapability
{
    public required string Id { get; init; }
    public required string Name { get; init; }
    public string? Unit { get; init; }
    public string? Description { get; init; }
    public required AggregationRule Rule { get; init; }
    public required LayerResult Hardware { get; init; }
    public required LayerResult Firmware { get; init; }
    public required LayerResult Configured { get; init; }
    public required LayerResult Operational { get; init; }
    /// <summary>The input that decides the operational value.</summary>
    public CapabilityInput? Bottleneck { get; init; }
    public required IReadOnlyList<CapabilityInput> Inputs { get; init; }
}

public sealed record CapabilityReport(IReadOnlyList<MachineCapability> Machine, IReadOnlyList<ComponentCapability> Components);

/// <summary>What the engine needs to know about a component's live state. Null parts are unknown.</summary>
public sealed record ComponentCondition
{
    public string? FirmwareVersion { get; init; }
    public IReadOnlyDictionary<string, JsonValue> Configuration { get; init; } = new Dictionary<string, JsonValue>();
    public DeviceStatus? Status { get; init; }
    /// <summary>False when the last known state may be out of date, so nothing can be said about operation now.</summary>
    public bool IsCurrent { get; init; } = true;
}

/// <summary>
/// Derives what a machine can do from its components: deterministic rules over the definition and the reported state.
/// Every layer starts from the one before and can only take away.
/// </summary>
public static class CapabilityEngine
{
    public static CapabilityReport Evaluate(MachineDefinition machine, IReadOnlyDictionary<string, ComponentCondition> conditions)
    {
        var unavailable = new Dictionary<string, string?>();
        var components = machine.Components
            .SelectMany(c => c.Capabilities.Select(cap => EvaluateComponent(machine, c, cap, conditions, unavailable)))
            .ToList();
        var lookup = components.ToDictionary(c => (c.ComponentId, c.CapabilityId));
        return new CapabilityReport(machine.Capabilities.Select(rule => EvaluateMachine(machine, rule, lookup)).ToList(), components);
    }

    /// <summary>The components that cannot operate, each with the reason: a problem of its own or of something it needs.</summary>
    public static IReadOnlyDictionary<string, string> Stopped(MachineDefinition machine, IReadOnlyDictionary<string, ComponentCondition> conditions)
    {
        var known = new Dictionary<string, string?>();
        return machine.Components.Select(c => (c.Id, Reason: WhyUnavailable(machine, c, conditions, known, [])))
            .Where(c => c.Reason is not null).ToDictionary(c => c.Id, c => c.Reason!);
    }

    private static ComponentCapability EvaluateComponent(MachineDefinition machine, ComponentDefinition component, CapabilityDefinition cap,
        IReadOnlyDictionary<string, ComponentCondition> conditions, Dictionary<string, string?> unavailable)
    {
        var condition = conditions.GetValueOrDefault(component.Id) ?? new ComponentCondition();
        var hardware = new LayerResult(true, cap.HardwareMax, null);
        var firmware = ApplyFirmware(cap, hardware, condition.FirmwareVersion ?? component.FirmwareVersion);
        var configured = ApplyConfiguration(component, cap, firmware, condition);
        var operational = ApplyOperation(cap, configured, condition, WhyUnavailable(machine, component, conditions, unavailable, []));

        CapabilityLayer? limitedBy = null;
        if (firmware.Reason is not null) limitedBy = CapabilityLayer.Firmware;
        if (configured.Reason is not null) limitedBy = CapabilityLayer.Configured;
        if (operational.Reason is not null) limitedBy = CapabilityLayer.Operational;
        return new ComponentCapability
        {
            ComponentId = component.Id, CapabilityId = cap.Id, Name = cap.Name, Kind = cap.Kind, Unit = cap.Unit, ConfigurationKey = cap.ConfigurationKey,
            Hardware = hardware, Firmware = firmware, Configured = configured, Operational = operational, LimitedBy = limitedBy,
        };
    }

    private static LayerResult ApplyFirmware(CapabilityDefinition cap, LayerResult input, string firmwareVersion)
    {
        if (cap.Firmware.Count == 0) return input with { Reason = null };
        if (!SemanticVersion.TryParse(firmwareVersion, out var version))
            return new LayerResult(false, null, $"The firmware version '{firmwareVersion}' is not known.");
        var limit = cap.Firmware.FirstOrDefault(f => VersionRange.Parse(f.Versions).Contains(version));
        if (limit is null || !limit.Available) return new LayerResult(false, null, $"Firmware {version} does not support this.");
        return limit.Max < input.Max
            ? new LayerResult(true, limit.Max, $"Firmware {version} limits this to {Format(limit.Max.Value, cap.Unit)}.")
            : input with { Reason = null };
    }

    private static LayerResult ApplyConfiguration(ComponentDefinition component, CapabilityDefinition cap, LayerResult input, ComponentCondition condition)
    {
        if (!input.Available || cap.ConfigurationKey is null) return input with { Reason = null };
        var parameter = component.Configuration.First(p => p.Key == cap.ConfigurationKey);
        var value = condition.Configuration.GetValueOrDefault(cap.ConfigurationKey) ?? parameter.Default;
        if (cap.Kind == CapabilityKind.Flag)
            return value.GetValueKind() == JsonValueKind.True ? input with { Reason = null } : new LayerResult(false, null, $"'{parameter.Name}' is switched off.");
        return ConfigurationValidator.AsNumber(value) is { } max && max < input.Max
            ? new LayerResult(true, max, $"'{parameter.Name}' is set to {Format(max, parameter.Unit)}.")
            : input with { Reason = null };
    }

    private static LayerResult ApplyOperation(CapabilityDefinition cap, LayerResult input, ComponentCondition condition, string? unavailable)
    {
        if (!input.Available) return input with { Reason = null };
        if (unavailable is not null) return new LayerResult(false, null, unavailable);
        return condition.Status?.Health == HealthState.Warning && cap.WarningDerating < 1 && input.Max is { } max
            ? new LayerResult(true, max * cap.WarningDerating,
                $"Derated to {cap.WarningDerating.ToString("0.#%", CultureInfo.InvariantCulture)} while the component reports a warning.")
            : input with { Reason = null };
    }

    /// <summary>Why a component cannot operate now, following its required dependencies; null when it can.</summary>
    private static string? WhyUnavailable(MachineDefinition machine, ComponentDefinition component,
        IReadOnlyDictionary<string, ComponentCondition> conditions, Dictionary<string, string?> known, HashSet<string> visiting)
    {
        if (known.TryGetValue(component.Id, out var reason)) return reason;
        if (!visiting.Add(component.Id)) return null;   // dependencies may be mutual; the other components decide
        reason = OwnProblem(component, conditions.GetValueOrDefault(component.Id));
        if (reason is null)
        {
            foreach (var dependency in component.Dependencies.Where(d => d.Required))
            {
                if (machine.FindComponent(dependency.ComponentId) is not { } other) continue;
                if (WhyUnavailable(machine, other, conditions, known, visiting) is not { } cause) continue;
                reason = $"Depends on {other.Name}: {cause}";
                break;
            }
        }
        visiting.Remove(component.Id);
        // Inside a dependency cycle a "can operate" is provisional, so only certain answers are kept.
        if (reason is not null || visiting.Count == 0) known[component.Id] = reason;
        return reason;
    }

    private static string? OwnProblem(ComponentDefinition component, ComponentCondition? condition) => condition switch
    {
        null or { Status: null } => $"{component.Name} has not reported its state.",
        { IsCurrent: false } => $"The state of {component.Name} may be out of date.",
        { Status.Connectivity: not Connectivity.Online } => $"{component.Name} is offline.",
        { Status.Operational: OperationalState.Fault } => $"{component.Name} reports a fault.",
        { Status.Operational: OperationalState.Updating } => $"{component.Name} is updating its firmware.",
        _ => null,
    };

    private static MachineCapability EvaluateMachine(MachineDefinition machine, MachineCapabilityRule rule,
        Dictionary<(string, string), ComponentCapability> lookup)
    {
        var inputs = rule.Inputs.Select(i => (Input: i, Capability: lookup[(i.ComponentId, i.CapabilityId)])).ToList();

        (LayerResult Result, CapabilityInput? Bottleneck) At(CapabilityLayer layer)
        {
            var missing = inputs.FirstOrDefault(i => !i.Capability.At(layer).Available);
            if (rule.Rule == AggregationRule.All)
                return missing.Input is null ? (new LayerResult(true, null, null), null) : (new LayerResult(false, null, Why(missing)), missing.Input);
            if (rule.Rule == AggregationRule.Sum)
            {
                var sum = inputs.Where(i => i.Capability.At(layer).Available).Sum(i => i.Capability.At(layer).Max!.Value * i.Input.Factor);
                return (new LayerResult(sum > 0, sum, missing.Input is null ? null : Why(missing)), missing.Input);
            }
            if (missing.Input is not null) return (new LayerResult(false, null, Why(missing)), missing.Input);
            var weakest = inputs.MinBy(i => i.Capability.At(layer).Max!.Value * i.Input.Factor);
            var limiting = weakest.Capability;
            var reason = Enum.GetValues<CapabilityLayer>().Where(l => l <= layer).Select(l => limiting.At(l).Reason).LastOrDefault(r => r is not null);
            return (new LayerResult(true, limiting.At(layer).Max!.Value * weakest.Input.Factor,
                $"Limited by {ComponentName(weakest.Input)} ({limiting.Name})." + (reason is null ? "" : $" {reason}")), weakest.Input);

            string Why((CapabilityInput Input, ComponentCapability Capability) i) =>
                Enum.GetValues<CapabilityLayer>().Where(l => l <= layer).Select(l => i.Capability.At(l).Reason).LastOrDefault(r => r is not null)
                ?? $"{ComponentName(i.Input)} is not available.";
        }

        string ComponentName(CapabilityInput i) => machine.FindComponent(i.ComponentId)!.Name;

        var operational = At(CapabilityLayer.Operational);
        return new MachineCapability
        {
            Id = rule.Id, Name = rule.Name, Unit = rule.Unit, Description = rule.Description, Rule = rule.Rule, Inputs = rule.Inputs,
            Hardware = At(CapabilityLayer.Hardware).Result, Firmware = At(CapabilityLayer.Firmware).Result,
            Configured = At(CapabilityLayer.Configured).Result, Operational = operational.Result, Bottleneck = operational.Bottleneck,
        };
    }

    private static string Format(double value, string? unit) =>
        $"{value.ToString("#,0.###", CultureInfo.InvariantCulture)} {unit}".TrimEnd();
}
