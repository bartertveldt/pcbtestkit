using System.Net;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json.Nodes;

namespace Mip.Tests;

public sealed class TestRecordTests : IAsyncLifetime
{
    private const string Machine = $"/api/v1/machines/{ApiFixture.Machine}", Sensor = $"{Machine}/components/sensor-pressure";
    private const string Kit = """
        {"board":"demo","nets":[{"name":"+5V","min":4.75,"max":5.25,"voltageCheck":"V_+5V"},{"name":"/SDA","min":null,"max":null,"voltageCheck":null}]}
        """;
    private readonly ApiFixture _app = new();
    private HttpClient _engineer = null!;

    public async ValueTask InitializeAsync()
    {
        _app.Kicad.Answer = _ => new Dictionary<string, byte[]> { ["result.json"] = "{}"u8.ToArray(), ["test-kit.json"] = Encoding.UTF8.GetBytes(Kit) };
        _engineer = await _app.SignInAsync("engineer");
        await _app.BringOnlineAsync();
    }
    public ValueTask DisposeAsync() => _app.DisposeAsync();

    private static JsonObject Result(string serial, string verdict = "PASS") => new()
    {
        ["board"] = new JsonObject { ["name"] = "demo", ["revision"] = "" }, ["serial"] = serial, ["site"] = 1, ["time"] = "20260301-120000", ["verdict"] = verdict, ["simulated"] = false,
        ["results"] = new JsonArray(new JsonObject { ["step"] = "S4", ["check"] = "V_+5V", ["status"] = "pass", ["value"] = 5.01, ["limits"] = new JsonArray(4.75, null), ["unit"] = "V" },
            new JsonObject { ["step"] = "S1", ["check"] = "VIS", ["status"] = "skip" }),
    };
    private async Task<JsonArray> Records(string component = Sensor) => (await _engineer.GetFromJsonAsync<JsonNode>($"{component}/test-records"))!["records"]!.AsArray();
    private async Task<JsonNode> ProductionCheck() => (await _engineer.GetFromJsonAsync<JsonNode>($"{Sensor}/diagnostics"))!["checks"]!.AsArray().Single(c => (string)c!["id"]! == "production-test")!;

    [Fact]
    public async Task The_example_record_written_by_the_real_runner_belongs_to_the_installed_sensor()
    {
        var record = Assert.Single(await Records())!;
        Assert.True((bool)record["simulated"]!);
        Assert.Contains(record["checks"]!.AsArray(), c => (string)c!["id"]! == "V_+5V" && (string)c["status"]! == "pass");
        Assert.Equal("passed", (string)(await ProductionCheck())["result"]!);
    }

    [Fact]
    public async Task A_result_is_taken_once_and_its_local_time_becomes_utc()
    {
        for (var i = 0; i < 2; i++) (await _engineer.PostAsJsonAsync("/api/v1/test-records?utcOffsetMinutes=120", Result("PS40-31199", "FAIL"))).EnsureSuccessStatusCode();
        var records = await Records();
        Assert.Equal(2, records.Count);
        var added = records.Single(r => (string)r!["board"]! == "demo")!;
        Assert.StartsWith("2026-03-01T10:00:00", (string)added["at"]!);
        Assert.False((bool)added["passed"]!);
        Assert.Null(added["checks"]![0]!["max"]);
    }

    [Theory]
    [InlineData("{}")]
    [InlineData("""{"board":{"name":"a"},"serial":5,"time":"20260301-120000","verdict":"PASS","results":[]}""")]
    [InlineData("""{"board":{"name":"a"},"serial":"x","time":"yesterday","verdict":"PASS","results":[]}""")]
    [InlineData("""{"board":[],"serial":"x","time":"20260301-120000","verdict":"PASS","results":[]}""")]
    [InlineData("""{"board":{"name":"a"},"serial":"x","time":"20260301-120000","verdict":"PASS","results":[7]}""")]
    [InlineData("""{"board":{"name":"a"},"serial":"x","time":"20260301-120000","verdict":"PASS","results":[{"check":"V","limits":[]}]}""")]
    public async Task Anything_else_is_refused(string body) =>
        Assert.Equal(HttpStatusCode.UnprocessableEntity, (await _engineer.PostAsync("/api/v1/test-records", new StringContent(body, Encoding.UTF8, "application/json"))).StatusCode);

    [Fact]
    public async Task An_operator_measures_a_board_and_the_server_judges_it()
    {
        var file = await BoardReady();
        var op = await _app.SignInAsync("operator");
        var url = $"{Machine}/files/{file}/versions/1/measurements";
        var record = (await (await op.PostAsJsonAsync(url, new { voltages = new Dictionary<string, double> { ["+5V"] = 0.2, ["/SDA"] = 3 }, note = "no power" })).Content.ReadFromJsonAsync<JsonNode>())!;
        Assert.Equal(("PS40-31199", false, true), ((string)record["serialNumber"]!, (bool)record["passed"]!, (bool)record["simulated"]!));
        Assert.Equal(["fail", "not-judged"], record["checks"]!.AsArray().Select(c => (string)c!["status"]!));
        Assert.Equal("field", (string)(await Records())[0]!["source"]!);
        Assert.Equal(HttpStatusCode.UnprocessableEntity, (await op.PostAsJsonAsync(url, new { voltages = new Dictionary<string, double> { ["nowhere"] = 1 } })).StatusCode);
        Assert.Equal(HttpStatusCode.Forbidden, (await op.PostAsJsonAsync("/api/v1/test-records", Result("x"))).StatusCode);
        Assert.Equal(HttpStatusCode.Forbidden, (await (await _app.SignInAsync("viewer")).PostAsJsonAsync(url, new { voltages = new Dictionary<string, double>() })).StatusCode);
        Assert.Single((await _engineer.GetFromJsonAsync<JsonArray>("/api/v1/audit"))!, a => (string)a!["action"]! == "test.measure" && (string)a["actor"]! == "operator");
    }

    [Fact]
    public async Task Records_survive_a_restart_and_a_line_cut_off_by_a_crash()
    {
        var path = Path.Combine(_app.FilesPath, "copy.jsonl");
        await File.WriteAllTextAsync(path, await File.ReadAllTextAsync(Path.Combine(_app.FilesPath, "test-records.jsonl")) + "{\"id\":\"half");
        var store = new Infrastructure.Files.TestRecordFile(path);
        var record = Assert.Single(await store.LoadAsync(default));
        await store.AppendAsync(record with { Id = "second" }, default);
        Assert.Equal(["second"], (await store.LoadAsync(default)).Skip(1).Select(r => r.Id));
    }

    private async Task<string> BoardReady()
    {
        for (var i = 0; ; i++)
        {
            var file = (await _engineer.GetFromJsonAsync<JsonArray>($"{Machine}/files"))!.Single(f => (string)f!["title"]! == "Sensor electronics")!;
            if ((string)file["versions"]![0]!["preview"]! == "ready") return (string)file["id"]!;
            Assert.True(i < 100, "The preview was not prepared.");
            await Task.Delay(50);
        }
    }
}
