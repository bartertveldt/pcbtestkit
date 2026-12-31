using System.Net;
using System.Net.Http.Json;
using System.Text.Json.Nodes;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Time.Testing;
using Mip.Application.Maintenance;
using Mip.Application.Twins;
using Mip.Domain;
using Mip.Infrastructure.Files;

namespace Mip.Tests;

public sealed class ConditionHistoryTests : IDisposable
{
    private readonly string _folder = Directory.CreateTempSubdirectory("mip-condition").FullName;
    private readonly FakeTimeProvider _time = new(DateTimeOffset.Parse("2026-01-01T00:00:00Z"));
    private readonly DiskConditionStore _store;
    private readonly ConditionHistory _history;
    private readonly ComponentDefinition _drive = TestData.FillingLine.FindComponent("drive-filler")!;
    private const string Id = "filling-line-01.drive-filler";

    public ConditionHistoryTests() { _store = new DiskConditionStore(_folder); _history = new ConditionHistory(_store, _time); }
    public void Dispose() => Directory.Delete(_folder, true);

    private async Task Run(TimeSpan duration, double temperature, OperationalState state = OperationalState.Running, string? serial = null, string? firmware = null)
    {
        for (var end = _time.GetUtcNow() + duration; _time.GetUtcNow() < end;)
        {
            _time.Advance(TimeSpan.FromSeconds(10));
            var complete = _history.Observe(new DeviceTwin
            {
                DeviceId = Id, Revision = 1, FirmwareVersion = firmware ?? _drive.FirmwareVersion,
                Identity = new DeviceIdentity { Manufacturer = "x", Model = "x", SerialNumber = serial ?? _drive.SerialNumber, HardwareRevision = "B", Simulated = true },
                Status = new DeviceStatus { Connectivity = Connectivity.Online, Operational = state },
                Telemetry = new DeviceTelemetry { Values = new Dictionary<string, double> { ["temperature"] = temperature } },
            }, _drive);
            if (complete.Count > 0) await _store.AppendAsync(Id, complete, default);
        }
    }

    [Fact]
    public async Task Only_running_time_counts()
    {
        await Run(TimeSpan.FromHours(3), 50);
        await Run(TimeSpan.FromHours(5), 25, OperationalState.Stopped);
        await Run(TimeSpan.FromHours(3), 50);
        var samples = _history.Samples(Id);
        Assert.InRange(samples.Sum(s => s.Hours), 5.9, 6);
        Assert.All(samples, s => Assert.Equal(50, s.Values["temperature"]));
    }

    [Fact]
    public async Task The_history_survives_a_restart_and_a_line_that_was_cut_off()
    {
        await Run(TimeSpan.FromHours(4), 50);
        foreach (var (id, entries) in _history.CloseAll()) await _store.AppendAsync(id, entries, default);
        await _history.RecordAsync("filling-line-01", "drive-filler", new MaintenanceRecord { Id = "1", At = _time.GetUtcNow(), By = "me", Work = "Cleaned", Signals = ["temperature"] }, default);
        await File.AppendAllTextAsync(Path.Combine(_folder, "filling-line-01", "drive-filler.jsonl"), "\n{\"sample\":{\"from\":\"2026-");

        var again = new ConditionHistory(_store, _time);
        await again.LoadAsync(default);
        Assert.Equal(_history.Samples(Id).Sum(s => s.Hours), again.Samples(Id).Sum(s => s.Hours), 6);
        Assert.Equal("Cleaned", Assert.Single(again.Records(Id)).Work);
    }

    [Fact]
    public async Task Another_unit_and_other_firmware_start_a_new_part_of_the_history()
    {
        await Run(TimeSpan.FromHours(2), 70);
        await Run(TimeSpan.FromHours(2), 70, firmware: "9.9.9");
        Assert.Equal(2, _history.Samples(Id).Select(s => s.Setup).Distinct().Count());
        Assert.Empty(_history.Records(Id));
        await Run(TimeSpan.FromHours(1), 48, serial: "NEW-1", firmware: "9.9.9");
        Assert.Equal("NEW-1", Assert.Single(_history.Records(Id)).SerialNumber);
        Assert.Equal(48, _history.Forecast(Id, _drive.Telemetry[0]).Level);   // nothing of the old unit in it
    }

