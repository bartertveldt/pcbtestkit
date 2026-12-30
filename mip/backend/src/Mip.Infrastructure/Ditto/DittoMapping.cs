using System.Text.Json.Nodes;
using Mip.Application.Twins;
using Mip.Domain;

namespace Mip.Infrastructure.Ditto;

/// <summary>
/// Translates between Ditto's model (attributes, features with properties and desiredProperties) and the application's
/// neutral one (registry, features with reported and desired). Ditto's vocabulary stays inside this namespace.
/// </summary>
public static class DittoMapping
{
    public static string ThingId(string ns, string deviceId) => $"{ns}:{deviceId}";
    public static string DeviceIdOf(string thingId) => thingId[(thingId.IndexOf(':') + 1)..];
    public static string PolicyId(string ns, string machineId) => $"{ns}:policy.{machineId}";

    public static TwinEntity ToEntity(JsonObject thing) =>
        new(DeviceIdOf(thing["thingId"]!.GetValue<string>()), thing["_revision"]!.GetValue<long>(), ToNeutral([], thing) as JsonObject ?? []);

    /// <summary>One change notification from "GET /api/2/things" (SSE) with the fields thingId, _revision and _context.</summary>
    public static TwinEvent? ToEvent(JsonObject data)
    {
        var topic = data["_context"]?["topic"]?.GetValue<string>();
        // namespace/name/things/twin/events/action
        var parts = topic?.Split('/');
        if (parts is not [_, _, "things", "twin", "events", var actionName]) return null;
        TwinAction? action = actionName switch
        {
            "created" => TwinAction.Created, "modified" => TwinAction.Modified, "merged" => TwinAction.Merged, "deleted" => TwinAction.Deleted, _ => null,
        };
        if (action is null || data["_revision"]?.GetValue<long>() is not { } revision) return null;
        var path = (data["_context"]!["path"]?.GetValue<string>() ?? "/").Split('/', StringSplitOptions.RemoveEmptyEntries)
            .Select(s => s.Replace("~1", "/", StringComparison.Ordinal).Replace("~0", "~", StringComparison.Ordinal)).ToArray();
        return new TwinEvent(DeviceIdOf(data["thingId"]!.GetValue<string>()), revision, action.Value, NeutralPath(path), ToNeutral(path, data["_context"]!["value"]));
    }

    private static string[] NeutralPath(string[] path) => path switch
    {
        ["attributes", .. var rest] => ["registry", .. rest],
        ["features", var id, "properties", .. var rest] => ["features", id, "reported", .. rest],
        ["features", var id, "desiredProperties", .. var rest] => ["features", id, "desired", .. rest],
        _ => path,
    };

    private static JsonNode? ToNeutral(string[] path, JsonNode? value)
    {
        if (value is not JsonObject o) return value?.DeepClone();
        return path switch
        {
            [] => Object(("registry", o["attributes"]?.DeepClone()), ("features", ToNeutral(["features"], o["features"]))),
            ["features"] => new JsonObject(o.Select(f => KeyValuePair.Create(f.Key, ToNeutral(["features", f.Key], f.Value)))),
            ["features", _] => Object(o.Where(p => p.Key is "properties" or "desiredProperties")
                .Select(p => (p.Key == "properties" ? "reported" : "desired", p.Value?.DeepClone())).ToArray()),
            _ => o.DeepClone(),
        };
    }

    private static JsonObject Object(params (string Key, JsonNode? Value)[] members) =>
        new(members.Where(m => m.Value is not null).Select(m => KeyValuePair.Create(m.Key, m.Value)));

    /// <summary>
    /// The access policy of one machine. The application cannot write reported state and the device gateway cannot write
    /// anything else, so neither can pretend to be the other.
    /// </summary>
    public static JsonObject Policy(DittoOptions options)
    {
        static JsonObject Entry(string subject, string type, params (string Resource, string[] Grant)[] resources) => new()
        {
            ["subjects"] = new JsonObject { [subject] = new JsonObject { ["type"] = type } },
            ["resources"] = new JsonObject(resources.Select(r => KeyValuePair.Create(r.Resource, (JsonNode?)new JsonObject
            {
                ["grant"] = new JsonArray([.. r.Grant.Select(g => (JsonNode)g)]), ["revoke"] = new JsonArray(),
            }))),
        };
        string[] read = ["READ"], write = ["WRITE"], readWrite = ["READ", "WRITE"];
        return new JsonObject
        {
            ["entries"] = new JsonObject
            {
                ["provisioner"] = Entry($"nginx:{options.Provisioner.UserName}", "MIP provisioning", ("policy:/", readWrite), ("thing:/", readWrite)),
                ["reader"] = Entry($"nginx:{options.Reader.UserName}", "MIP read model", ("thing:/", read)),
                ["service"] = Entry($"nginx:{options.Service.UserName}", "MIP requests",
                    [("thing:/", read), ("message:/", write), .. TwinFeatures.DesiredByApplication.Select(f => ($"thing:/features/{f}/desiredProperties", write))]),
                ["devices"] = Entry("mip:device-gateway", "Devices through MQTT",
                    [("thing:/", read), ("message:/", read), .. TwinFeatures.ReportedByDevices.Select(f => ($"thing:/features/{f}/properties", write))]),
            },
        };
    }
}
