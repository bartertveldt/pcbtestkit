using System.Net;
using System.Net.Http.Json;
using System.Text.Json.Nodes;
using Microsoft.Extensions.DependencyInjection;
using Mip.Application.Twins;
using Mip.Domain;

namespace Mip.Tests;

/// <summary>Through HTTP against the whole application. Every test has its own application: they change state.</summary>
public sealed class ApiTests : IAsyncLifetime
{
    private const string M = "/api/v1/machines/" + ApiFixture.Machine;
    private readonly ApiFixture _app = new();
    private HttpClient _engineer = null!;

    public async ValueTask InitializeAsync()
    {
        _engineer = await _app.SignInAsync("engineer");
        await _app.BringOnlineAsync();
    }
    public ValueTask DisposeAsync() => _app.DisposeAsync();

    private static async Task<JsonNode> Read(HttpClient client, string url) => (await client.GetFromJsonAsync<JsonNode>(url))!;
    private Task<JsonNode> Component(string id) => Read(_engineer, $"{M}/components/{id}");
    private async Task<JsonNode> Operation(string id) => (await Read(_engineer, "/api/v1/operations")).AsArray().Single(o => (string)o!["id"]! == id)!;
    private Task OperationIs(string id, string status) => ApiFixture.Until(async () => (string)(await Operation(id))["status"]! == status);

    private async Task<string> Start(HttpResponseMessage response)
    {
        Assert.Equal(HttpStatusCode.Accepted, response.StatusCode);
        return (string)(await response.Content.ReadFromJsonAsync<JsonNode>())!["id"]!;
    }

    // ---- access

    [Fact]
    public async Task Nothing_is_readable_without_a_session()
    {
        var anonymous = _app.Anonymous();
        foreach (var url in new[] { "/api/v1/machines", M, $"{M}/definition", "/api/v1/audit", "/api/v1/users", "/api/v1/stream", "/api/v1/system" })
            Assert.Equal(HttpStatusCode.Unauthorized, (await anonymous.GetAsync(url)).StatusCode);
    }

    public static TheoryData<string, string, string, object?> Restricted => new()
    {
        { "viewer", "GET", $"{M}/definition", null },
        { "viewer", "POST", $"{M}/simulation", new { componentId = "drive-filler", scenario = "fault" } },
        { "viewer", "GET", "/api/v1/audit", null },
        { "operator", "PUT", $"{M}/components/drive-filler/configuration", new { values = new { setpointRpm = 1000 }, reason = "x" } },
        { "operator", "POST", $"{M}/components/drive-filler/firmware-updates", new { version = "2.2.0", reason = "x" } },
        { "operator", "POST", $"{M}/components/drive-filler/replacement", new { serialNumber = "x", reason = "x" } },
        { "engineer", "GET", "/api/v1/users", null },
        { "engineer", "POST", "/api/v1/users", new { name = "eve", role = "administrator", password = ApiFixture.Password } },
    };

    [Theory]
    [MemberData(nameof(Restricted))]
    public async Task Roles_are_enforced_by_the_server(string user, string method, string url, object? body)
    {
        var client = await _app.SignInAsync(user);
        using var request = new HttpRequestMessage(new HttpMethod(method), url) { Content = body is null ? null : JsonContent.Create(body) };
        Assert.Equal(HttpStatusCode.Forbidden, (await client.SendAsync(request)).StatusCode);
    }

    [Fact]
    public async Task A_change_without_the_request_header_is_refused() =>
        Assert.NotEqual(HttpStatusCode.OK, (await _app.Anonymous(withHeader: false).PostAsJsonAsync("/api/v1/auth/login", new { userName = "viewer", password = ApiFixture.Password })).StatusCode);

    [Fact]
    public async Task The_session_cookie_is_out_of_reach_for_scripts_and_other_sites()
    {
        var response = await _app.Anonymous().PostAsJsonAsync("/api/v1/auth/login", new { userName = "viewer", password = ApiFixture.Password });
        var cookie = Assert.Single(response.Headers.GetValues("Set-Cookie")).ToLowerInvariant();
        Assert.Contains("httponly", cookie);
        Assert.Contains("secure", cookie);
        Assert.Contains("samesite=strict", cookie);
        Assert.DoesNotContain("hash", await response.Content.ReadAsStringAsync());
    }

