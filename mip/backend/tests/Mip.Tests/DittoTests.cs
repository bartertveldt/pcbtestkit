using System.Net;
using System.Text;
using System.Text.Json.Nodes;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using Mip.Application.Twins;
using Mip.Infrastructure.Ditto;

namespace Mip.Tests;

public class DittoMappingTests
{
    private static JsonObject Event(string action, string path, string value) => JsonNode.Parse($$$"""
        {"thingId":"mip.assets:m.c","_revision":7,"_context":{"topic":"mip.assets/m.c/things/twin/events/{{{action}}}","path":"{{{path}}}","value":{{{value}}}}}
        """)!.AsObject();

    [Theory]
    [InlineData("/features/status/properties", "features/status/reported")]
    [InlineData("/features/firmware/desiredProperties/version", "features/firmware/desired/version")]
    [InlineData("/attributes/name", "registry/name")]
    [InlineData("/", "")]
    public void Paths_lose_dittos_vocabulary(string path, string neutral)
    {
        var e = DittoMapping.ToEvent(Event("modified", path, "{}"))!;
        Assert.Equal(("m.c", 7L, TwinAction.Modified, neutral), (e.DeviceId, e.Revision, e.Action, string.Join('/', e.Path)));
    }

    [Fact]
    public void Values_are_translated_at_every_level()
    {
        const string status = """{"properties":{"a":1},"desiredProperties":{"b":2}}""", neutral = """{"reported":{"a":1},"desired":{"b":2}}""";
        Assert.Equal(neutral, DittoMapping.ToEvent(Event("merged", "/features/status", status))!.Value!.ToJsonString());
        Assert.Equal($$$"""{"status":{{{neutral}}}}""", DittoMapping.ToEvent(Event("merged", "/features", $$$"""{"status":{{{status}}}}"""))!.Value!.ToJsonString());
        Assert.Equal($$$"""{"registry":{"n":1},"features":{"status":{{{neutral}}}}}""",
            DittoMapping.ToEvent(Event("created", "/", $$$"""{"attributes":{"n":1},"features":{"status":{{{status}}}}}"""))!.Value!.ToJsonString());
    }

    [Fact]
    public void Other_messages_are_not_events() => Assert.Null(DittoMapping.ToEvent(JsonNode.Parse("""{"_context":{"topic":"a/b/things/live/messages/x"}}""")!.AsObject()));

    [Fact]
    public void Application_and_devices_cannot_write_each_others_part()
    {
        var entries = DittoMapping.Policy(new DittoOptions())["entries"]!.AsObject();
        IEnumerable<string> Writable(string entry) => entries[entry]!["resources"]!.AsObject().Where(r => r.Value!["grant"]!.AsArray().Any(g => g!.GetValue<string>() == "WRITE")).Select(r => r.Key);
        Assert.All(Writable("service"), r => Assert.True(r.EndsWith("/desiredProperties", StringComparison.Ordinal) || r == "message:/", r));
        Assert.All(Writable("devices"), r => Assert.EndsWith("/properties", r));
        Assert.Empty(Writable("reader"));
    }
}

public class DittoServiceTests
{
    private sealed class Server : HttpMessageHandler, IHttpClientFactory
    {
        public readonly List<(string Client, HttpMethod Method, string Url, string? Body, string? ContentType)> Requests = [];
        public Func<int, HttpResponseMessage> Answer = _ => Json("{}");
        private string _client = "";
        public HttpClient CreateClient(string name) { _client = name; return new HttpClient(this, false) { BaseAddress = new Uri("https://ditto/") }; }
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage r, CancellationToken ct)
        {
            Requests.Add((_client, r.Method, r.RequestUri!.PathAndQuery, r.Content is null ? null : await r.Content.ReadAsStringAsync(ct), r.Content?.Headers.ContentType?.MediaType));
            return Answer(Requests.Count);
        }
        public static HttpResponseMessage Json(string body, HttpStatusCode status = HttpStatusCode.OK) => new(status) { Content = new StringContent(body, Encoding.UTF8, "application/json") };
    }

    private readonly Server _server = new();
    private readonly DittoService _ditto;
    public DittoServiceTests() => _ditto = new DittoService(_server, Options.Create(new DittoOptions()), NullLogger<DittoService>.Instance);

    [Fact]
    public async Task A_desired_value_is_merged_with_the_limited_service_identity()
    {
        await _ditto.MergeDesiredAsync("m.c", "firmware", new JsonObject { ["version"] = "2.0.0" }, default);
        Assert.Equal((DittoService.Service, HttpMethod.Patch, "/api/2/things/mip.assets%3Am.c/features/firmware/desiredProperties", """{"version":"2.0.0"}""", "application/merge-patch+json"), Assert.Single(_server.Requests));
    }

    [Fact]
    public async Task An_outage_is_retried_and_a_refusal_is_not()
    {
        _server.Answer = n => n < 3 ? Server.Json("{}", HttpStatusCode.ServiceUnavailable) : Server.Json("{}");
        await _ditto.MergeDesiredAsync("m.c", "firmware", [], default);
        Assert.Equal(3, _server.Requests.Count);

        _server.Requests.Clear();
        _server.Answer = _ => Server.Json("""{"message":"no"}""", HttpStatusCode.Forbidden);
        Assert.Equal(403, (await Assert.ThrowsAsync<TwinRejectedException>(() => _ditto.MergeDesiredAsync("m.c", "firmware", [], default))).Status);
        Assert.Single(_server.Requests);
    }

    [Fact]
    public async Task A_message_is_never_sent_twice()
    {
        _server.Answer = _ => Server.Json("{}", HttpStatusCode.ServiceUnavailable);
        await Assert.ThrowsAsync<TwinUnavailableException>(() => _ditto.SendMessageAsync("m.c", "simulation", new JsonObject(), default));
        Assert.Single(_server.Requests);
    }

    [Fact]
    public async Task Search_text_cannot_leave_its_string_and_pages_are_followed()
    {
        _server.Answer = n => Server.Json(n == 1 ? """{"items":[{"thingId":"mip.assets:a"}],"cursor":"next"}""" : """{"items":[{"thingId":"mip.assets:b"}]}""");
        Assert.Equal(["a", "b"], await _ditto.SearchMachinesAsync("x\"),exists(policyId", default));
        var body = WebUtility.UrlDecode(_server.Requests[0].Body!);
        Assert.Contains("*x???exists?policyId*", body);
        Assert.Contains("cursor(next)", WebUtility.UrlDecode(_server.Requests[1].Body!));
    }

    [Fact]
    public async Task The_stream_opens_then_yields_events_and_skips_keepalives()
    {
        _server.Answer = _ => new HttpResponseMessage { Content = new StringContent(
            "data:\n\n" + "data:{\"thingId\":\"mip.assets:m\",\"_revision\":2,\"_context\":{\"topic\":\"mip.assets/m/things/twin/events/modified\",\"path\":\"/attributes/name\",\"value\":\"x\"}}\n\n" + "data:garbage\n\n", Encoding.UTF8, "text/event-stream") };
        var items = await _ditto.ReadAsync(default).ToListAsync();
        Assert.IsType<TwinStreamOpened>(items[0]);
        Assert.Equal("m", Assert.IsType<TwinEvent>(items[1]).DeviceId);
        Assert.Equal(2, items.Count);
    }
}
