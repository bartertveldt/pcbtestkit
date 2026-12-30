using System.Text.Json.Nodes;
using Mip.Domain;

namespace Mip.Tests;

public class VersionTests
{
    [Theory]
    [InlineData("1.2.3", true)]
    [InlineData("1.2", false)]
    [InlineData("1.2.x", false)]
    [InlineData("-1.2.3", false)]
    [InlineData(" 1.2.3", false)]
    [InlineData(null, false)]
    public void Only_three_plain_numbers_are_a_version(string? text, bool valid) => Assert.Equal(valid, SemanticVersion.TryParse(text, out _));

    [Fact]
    public void Versions_compare_as_numbers() => Assert.True(SemanticVersion.Parse("2.10.0").CompareTo(SemanticVersion.Parse("2.9.9")) > 0);

    [Theory]
    [InlineData("*", "0.0.1", true)]
    [InlineData(">=2.0.0 <3.0.0", "2.9.9", true)]
    [InlineData(">=2.0.0 <3.0.0", "3.0.0", false)]
    [InlineData("1.0.0", "1.0.0", true)]
    [InlineData("1.0.0", "1.0.1", false)]
    public void Every_term_of_a_range_must_hold(string range, string version, bool inside) =>
        Assert.Equal(inside, VersionRange.Parse(range).Contains(SemanticVersion.Parse(version)));

    [Theory]
    [InlineData("")]
    [InlineData(">=2")]
    [InlineData("latest")]
    public void An_unreadable_range_is_refused(string range) => Assert.False(VersionRange.TryParse(range, out _));
}

public class DefinitionValidatorTests
{
    [Fact]
    public void Every_shipped_definition_is_valid()
    {
        var files = Directory.GetFiles(Path.Combine(TestData.DefinitionsPath, "machines"), "*.json");
        Assert.NotEmpty(files);
        Assert.All(files, f => Assert.Empty(DefinitionValidator.Read(File.ReadAllText(f)).Issues));
    }

    [Fact]
    public void The_example_line_has_the_required_mix_of_components()
    {
        var counts = TestData.FillingLine.Components.CountBy(c => c.Type).ToDictionary();
        Assert.True(counts[ComponentType.MainController] >= 1);
        Assert.True(counts[ComponentType.Plc] >= 1);
        Assert.True(counts[ComponentType.MotorController] >= 2);
        Assert.True(counts[ComponentType.Sensor] >= 3);
        Assert.True(counts[ComponentType.Actuator] >= 2);
        Assert.All(TestData.FillingLine.Components, c => Assert.True(c.Simulated));
    }

    public static TheoryData<string, Action<JsonObject>> Mistakes => new()
    {
        { "duplicate ID", m => m["components"]!.AsArray().Add(m["components"]![0]!.DeepClone()) },
        { "unknown parent", m => m["components"]![1]!["parentId"] = "nowhere" },
        { "own parent", m => m["components"]![1]!["parentId"] = m["components"]![1]!["id"]!.DeepClone() },
        { "unknown dependency", m => m["components"]![1]!["dependencies"]!.AsArray().Add(new JsonObject { ["componentId"] = "nowhere", ["kind"] = "control" }) },
        { "unreadable firmware version", m => m["components"]![0]!["firmwareVersion"] = "v4" },
        { "unknown type", m => m["components"]![0]!["type"] = "toaster" },
        { "missing name", m => m.Remove("name") },
        { "ID that is not usable in a twin or topic", m => m["id"] = "line/1 #" },
        { "script as documentation link", m => m["components"]![0]!["documentation"]![0]!["url"] = "javascript:alert(1)" },
        { "capability of an unknown component", m => m["capabilities"]![0]!["inputs"]![0]!["componentId"] = "nowhere" },
        { "default outside its limits", m => m["components"]![0]!["configuration"]![1]!["default"] = 1 },
    };

    [Theory]
    [MemberData(nameof(Mistakes))]
    public void Mistakes_are_reported(string what, Action<JsonObject> change)
    {
        var json = JsonNode.Parse(TestData.FillingLineJson)!.AsObject();
        change(json);
        Assert.True(DefinitionValidator.Read(json.ToJsonString()).Issues.Count > 0, $"Not noticed: {what}");
    }

    [Fact]
    public void Text_that_is_not_json_is_an_issue_and_not_an_exception() => Assert.NotEmpty(DefinitionValidator.Read("{ no").Issues);
}

public class ConfigurationValidatorTests
{
    private static readonly ComponentDefinition Drive = TestData.FillingLine.FindComponent("drive-filler")!;
    private static IReadOnlyList<ValidationIssue> Validate(string key, JsonNode? value) => ConfigurationValidator.Validate(Drive, new Dictionary<string, JsonNode?> { [key] = value });

    [Fact]
    public void A_value_within_its_limits_is_accepted() => Assert.Empty(Validate("setpointRpm", 1200));

    [Fact]
    public void Wrong_values_are_refused()
    {
        Assert.Single(Validate("setpointRpm", 99999));
        Assert.Single(Validate("setpointRpm", -1));
        Assert.Single(Validate("setpointRpm", "fast"));
        Assert.Single(Validate("setpointRpm", null));
        Assert.Single(Validate("energyRecovery", 1));
        Assert.Single(Validate("register40001", 5));
        Assert.Single(ConfigurationValidator.Validate(Drive, new Dictionary<string, JsonNode?>()));
    }
}