    [Fact]
    public async Task Five_wrong_passwords_lock_the_account()
    {
        var client = _app.Anonymous();
        for (var i = 0; i < 5; i++) Assert.Equal(HttpStatusCode.Unauthorized, (await client.PostAsJsonAsync("/api/v1/auth/login", new { userName = "viewer", password = "wrong" })).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, (await client.PostAsJsonAsync("/api/v1/auth/login", new { userName = "viewer", password = ApiFixture.Password })).StatusCode);
    }

    [Fact]
    public async Task Disabling_a_user_ends_the_running_session()
    {
        var admin = await _app.SignInAsync("admin");
        var viewer = await _app.SignInAsync("viewer");
        Assert.Equal(HttpStatusCode.OK, (await viewer.GetAsync("/api/v1/machines")).StatusCode);
        (await admin.PatchAsJsonAsync("/api/v1/users/viewer", new { disabled = true })).EnsureSuccessStatusCode();
        Assert.Equal(HttpStatusCode.Unauthorized, (await viewer.GetAsync("/api/v1/machines")).StatusCode);
        Assert.DoesNotContain("passwordHash", await admin.GetStringAsync("/api/v1/users"), StringComparison.OrdinalIgnoreCase);
    }

    // ---- requests to devices

    [Fact]
    public async Task A_stored_request_is_not_a_result_until_the_device_reports_it()
    {
        var id = await Start(await _engineer.PutAsJsonAsync($"{M}/components/drive-filler/configuration", new { values = new { setpointRpm = 1000 }, reason = "slower" }));
        await ApiFixture.Until(async () => (int?)(await Component("drive-filler"))["configuration"]!.AsArray().Single(c => (string)c!["definition"]!["key"]! == "setpointRpm")!["desired"] == 1000);

        // The twin holds the request. The device has said nothing, and that is what the API says too.
        Assert.Equal("accepted-by-twin", (string)(await Operation(id))["status"]!);
        var parameter = (await Component("drive-filler"))["configuration"]!.AsArray().Single(c => (string)c!["definition"]!["key"]! == "setpointRpm")!;
        Assert.Equal((1350, false), ((int)parameter["reported"]!, (bool)parameter["inSync"]!));

        _app.Execute("drive-filler", id, ExecutionPhase.Received);
        await OperationIs(id, "acknowledged");
        _app.Execute("drive-filler", id, ExecutionPhase.Applying, 50);
        await OperationIs(id, "executing");
        _app.Execute("drive-filler", id, ExecutionPhase.Succeeded, 100);
        await OperationIs(id, "succeeded");
        await ApiFixture.Until(async () => (await Read(_engineer, $"/api/v1/audit?machineId={ApiFixture.Machine}")).AsArray().Select(e => (string)e!["action"]!).ToList() is var actions
            && actions.Contains("configuration.change") && actions.Contains("configuration.result"));
    }

    [Fact]
    public async Task Another_component_cannot_confirm_a_request()
    {
        var id = await Start(await _engineer.PutAsJsonAsync($"{M}/components/drive-filler/configuration", new { values = new { setpointRpm = 1000 }, reason = "x" }));
        _app.Execute("drive-conveyor", id, ExecutionPhase.Succeeded, 100);
        await ApiFixture.Until(() => _app.Services.GetRequiredService<TwinStore>().Find("filling-line-01.drive-conveyor")?.Execution is not null);
        Assert.Equal("accepted-by-twin", (string)(await Operation(id))["status"]!);
    }

    [Fact]
    public async Task An_invalid_value_never_reaches_the_twin()
    {
        var response = await _engineer.PutAsJsonAsync($"{M}/components/drive-filler/configuration", new { values = new { setpointRpm = 99999 }, reason = "x" });
        Assert.Equal(HttpStatusCode.UnprocessableEntity, response.StatusCode);
        Assert.Equal("values.setpointRpm", (string)(await response.Content.ReadFromJsonAsync<JsonNode>())!["issues"]![0]!["path"]!);
        Assert.Null(_app.Twins.State("filling-line-01.drive-filler")!["features"]!["configuration"]!["desired"]);
    }

