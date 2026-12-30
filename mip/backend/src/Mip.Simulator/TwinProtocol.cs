using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Mip.Domain;

namespace Mip.Simulator;

public abstract record DeviceCommand(string DeviceId);
public sealed record ConfigureCommand(string DeviceId, IReadOnlyDictionary<string, JsonValue> Values, string OperationId) : DeviceCommand(DeviceId);
public sealed record UpdateFirmwareCommand(string DeviceId, DesiredFirmware Target) : DeviceCommand(DeviceId);
public sealed record ScenarioCommand(string DeviceId, string Scenario) : DeviceCommand(DeviceId);

/// <summary>
/// What travels over MQTT between a machine's agent and the twin backend: Ditto Protocol envelopes. This is the only place
/// on the machine side that knows them.
/// </summary>
public static class TwinProtocol
{
    public static string UpTopic(string deviceId) => "mip/up/" + deviceId.Replace('.', '/');
    public static string DownTopic(string machineId) => "mip/down/" + machineId;

    /// <summary>Reported state: a merge into the features' properties. Members set to null are removed.</summary>
    public static byte[] Report(string ns, string deviceId, IReadOnlyDictionary<string, JsonObject> features) => Encoding.UTF8.GetBytes(new JsonObject
    {
        ["topic"] = $"{ns}/{deviceId}/things/twin/commands/merge",
        ["headers"] = new JsonObject { ["content-type"] = "application/merge-patch+json", ["response-required"] = false },
        ["path"] = "/features",
        ["value"] = new JsonObject(features.Select(f => KeyValuePair.Create(f.Key, (JsonNode?)new JsonObject { ["properties"] = f.Value.DeepClone() }))),
    }.ToJsonString());

    /// <summary>A command for a device, or null for anything this agent has no use for.</summary>
    public static DeviceCommand? Read(ReadOnlySpan<byte> payload)
    {
        try
        {
            if (JsonNode.Parse(payload) is not JsonObject envelope) return null;
            var topic = envelope["topic"]?.GetValue<string>().Split('/');
            if (topic is not { Length: >= 6 }) return null;
            var deviceId = topic[1];
            var value = envelope["value"];
            return (topic[3], topic[4], envelope["path"]?.GetValue<string>()) switch
            {
                ("live", "messages", "/inbox/messages/simulate") when value?["scenario"] is { } s => new ScenarioCommand(deviceId, s.GetValue<string>()),
                ("twin", "events", "/features/configuration/desiredProperties") when value.Deserialize<ConfigurationState>(MipJson.Options) is { OperationId: { } id } c
                    => new ConfigureCommand(deviceId, c.Values, id),
                ("twin", "events", "/features/firmware/desiredProperties") when value.Deserialize<DesiredFirmware>(MipJson.Options) is { } f
                    => new UpdateFirmwareCommand(deviceId, f),
                _ => null,
            };
        }
        catch (Exception e) when (e is JsonException or InvalidOperationException) { return null; }
    }

    /// <summary>The merge patch that turns one object into the other; null when they are equal.</summary>
    public static JsonObject? Difference(JsonObject before, JsonObject after)
    {
        var patch = new JsonObject();
        foreach (var (key, value) in after)
        {
            if (JsonNode.DeepEquals(before[key], value)) continue;
            patch[key] = before[key] is JsonObject a && value is JsonObject b ? Difference(a, b) : value?.DeepClone();
        }
        foreach (var (key, value) in before) if (value is not null && !after.ContainsKey(key)) patch[key] = null;
        return patch.Count == 0 ? null : patch;
    }
}
