using System.Net;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json.Nodes;
using Mip.Application.Twins;
using Mip.Domain;

namespace Mip.Tests;

public sealed class WhatIfTests : IAsyncLifetime
{
    private const string M = "/api/v1/machines/" + ApiFixture.Machine;
    private readonly ApiFixture _app = new();
    private HttpClient _viewer = null!;

    public async ValueTask InitializeAsync()
    {
        _viewer = await _app.SignInAsync("viewer");   // a calculation changes nothing, so everyone may ask
        await _app.BringOnlineAsync();
    }
    public ValueTask DisposeAsync() => _app.DisposeAsync();

    private async Task<JsonNode> Read(string url) => (await _viewer.GetFromJsonAsync<JsonNode>($"{M}/{url}"))!;
    private async Task<JsonNode> WhatIf(object assumptions)
    {
        var response = await _viewer.PostAsJsonAsync($"{M}/what-if", assumptions);
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        return (await response.Content.ReadFromJsonAsync<JsonNode>())!;
    }
    private static JsonNode Capability(JsonNode result, string when, string id) =>
        result[when]!["capabilities"]!["machine"]!.AsArray().Single(c => (string)c!["id"]! == id)!["operational"]!;
    private static bool Possible(JsonNode result, string when, string id) => (bool)Capability(result, when, id)["available"]!;
    private static IEnumerable<string> Texts(JsonNode? list) => list!.AsArray().Select(x => (string)x!);
    private async Task LoseAsync(string id)
    {
        _app.Twins.Report(DeviceId.For(ApiFixture.Machine, id), TwinFeatures.Status, new DeviceStatus { Connectivity = Connectivity.Offline });
        await ApiFixture.Until(async () => (string)(await Read($"components/{id}"))["status"]!["connectivity"]! == "offline");
    }

    [Fact]
    public async Task A_thought_changes_the_answer_but_not_the_machine()
    {
        var result = await WhatIf(new { fails = new[] { "sensor-pressure" } });
        Assert.True(Possible(result, "now", "throughput"));
        Assert.False(Possible(result, "then", "throughput"));   // the filling valve needs the pressure
        Assert.Contains("Manifold pressure sensor", (string)Capability(result, "then", "throughput")["reason"]!);
        Assert.Equal(["sensor-pressure", "valve-filling"], result["then"]!["stopped"]!.AsArray().Select(s => (string)s!["componentId"]!).Order());
        Assert.Empty(result["now"]!["stopped"]!.AsArray());
        Assert.Equal("running", (string)(await Read("components/sensor-pressure"))["status"]!["operational"]!);
    }

    [Fact]
    public async Task Firmware_and_settings_can_be_tried_together()
    {
        string[] drives = ["drive-conveyor", "drive-filler"];
        var result = await WhatIf(new { firmware = drives.ToDictionary(d => d, _ => "2.2.0"), configuration = drives.ToDictionary(d => d, _ => new { energyRecovery = true, maxSpeedRpm = 3000 }) });
        Assert.Equal((false, true), (Possible(result, "now", "energy-recovery"), Possible(result, "then", "energy-recovery")));
        Assert.Empty(result["obstacles"]!.AsArray());
    }

    [Fact]
    public async Task An_update_that_would_be_refused_says_why()
    {
        var result = await WhatIf(new { firmware = new Dictionary<string, string> { ["drive-filler"] = "3.0.0" } });
        Assert.Contains(result["obstacles"]!.AsArray(), o => ((string)o!["reason"]!).Contains("hardware revision"));
        Assert.Contains(result["obstacles"]!.AsArray(), o => ((string)o!["reason"]!).Contains(">=3.5.0"));
        // Updating the PLC in the same thought takes that obstacle away.
        result = await WhatIf(new { firmware = new Dictionary<string, string> { ["drive-filler"] = "3.0.0", ["plc-01"] = "3.5.0" } });
        Assert.DoesNotContain(result["obstacles"]!.AsArray(), o => ((string)o!["reason"]!).Contains(">=3.5.0"));
    }

    [Fact]
    public async Task The_repair_that_brings_the_line_back_can_be_found()
    {
        await LoseAsync("sensor-temperature");
        await LoseAsync("sensor-pressure");
        Assert.False(Possible(await WhatIf(new { works = new[] { "sensor-temperature" } }), "then", "throughput"));
        var repaired = await WhatIf(new { works = new[] { "sensor-pressure" } });
        Assert.Equal((true, false), (Possible(repaired, "then", "throughput"), Possible(repaired, "then", "closed-loop-filling")));
    }

    [Theory]
    [InlineData("""{"fails":["nowhere"]}""")]
    [InlineData("""{"fails":["plc-01"],"works":["plc-01"]}""")]
    [InlineData("""{"firmware":{"plc-01":"99.0.0"}}""")]
    [InlineData("""{"configuration":{"drive-filler":{"maxSpeedRpm":99999}}}""")]
    [InlineData("""{"configuration":{"drive-filler":{"maxSpeedRpm":null}}}""")]
    public async Task Assumptions_that_make_no_sense_are_refused(string body) =>
        Assert.Equal(HttpStatusCode.UnprocessableEntity, (await _viewer.PostAsync($"{M}/what-if", new StringContent(body, Encoding.UTF8, "application/json"))).StatusCode);

    [Fact]
    public async Task Critical_parts_are_ranked_for_a_healthy_machine_whatever_is_broken_now()
    {
        var before = await Read("criticality");
        var ranks = before.AsArray().ToDictionary(c => (string)c!["componentId"]!, c => c!);
        Assert.Contains("throughput", Texts(ranks["plc-01"]["lost"]));
        Assert.Equal(["closed-loop-filling"], Texts(ranks["sensor-temperature"]["lost"]));
        Assert.Contains("sensor-encoder", Texts(ranks["drive-filler"]["stopped"]));

        await LoseAsync("plc-01");
        Assert.Equal(before.ToJsonString(), (await Read("criticality")).ToJsonString());
    }
}
