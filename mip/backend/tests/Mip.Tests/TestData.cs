using System.Text.Json;
using System.Text.Json.Nodes;
using Mip.Application.Machines;
using Mip.Domain;

namespace Mip.Tests;

/// <summary>The definitions that ship with the platform: the tests run against what a user gets.</summary>
public static class TestData
{
    public static readonly string DefinitionsPath = Path.Combine(AppContext.BaseDirectory, "definitions");
    public static string FillingLineJson => File.ReadAllText(Path.Combine(DefinitionsPath, "machines", "filling-line-01.json"));
    public static MachineDefinition FillingLine => DefinitionValidator.Read(FillingLineJson).Definition!;
    public static FirmwareCatalog Catalog => FirmwareCatalog.Load(Path.Combine(DefinitionsPath, "firmware-catalog.json"));

    public static JsonNode Json(object value) => JsonSerializer.SerializeToNode(value, MipJson.Options)!;

    /// <summary>Every component online and running with its commissioned firmware, with changes for some.</summary>
    public static Dictionary<string, ComponentCondition> Healthy(MachineDefinition machine, params (string Id, Func<ComponentCondition, ComponentCondition> Change)[] changes)
    {
        var conditions = machine.Components.ToDictionary(c => c.Id, c => new ComponentCondition
        {
            FirmwareVersion = c.FirmwareVersion,
            Status = new DeviceStatus { Connectivity = Connectivity.Online, Operational = OperationalState.Running, Health = HealthState.Ok },
        });
        foreach (var (id, change) in changes) conditions[id] = change(conditions[id]);
        return conditions;
    }
}
