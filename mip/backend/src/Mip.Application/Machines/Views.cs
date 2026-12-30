using System.Text.Json.Nodes;
using Mip.Application.Operations;
using Mip.Domain;

namespace Mip.Application.Machines;

public enum StaleReason { TwinBackendUnavailable, AgentOffline, NeverReported, NoRecentReport }

/// <summary>Whether shown state is current. Stale state is still shown, but never as if it were live.</summary>
public sealed record Freshness(bool Stale, StaleReason? Reason, DateTimeOffset? LastReportAt);

public enum MachineConnectivity { Unknown, Online, Partial, Offline }

public sealed record MachineSummary
{
    public required string Id { get; init; }
    public required string Name { get; init; }
    public required string Manufacturer { get; init; }
    public required string Model { get; init; }
    public required string SerialNumber { get; init; }
    public string? Location { get; init; }
    public string? Description { get; init; }
    public required bool Simulated { get; init; }
    public required int DefinitionVersion { get; init; }
    /// <summary>Firmware the main controller reports.</summary>
    public string? SoftwareVersion { get; init; }
    public required MachineConnectivity Connectivity { get; init; }
    public required OperationalState Operational { get; init; }
    public required HealthState Health { get; init; }
    public required int ComponentCount { get; init; }
    public required int ComponentsOnline { get; init; }
    public required int ComponentsWithWarnings { get; init; }
    public required int ComponentsWithErrors { get; init; }
    public required int UpdatesAvailable { get; init; }
    public required Freshness Freshness { get; init; }
}

public sealed record MachineView
{
    public required MachineSummary Summary { get; init; }
    public required IReadOnlyList<ComponentView> Components { get; init; }
    public required IReadOnlyList<MachineWarning> Warnings { get; init; }
}

public sealed record MachineWarning(string? ComponentId, string? ComponentName, string Code, Severity Severity, string Message, DateTimeOffset? Since);

public sealed record ComponentView
{
    public required string DeviceId { get; init; }
    public required string Id { get; init; }
    public required string MachineId { get; init; }
    public string? ParentId { get; init; }
    public required string Name { get; init; }
    public required ComponentType Type { get; init; }
    public required bool Simulated { get; init; }
    public required string Manufacturer { get; init; }
    public required string Model { get; init; }
    /// <summary>What the definition registers; <see cref="Identity"/> is what the device reports.</summary>
    public required string RegisteredSerialNumber { get; init; }
    public required string RegisteredHardwareRevision { get; init; }
    public DeviceIdentity? Identity { get; init; }
    public required bool IdentityMismatch { get; init; }
    public required CommunicationDefinition Communication { get; init; }
    public required IReadOnlyList<DependencyDefinition> Dependencies { get; init; }
    public required IReadOnlyList<DocumentationReference> Documentation { get; init; }
    public required DeviceStatus Status { get; init; }
    public required Freshness Freshness { get; init; }
    public required IReadOnlyList<SignalDefinition> Signals { get; init; }
    public DeviceTelemetry? Telemetry { get; init; }
    public required IReadOnlyList<ParameterView> Configuration { get; init; }
    public required FirmwareView Firmware { get; init; }
    /// <summary>The device's latest report about carrying out an operation.</summary>
    public ExecutionReport? Execution { get; init; }
    public required IReadOnlyList<Operation> ActiveOperations { get; init; }
}

public sealed record ParameterView(ConfigurationParameter Definition, JsonValue? Reported, JsonValue? Desired, bool InSync);

public sealed record FirmwareView
{
    public required string CommissionedVersion { get; init; }
    public string? ReportedVersion { get; init; }
    public string? DesiredVersion { get; init; }
    public required FirmwareAssessment Assessment { get; init; }
}

/// <summary>The small part of a component that changes all the time; pushed to browsers instead of the whole view.</summary>
public sealed record ComponentLive(string MachineId, string ComponentId, DeviceStatus Status, DeviceTelemetry? Telemetry, Freshness Freshness);

public enum CheckResult { Passed, Attention, Failed, Unknown }
public sealed record DiagnosticCheck(string Id, string Name, CheckResult Result, string Detail);
public sealed record DiagnosticReport(string MachineId, string ComponentId, DateTimeOffset At, Freshness Freshness, IReadOnlyList<DiagnosticCheck> Checks, IReadOnlyList<DeviceError> Errors);
