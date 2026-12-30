using System.Text.Json.Nodes;

namespace Mip.Domain;

public enum Connectivity { Unknown, Online, Offline }
public enum OperationalState { Unknown, Running, Idle, Stopped, Fault, Updating }
public enum HealthState { Unknown, Ok, Warning, Error }
public enum Severity { Info, Warning, Error }

public sealed record DeviceError(string Code, string Message, Severity Severity, DateTimeOffset Since);

public sealed record DeviceIdentity
{
    public required string Manufacturer { get; init; }
    public required string Model { get; init; }
    public required string SerialNumber { get; init; }
    public required string HardwareRevision { get; init; }
    public bool Simulated { get; init; }
}

public sealed record DeviceStatus
{
    public Connectivity Connectivity { get; init; }
    public OperationalState Operational { get; init; }
    public HealthState Health { get; init; }
    public IReadOnlyList<DeviceError> Errors { get; init; } = [];
}

public sealed record DeviceTelemetry
{
    public DateTimeOffset? Timestamp { get; init; }
    public IReadOnlyDictionary<string, double> Values { get; init; } = new Dictionary<string, double>();
}

/// <summary>Configuration values together with the operation that set them.</summary>
public sealed record ConfigurationState
{
    public IReadOnlyDictionary<string, JsonValue> Values { get; init; } = new Dictionary<string, JsonValue>();
    public string? OperationId { get; init; }
}

public sealed record DesiredFirmware
{
    public required string Version { get; init; }
    public required string OperationId { get; init; }
    public required string Sha256 { get; init; }
}

/// <summary>
/// What the device itself says about carrying out an operation. A desired value in the twin is only a request;
/// this is the only evidence that a device did something.
/// </summary>
public sealed record ExecutionReport
{
    public required string OperationId { get; init; }
    public required ExecutionPhase Phase { get; init; }
    public int Progress { get; init; }
    public string? Message { get; init; }
    public ChecksumResult Checksum { get; init; }
    public DateTimeOffset Timestamp { get; init; }
}

public enum ExecutionPhase { Received, Downloading, Verifying, Installing, Restarting, Applying, Succeeded, Failed }
public enum ChecksumResult { NotChecked, Matched, Mismatched }

/// <summary>Names of the twin's features. Devices write "reported", the application writes "desired".</summary>
public static class TwinFeatures
{
    public const string Identity = "identity";
    public const string Status = "status";
    public const string Telemetry = "telemetry";
    public const string Configuration = "configuration";
    public const string Firmware = "firmware";
    public const string Execution = "execution";
    public const string Agent = "agent";

    public static readonly IReadOnlyList<string> ReportedByDevices =
        [Identity, Status, Telemetry, Configuration, Firmware, Execution, Agent];
    public static readonly IReadOnlyList<string> DesiredByApplication = [Configuration, Firmware];
}

/// <summary>Device IDs are unique across machines: "machine" or "machine.component".</summary>
public static class DeviceId
{
    public static string For(string machineId, string? componentId = null) =>
        componentId is null ? machineId : $"{machineId}.{componentId}";

    public static (string MachineId, string? ComponentId) Split(string deviceId)
    {
        var dot = deviceId.IndexOf('.');
        return dot < 0 ? (deviceId, null) : (deviceId[..dot], deviceId[(dot + 1)..]);
    }
}
