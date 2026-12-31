using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;

namespace Mip.Domain;

/// <summary>
/// The engineering definition of a machine: what it is made of, how the parts relate, and what they can do.
/// It says nothing about live state, which comes from the devices through the digital twin.
/// </summary>
public sealed record MachineDefinition
{
    public int SchemaVersion { get; init; } = 1;
    public required string Id { get; init; }
    public required string Name { get; init; }
    public required string Manufacturer { get; init; }
    public required string Model { get; init; }
    public required string SerialNumber { get; init; }
    public string? Location { get; init; }
    public string? Description { get; init; }
    public bool Simulated { get; init; }
    public IReadOnlyList<ComponentDefinition> Components { get; init; } = [];
    public IReadOnlyList<MachineCapabilityRule> Capabilities { get; init; } = [];

    public ComponentDefinition? FindComponent(string componentId) =>
        Components.FirstOrDefault(c => c.Id == componentId);
}

public sealed record ComponentDefinition
{
    public required string Id { get; init; }
    public required string Name { get; init; }
    public required ComponentType Type { get; init; }
    /// <summary>The component this one hangs under in the hierarchy; null directly under the machine.</summary>
    public string? ParentId { get; init; }
    public required string Manufacturer { get; init; }
    public required string Model { get; init; }
    public required string SerialNumber { get; init; }
    public required string HardwareRevision { get; init; }
    /// <summary>The firmware the component was commissioned with. The running version is reported by the device.</summary>
    public required string FirmwareVersion { get; init; }
    public bool Simulated { get; init; }
    public required CommunicationDefinition Communication { get; init; }
    public IReadOnlyList<DependencyDefinition> Dependencies { get; init; } = [];
    public IReadOnlyList<DocumentationReference> Documentation { get; init; } = [];
    public IReadOnlyList<ConfigurationParameter> Configuration { get; init; } = [];
    public IReadOnlyList<CapabilityDefinition> Capabilities { get; init; } = [];
    public IReadOnlyList<SignalDefinition> Telemetry { get; init; } = [];
    public IReadOnlyList<MaintenanceTask> Maintenance { get; init; } = [];
}

/// <summary>Work that keeps a component healthy: due after some running hours, when a signal says so, or both.</summary>
public sealed record MaintenanceTask
{
    public required string Id { get; init; }
    public required string Name { get; init; }
    /// <summary>Signals that show the wear this work removes. A rising one calls for the work before its limit.</summary>
    public IReadOnlyList<string> Signals { get; init; } = [];
    public double? EveryRunningHours { get; init; }
    public int? DurationMinutes { get; init; }
}

public enum ComponentType
{
    MainController, Plc, MotorController, Sensor, Actuator, CommunicationInterface, SafetyDevice, Other
}

public sealed record CommunicationDefinition
{
    public required CommunicationProtocol Protocol { get; init; }
    public string? Address { get; init; }
}

public enum CommunicationProtocol { ModbusTcp, OpcUa, Mqtt, Can, Serial, Http, Internal }

public sealed record DependencyDefinition
{
    public required string ComponentId { get; init; }
    public required DependencyKind Kind { get; init; }
    /// <summary>When true, the component cannot operate while the other one is unavailable.</summary>
    public bool Required { get; init; } = true;
}

public enum DependencyKind { Control, Feedback, Communication, Power, Safety }

public sealed record DocumentationReference
{
    public required string Title { get; init; }
    public required string Url { get; init; }
}

public sealed record ConfigurationParameter
{
    public required string Key { get; init; }
    public required string Name { get; init; }
    public required ParameterType Type { get; init; }
    public string? Unit { get; init; }
    public required JsonValue Default { get; init; }
    public double? Min { get; init; }
    public double? Max { get; init; }
    public IReadOnlyList<string>? Options { get; init; }
    public bool ReadOnly { get; init; }
}

public enum ParameterType { Number, Boolean, Choice }

public sealed record SignalDefinition
{
    public required string Key { get; init; }
    public required string Name { get; init; }
    public required string Unit { get; init; }
    public double? WarnAbove { get; init; }
    public double? ErrorAbove { get; init; }
    /// <summary>Typical value in operation; the simulator generates data around it.</summary>
    public double Nominal { get; init; }
    /// <summary>The configuration parameter that holds this signal's setpoint, if there is one.</summary>
    public string? SetpointKey { get; init; }
}

/// <summary>One thing a component can do, with every layer that can limit it.</summary>
public sealed record CapabilityDefinition
{
    public required string Id { get; init; }
    public required string Name { get; init; }
    public required CapabilityKind Kind { get; init; }
    public string? Unit { get; init; }
    /// <summary>Upper limit of the hardware (range capabilities).</summary>
    public double? HardwareMax { get; init; }
    /// <summary>Limits or feature gates per firmware version range. The first range that matches applies.</summary>
    public IReadOnlyList<FirmwareLimit> Firmware { get; init; } = [];
    /// <summary>Configuration parameter that limits (number) or enables (boolean) the capability.</summary>
    public string? ConfigurationKey { get; init; }
    /// <summary>Share of the configured value that remains while the component reports a warning; 1 = no derating.</summary>
    public double WarningDerating { get; init; } = 1;
}

public enum CapabilityKind { Range, Flag }

public sealed record FirmwareLimit
{
    /// <summary>For example "&gt;=2.0.0 &lt;3.0.0".</summary>
    public required string Versions { get; init; }
    public double? Max { get; init; }
    public bool Available { get; init; } = true;
}

/// <summary>What the machine as a whole can do, derived from its components.</summary>
public sealed record MachineCapabilityRule
{
    public required string Id { get; init; }
    public required string Name { get; init; }
    public string? Unit { get; init; }
    public string? Description { get; init; }
    public required AggregationRule Rule { get; init; }
    public required IReadOnlyList<CapabilityInput> Inputs { get; init; }
}

/// <summary>Min: the weakest input limits the machine. Sum: inputs add up. All: every input must be available.</summary>
public enum AggregationRule { Min, Sum, All }

public sealed record CapabilityInput
{
    public required string ComponentId { get; init; }
    public required string CapabilityId { get; init; }
    /// <summary>Converts the component's unit to the machine's (for example rpm to bottles per minute).</summary>
    public double Factor { get; init; } = 1;
}

public static class MipJson
{
    /// <summary>One JSON dialect for definitions, the API and the twin: camelCase, enums as kebab-case strings.</summary>
    public static readonly JsonSerializerOptions Options = Create(new JsonSerializerOptions(JsonSerializerDefaults.Web));

    public static readonly JsonSerializerOptions Strict = new(Options)
    {
        UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
        WriteIndented = true,
    };

    public static JsonSerializerOptions Create(JsonSerializerOptions options)
    {
        options.Converters.Add(new JsonStringEnumConverter(JsonNamingPolicy.KebabCaseLower, allowIntegerValues: false));
        options.DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull;
        options.NumberHandling = JsonNumberHandling.Strict;
        options.RespectNullableAnnotations = true;
        return options;
    }
}