    [Theory]
    [InlineData("filling-line-01"), InlineData("../x.y"), InlineData("a.b/c")]
    public async Task Nothing_but_component_ids_becomes_a_file(string id) =>
        await Assert.ThrowsAsync<ArgumentException>(() => _store.AppendAsync(id, [], default));
}

public sealed class MaintenanceTests : IAsyncLifetime
{
    private const string M = "/api/v1/machines/" + ApiFixture.Machine;
    private readonly ApiFixture _app = new();
    private HttpClient _operator = null!, _viewer = null!;

    public async ValueTask InitializeAsync()
    {
        (_operator, _viewer) = (await _app.SignInAsync("operator"), await _app.SignInAsync("viewer"));
        await _app.BringOnlineAsync();
    }
    public ValueTask DisposeAsync() => _app.DisposeAsync();

    private async Task<JsonNode> Read(string url) => (await _viewer.GetFromJsonAsync<JsonNode>($"{M}/{url}"))!;
    private static double DaysTo(JsonNode? date) => ((DateTimeOffset)date! - DateTimeOffset.UtcNow).TotalDays;

    [Fact]
    public async Task The_plan_says_what_to_do_by_when_and_what_happens_otherwise()
    {
        var plan = await Read("maintenance");
        Assert.True((bool)plan["simulatedHistory"]!);
        var jobs = plan["jobs"]!.AsArray();
        Assert.Equal(["actuator-capper.hours-grease-head", "drive-filler.temperature", "valve-filling.pressure"], jobs.Select(j => (string)j!["id"]!).Order(StringComparer.Ordinal));
        var drive = jobs[0]!;
        Assert.Equal(("clean-cooling", "soon"), ((string)drive["taskId"]!, (string)drive["urgency"]!));
        Assert.InRange(DaysTo(drive["sign"]!["warning"]!["expected"]), 4, 10);
        Assert.InRange(DaysTo(drive["sign"]!["error"]!["expected"]), 15, 30);
        // Too hot, the drive is derated: the line gets slower. When it trips, the line stands still.
        Assert.Equal("throughput", (string)drive["atWarning"]!["reduced"]![0]!["id"]!);
        Assert.Contains("throughput", drive["atFailure"]!["lost"]!.AsArray().Select(x => (string)x!));
        // One stop instead of three.
        var stop = Assert.Single(plan["stops"]!.AsArray())!;
        Assert.Equal((3, 85), (stop["jobs"]!.AsArray().Count, (int)stop["minutes"]!));

        var fleet = (await _viewer.GetFromJsonAsync<JsonNode>("/api/v1/maintenance"))!.AsArray();
        Assert.Contains(fleet, j => (string)j!["componentId"]! == "pump-drive-02");
        Assert.Contains(fleet, j => (string)j!["machineName"]! == "Filling Line 1");
    }

    [Fact]
    public async Task A_healthy_looking_component_shows_its_trend_in_the_diagnosis()
    {
        var checks = (await Read("components/drive-filler/diagnostics"))["checks"]!.AsArray();
        Assert.Equal("attention", (string)checks.Single(c => (string)c!["id"]! == "trend-temperature")!["result"]!);
        Assert.Equal("passed", (string)checks.Single(c => (string)c!["id"]! == "trend-current")!["result"]!);
    }

    [Fact]
    public async Task Recorded_work_starts_the_trend_again_and_is_audited()
    {
        var response = await _operator.PostAsJsonAsync($"{M}/components/drive-filler/maintenance", new { taskId = "clean-cooling", note = "Fan was stuck" });
        Assert.Equal(HttpStatusCode.Created, response.StatusCode);
        var plan = await Read("maintenance");
        Assert.DoesNotContain(plan["jobs"]!.AsArray(), j => (string)j!["componentId"]! == "drive-filler");
        var done = Assert.Single(plan["done"]!.AsArray())!;
        Assert.Equal(("operator", "Fan was stuck"), ((string)done["record"]!["by"]!, (string)done["record"]!["note"]!));
        Assert.InRange((double)done["effects"]![0]!["before"]!, 64, 74);
        Assert.Null(done["effects"]![0]!["after"]);   // not measured yet, so nothing is claimed
        Assert.Equal("not-measured", (string)done["effects"]![0]!["verdict"]!);

        var condition = await Read("components/drive-filler/condition");
        var signal = condition["signals"]!.AsArray().Single(s => (string)s!["signal"]!["key"]! == "temperature")!;
        Assert.Equal("not-enough-data", (string)signal["forecast"]!["trend"]!);
        Assert.InRange(signal["points"]!.AsArray().Count, 80, 125);   // the past stays visible
        Assert.Contains(await _app.Stores.QueryAsync(new Mip.Application.Audit.AuditQuery(Action: "maintenance.record"), default), a => a.Actor == "operator" && a.ComponentId == "drive-filler");
        // It outlives a restart.
        var stored = await _app.Services.GetRequiredService<IConditionStore>().LoadAsync(default);
        Assert.Contains(stored["filling-line-01.drive-filler"], e => e.Record?.TaskId == "clean-cooling");
    }