    [Fact]
    public async Task Two_requests_to_one_device_do_not_overlap()
    {
        await Start(await _engineer.PutAsJsonAsync($"{M}/components/drive-filler/configuration", new { values = new { setpointRpm = 1000 }, reason = "x" }));
        Assert.Equal(HttpStatusCode.Conflict, (await _engineer.PostAsJsonAsync($"{M}/components/drive-filler/firmware-updates", new { version = "2.2.0", reason = "x" })).StatusCode);
    }

    [Fact]
    public async Task A_request_is_completed_when_the_browser_goes_away()
    {
        var (reached, go) = (new TaskCompletionSource(), new TaskCompletionSource());
        _app.Twins.BeforeMerge = () => { reached.TrySetResult(); return go.Task; };
        using var browser = new CancellationTokenSource();
        var request = _engineer.PostAsJsonAsync($"{M}/components/drive-filler/firmware-updates", new { version = "2.2.0", reason = "x" }, browser.Token);
        await reached.Task.WaitAsync(TimeSpan.FromSeconds(10));
        await browser.CancelAsync();
        go.SetResult();
        await ((Task)request).ConfigureAwait(ConfigureAwaitOptions.SuppressThrowing | ConfigureAwaitOptions.ContinueOnCapturedContext);   // whether the client still sees an answer does not matter
        await ApiFixture.Until(async () => (string)(await Read(_engineer, "/api/v1/operations")).AsArray()[0]!["status"]! == "accepted-by-twin");
    }

    [Fact]
    public async Task A_lost_answer_from_the_twin_is_unknown_and_not_failed()
    {
        _app.Twins.AfterMerge = () => throw new TwinUnavailableException("No answer.");
        Assert.Equal(HttpStatusCode.ServiceUnavailable, (await _engineer.PostAsJsonAsync($"{M}/components/drive-filler/firmware-updates", new { version = "2.2.0", reason = "x" })).StatusCode);
        var operation = (await Read(_engineer, "/api/v1/operations")).AsArray()[0]!;
        Assert.Equal("timed-out", (string)operation["status"]!);
        _app.Execute("drive-filler", (string)operation["id"]!, ExecutionPhase.Succeeded, 100, ChecksumResult.Matched);
        await ApiFixture.Until(async () => (string)(await Read(_engineer, "/api/v1/operations")).AsArray()[0]!["status"]! == "succeeded");
    }

    [Fact]
    public async Task A_firmware_update_ends_with_the_version_and_checksum_the_device_reports()
    {
        var id = await Start(await _engineer.PostAsJsonAsync($"{M}/components/drive-filler/firmware-updates", new { version = "2.2.0", reason = "x" }));
        _app.Execute("drive-filler", id, ExecutionPhase.Failed, 100, ChecksumResult.Mismatched, "Checksum wrong.");
        await OperationIs(id, "failed");
        Assert.Equal("mismatched", (string)(await Operation(id))["checksum"]!);
        Assert.Equal("2.1.0", (string)(await Component("drive-filler"))["firmware"]!["reportedVersion"]!);
        Assert.Single((await Read(_engineer, "/api/v1/operations?kind=firmware-update")).AsArray());
        Assert.Empty((await Read(_engineer, "/api/v1/operations?kind=configuration-change")).AsArray());
    }

    [Fact]
    public async Task An_incompatible_release_is_refused_with_its_reasons()
    {
        var response = await _engineer.PostAsJsonAsync($"{M}/components/drive-filler/firmware-updates", new { version = "3.0.0", reason = "x" });
        Assert.False(response.IsSuccessStatusCode);
        Assert.Contains("hardware revision C", await response.Content.ReadAsStringAsync());
    }