public class FirmwareCompatibilityTests
{
    private static readonly MachineDefinition Machine = TestData.FillingLine;

    private static FirmwareAssessment Assess(string id, string revision, string version, string? plc = "3.4.1") =>
        FirmwareCompatibility.Assess(TestData.Catalog.Releases, Machine, Machine.FindComponent(id)!, revision, version, _ => plc);

    [Fact]
    public void The_newest_compatible_release_is_offered()
    {
        var result = Assess("drive-conveyor", "B", "2.1.0");
        Assert.Equal((CompatibilityStatus.Compatible, "2.2.0"), (result.Status, result.Release!.Version));
    }

    [Fact]
    public void Every_reason_against_a_release_is_given()
    {
        var result = Assess("drive-filler", "B", "2.2.0");
        Assert.Equal(CompatibilityStatus.Incompatible, result.Status);
        Assert.Equal(["Needs hardware revision C; this component has B.", "Line PLC must run >=3.5.0; it runs 3.4.1."], result.Reasons);
    }

    [Fact]
    public void A_release_becomes_compatible_when_hardware_and_dependencies_allow_it() =>
        Assert.Equal((CompatibilityStatus.Compatible, "3.0.0"), Assess("drive-filler", "C", "2.2.0", plc: "3.5.0") is var r ? (r.Status, r.Release!.Version) : default);

    [Fact]
    public void An_unknown_dependency_version_is_not_assumed_to_fit() =>
        Assert.Equal(CompatibilityStatus.Incompatible, Assess("drive-filler", "C", "2.2.0", plc: null).Status);

    [Fact]
    public void The_newest_version_is_up_to_date() => Assert.Equal(CompatibilityStatus.UpToDate, Assess("drive-filler", "C", "3.0.0", "3.5.0").Status);
}

public class CapabilityEngineTests
{
    private static readonly MachineDefinition Machine = TestData.FillingLine;
    private static MachineCapability Get(string id, params (string, Func<ComponentCondition, ComponentCondition>)[] changes) =>
        CapabilityEngine.Evaluate(Machine, TestData.Healthy(Machine, changes)).Machine.Single(c => c.Id == id);

    private static Func<ComponentCondition, ComponentCondition> With(string key, JsonValue value) =>
        c => c with { Configuration = new Dictionary<string, JsonValue> { [key] = value } };

    private static readonly Func<ComponentCondition, ComponentCondition> Offline = c => c with { Status = new DeviceStatus { Connectivity = Connectivity.Offline } };

    [Fact]
    public void Each_layer_takes_away_from_the_one_before()
    {
        var speed = Get("conveyor-speed");
        // Drive 3000 rpm, firmware 2.1.0 allows 2800, configured 1500; 0.012 m per revolution.
        Assert.Equal(36, speed.Hardware.Max!.Value, 6);
        Assert.Equal(33.6, speed.Firmware.Max!.Value, 6);
        Assert.Equal(18, speed.Configured.Max!.Value, 6);
        Assert.Equal(18, speed.Operational.Max!.Value, 6);
    }

    [Fact]
    public void The_slowest_station_is_the_bottleneck()
    {
        Assert.Equal("drive-filler", Get("throughput").Bottleneck!.ComponentId);
        var limited = Get("throughput", ("drive-conveyor", With("maxSpeedRpm", JsonValue.Create(1000))));
        Assert.Equal(("drive-conveyor", 150d), (limited.Bottleneck!.ComponentId, limited.Operational.Max!.Value));
    }

    [Fact]
    public void New_firmware_and_a_switch_unlock_a_function()
    {
        Assert.False(Get("energy-recovery").Firmware.Available);
        Func<ComponentCondition, ComponentCondition> updated = c => c with { FirmwareVersion = "2.2.0" };
        var off = Get("energy-recovery", ("drive-conveyor", updated), ("drive-filler", updated));
        Assert.True(off.Firmware.Available);
        Assert.False(off.Configured.Available);
        Func<ComponentCondition, ComponentCondition> on = c => With("energyRecovery", JsonValue.Create(true))(updated(c));
        Assert.True(Get("energy-recovery", ("drive-conveyor", on), ("drive-filler", on)).Operational.Available);
    }

    [Fact]
    public void A_lost_sensor_removes_what_depends_on_it_but_not_the_potential()
    {
        var filling = Get("closed-loop-filling", ("sensor-pressure", Offline));
        Assert.True(filling.Configured.Available);
        Assert.False(filling.Operational.Available);
        Assert.Contains("Manifold pressure sensor", filling.Operational.Reason);
    }

    [Fact]
    public void A_failure_reaches_dependent_components_through_the_chain()
    {
        var throughput = Get("throughput", ("fieldbus-01", Offline));
        Assert.False(throughput.Operational.Available);
    }

    [Fact]
    public void Old_state_is_not_presented_as_current_ability() =>
        Assert.False(Get("throughput", Machine.Components.Select(c => (c.Id, (Func<ComponentCondition, ComponentCondition>)(x => x with { IsCurrent = false }))).ToArray()).Operational.Available);

    [Fact]
    public void The_same_input_gives_the_same_report()
    {
        var conditions = TestData.Healthy(Machine);
        Assert.Equal(TestData.Json(CapabilityEngine.Evaluate(Machine, conditions)).ToJsonString(), TestData.Json(CapabilityEngine.Evaluate(Machine, conditions)).ToJsonString());
    }
}