    [Fact]
    public async Task Work_is_checked_and_needs_the_permission()
    {
        const string url = $"{M}/components/drive-filler/maintenance";
        Assert.Equal(HttpStatusCode.Forbidden, (await _viewer.PostAsJsonAsync(url, new { taskId = "clean-cooling" })).StatusCode);
        foreach (var bad in new object[] { new { taskId = "unknown" }, new { }, new { work = " " }, new { work = "x", signals = new[] { "nope" } }, new { work = "x", note = new string('x', 501) } })
            Assert.Equal(HttpStatusCode.UnprocessableEntity, (await _operator.PostAsJsonAsync(url, bad)).StatusCode);
        Assert.Equal(HttpStatusCode.NotFound, (await _operator.PostAsJsonAsync($"{M}/components/nope/maintenance", new { work = "x" })).StatusCode);
        // Other work that improves nothing measurable leaves the forecast alone.
        Assert.Equal(HttpStatusCode.Created, (await _operator.PostAsJsonAsync(url, new { work = "Painted the cabinet" })).StatusCode);
        Assert.Contains((await Read("maintenance"))["jobs"]!.AsArray(), j => (string)j!["componentId"]! == "drive-filler");
    }

    [Fact]
    public async Task The_wear_scenario_gives_a_component_a_past()
    {
        Assert.Equal(HttpStatusCode.Accepted, (await _operator.PostAsJsonAsync($"{M}/simulation", new { componentId = "drive-conveyor", scenario = "wear" })).StatusCode);
        Assert.Contains((await Read("maintenance"))["jobs"]!.AsArray(), j => (string)j!["id"]! == "drive-conveyor.temperature");
        Assert.Equal(HttpStatusCode.Conflict, (await _operator.PostAsJsonAsync($"{M}/simulation", new { componentId = "sensor-encoder", scenario = "wear" })).StatusCode);
    }

    [Fact]
    public async Task A_warning_can_be_tried_like_a_failure()
    {
        var result = (await (await _viewer.PostAsJsonAsync($"{M}/what-if", new { warns = new[] { "drive-filler" } })).Content.ReadFromJsonAsync<JsonNode>())!;
        double Throughput(string when) => (double)result[when]!["capabilities"]!["machine"]!.AsArray().Single(c => (string)c!["id"]! == "throughput")!["operational"]!["max"]!;
        Assert.True(Throughput("then") < Throughput("now"));
        Assert.Equal(HttpStatusCode.UnprocessableEntity, (await _viewer.PostAsJsonAsync($"{M}/what-if", new { warns = new[] { "drive-filler" }, fails = new[] { "drive-filler" } })).StatusCode);
    }

    [Theory]
    [InlineData(47.0, EffectVerdict.Helped)]
    [InlineData(66.0, EffectVerdict.NotEnough)]   // a cooler day is no repair
    [InlineData(69.5, EffectVerdict.NotEnough)]
    [InlineData(null, EffectVerdict.NotMeasured)]
    public void Work_helped_when_it_undid_the_climb(double? after, EffectVerdict expected)
    {
        var now = DateTimeOffset.UnixEpoch.AddDays(20000);
        List<ConditionPoint> Days(Func<double, double> value) => [.. Enumerable.Range(1, 45).Select(d => new ConditionPoint(now.AddDays(d - 45.5), value(d - 45.5), 24, ""))];
        Assert.Equal(expected, MaintenanceService.Judge(Prognosis.Of(Days(d => 48 + Math.Max(0, d + 20)), now, null, null), after, 75));
        Assert.Equal(after is null ? EffectVerdict.NotMeasured : EffectVerdict.NotNeeded, MaintenanceService.Judge(Prognosis.Of(Days(_ => 48), now, null, null), after, 75));
    }
}