    [Fact]
    public async Task A_replaced_component_is_noticed_and_registered_after_confirmation()
    {
        var sensor = TestData.FillingLine.FindComponent("sensor-pressure")!;
        _app.ReportComponent(ApiFixture.Machine, sensor with { SerialNumber = "NEW-1" });
        await ApiFixture.Until(async () => (bool)(await Component("sensor-pressure"))["identityMismatch"]!);
        Assert.False((await _engineer.PostAsJsonAsync($"{M}/components/sensor-pressure/replacement", new { serialNumber = "OTHER", reason = "x" })).IsSuccessStatusCode);
        (await _engineer.PostAsJsonAsync($"{M}/components/sensor-pressure/replacement", new { serialNumber = "NEW-1", reason = "worn" })).EnsureSuccessStatusCode();
        await ApiFixture.Until(async () => !(bool)(await Component("sensor-pressure"))["identityMismatch"]!);
        Assert.Equal(2, (int)(await Read(_engineer, $"{M}/definition"))["version"]!);
    }

    [Fact]
    public async Task A_scenario_goes_to_the_device_as_a_message()
    {
        (await (await _app.SignInAsync("operator")).PostAsJsonAsync($"{M}/simulation", new { componentId = "drive-filler", scenario = "fault" })).EnsureSuccessStatusCode();
        Assert.Equal("filling-line-01.drive-filler", Assert.Single(_app.Twins.Messages).DeviceId);
        Assert.Equal("running", (string)(await Component("drive-filler"))["status"]!["operational"]!);
    }

    // ---- definition

    [Fact]
    public async Task A_definition_is_validated_versioned_and_protected_against_lost_updates()
    {
        var current = await Read(_engineer, $"{M}/definition");
        var definition = current["definition"]!.DeepClone();
        definition["location"] = "Hall 3";
        var body = new JsonObject { ["definition"] = definition, ["basedOnVersion"] = 1, ["comment"] = "Moved" };
        (await _engineer.PutAsJsonAsync($"{M}/definition", body)).EnsureSuccessStatusCode();
        Assert.Equal("Hall 3", (string)(await Read(_engineer, M))["summary"]!["location"]!);
        Assert.Equal(HttpStatusCode.Conflict, (await _engineer.PutAsJsonAsync($"{M}/definition", body)).StatusCode);

        definition["components"]![1]!["parentId"] = "nowhere";
        body["basedOnVersion"] = 2;
        Assert.Equal(HttpStatusCode.UnprocessableEntity, (await _engineer.PutAsJsonAsync($"{M}/definition", body)).StatusCode);
        Assert.Equal(2, (await Read(_engineer, $"{M}/definition/versions")).AsArray().Count);
    }

    // ---- outage

    [Fact]
    public async Task Without_the_twin_backend_the_last_known_state_stays_and_says_so()
    {
        _app.Twins.Stop();
        await ApiFixture.Until(async () => (string)(await Read(_engineer, "/api/v1/system"))["twin"]!["state"]! == "disconnected");
        var drive = await Component("drive-filler");
        Assert.Equal((true, "twin-backend-unavailable"), ((bool)drive["freshness"]!["stale"]!, (string)drive["freshness"]!["reason"]!));
        Assert.Equal(1350, (int)drive["telemetry"]!["values"]!["rpm"]!);
        Assert.All((await Read(_engineer, $"{M}/capabilities"))["machine"]!.AsArray(), c => Assert.False((bool)c!["operational"]!["available"]!));

        Assert.Equal(HttpStatusCode.ServiceUnavailable, (await _engineer.PutAsJsonAsync($"{M}/components/drive-filler/configuration", new { values = new { setpointRpm = 1000 }, reason = "x" })).StatusCode);

        _app.Twins.Start();
        await ApiFixture.Until(async () => !(bool)(await Component("drive-filler"))["freshness"]!["stale"]!);
    }

    [Fact]
    public async Task Live_changes_arrive_on_the_event_stream()
    {
        using var response = await _engineer.GetAsync("/api/v1/stream", HttpCompletionOption.ResponseHeadersRead);
        Assert.Equal("text/event-stream", response.Content.Headers.ContentType!.MediaType);
        using var reader = new StreamReader(await response.Content.ReadAsStreamAsync());
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        _app.Twins.Report("filling-line-01.drive-filler", TwinFeatures.Status, new DeviceStatus { Connectivity = Connectivity.Offline });
        string line;
        do line = await reader.ReadLineAsync(timeout.Token) ?? throw new InvalidOperationException("The stream ended.");
        while (!(line.StartsWith("data:", StringComparison.Ordinal) && line.Contains("drive-filler") && line.Contains("offline")));
    }
}
