using System.Text.Json;
using System.Text.Json.Nodes;
using Mip.Domain;

namespace Mip.Application.Twins;

/// <summary>Typed, immutable view of one device's twin at one revision.</summary>
public sealed record DeviceTwin
{
    public required string DeviceId { get; init; }
    public required long Revision { get; init; }
    /// <summary>When the application last saw the device report anything.</summary>
    public DateTimeOffset? LastReportAt { get; init; }

    // Reported by the device.
    public DeviceIdentity? Identity { get; init; }
    public DeviceStatus? Status { get; init; }
    public DeviceTelemetry? Telemetry { get; init; }
    public ConfigurationState? Configuration { get; init; }
    public string? FirmwareVersion { get; init; }
    public ExecutionReport? Execution { get; init; }
    public AgentState? Agent { get; init; }

    // Requested by the application.
    public ConfigurationState? DesiredConfiguration { get; init; }
    public DesiredFirmware? DesiredFirmware { get; init; }

    public static DeviceTwin Parse(string deviceId, long revision, JsonObject state, DateTimeOffset? lastReportAt)
    {
        T? Read<T>(string feature, string part) where T : class
        {
            // A device can report anything: one malformed feature must not hide the others.
            try { return state["features"]?[feature]?[part]?.Deserialize<T>(MipJson.Options); }
            catch (Exception e) when (e is JsonException or InvalidOperationException or FormatException) { return null; }
        }

        return new DeviceTwin
        {
            DeviceId = deviceId, Revision = revision, LastReportAt = lastReportAt,
            Identity = Read<DeviceIdentity>(TwinFeatures.Identity, "reported"),
            Status = Read<DeviceStatus>(TwinFeatures.Status, "reported"),
            Telemetry = Read<DeviceTelemetry>(TwinFeatures.Telemetry, "reported"),
            Configuration = Read<ConfigurationState>(TwinFeatures.Configuration, "reported"),
            FirmwareVersion = Read<FirmwareState>(TwinFeatures.Firmware, "reported")?.Version,
            Execution = Read<ExecutionReport>(TwinFeatures.Execution, "reported"),
            Agent = Read<AgentState>(TwinFeatures.Agent, "reported"),
            DesiredConfiguration = Read<ConfigurationState>(TwinFeatures.Configuration, "desired"),
            DesiredFirmware = Read<DesiredFirmware>(TwinFeatures.Firmware, "desired"),
        };
    }

    private sealed record FirmwareState { public string? Version { get; init; } }
}

public sealed record AgentState
{
    public bool Connected { get; init; }
    public string? Version { get; init; }
    public DateTimeOffset? Since { get; init; }
}
