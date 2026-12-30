using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Net.ServerSentEvents;
using System.Net.Sockets;
using System.Runtime.CompilerServices;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;
using Mip.Application.Twins;

namespace Mip.Infrastructure.Ditto;

/// <summary>
/// Eclipse Ditto behind the application's twin interfaces, through its HTTP API 2: things, policies, search, messages and
/// the SSE stream of change notifications. Verified against Ditto 3.9.12.
/// </summary>
public sealed partial class DittoService(IHttpClientFactory clients, IOptions<DittoOptions> options, ILogger<DittoService> logger) : ITwinRepository, ITwinEventSource
{
    public const string Reader = "ditto-reader", Service = "ditto-service", Provisioner = "ditto-provisioner";
    private const int PageSize = 100;   // Ditto allows 200 per search page; IDs in a URL need to stay short enough for the proxy
    private static readonly TimeSpan[] Retries = [TimeSpan.FromMilliseconds(250), TimeSpan.FromSeconds(1)];
    private static readonly MediaTypeHeaderValue MergePatch = new("application/merge-patch+json");

    private readonly DittoOptions _options = options.Value;

    private string Thing(string deviceId) => Uri.EscapeDataString(DittoMapping.ThingId(_options.Namespace, deviceId));

    public async Task<IReadOnlyList<TwinEntity>> GetAsync(IReadOnlyCollection<string> deviceIds, CancellationToken ct)
    {
        var result = new List<TwinEntity>();
        foreach (var chunk in deviceIds.Chunk(PageSize))
        {
            var ids = string.Join(",", chunk.Select(Thing));
            // Things that do not exist (or may not be read) are left out of the answer.
            using var response = await SendAsync(Reader, () => new HttpRequestMessage(HttpMethod.Get, $"api/2/things?ids={ids}&fields=thingId,attributes,features,_revision"), ct);
            result.AddRange((await ReadAsync<JsonArray>(response, ct)).Select(t => DittoMapping.ToEntity(t!.AsObject())));
        }
        return result;
    }

    public async Task<IReadOnlyList<string>> ListDeviceIdsAsync(CancellationToken ct) =>
        await SearchAsync(null, ct);

    public async Task<IReadOnlyList<string>> SearchMachinesAsync(string text, CancellationToken ct)
    {
        // Everything but letters, digits and a few harmless signs becomes the wildcard "?", so text cannot leave the RQL string.
        var pattern = "*" + string.Concat(text.Take(100).Select(c => char.IsAsciiLetterOrDigit(c) || c is ' ' or '-' or '.' or '_' ? c : '?')) + "*";
        var fields = new[] { "machineId", "name", "model", "serialNumber", "location" }.Select(f => $"ilike(attributes/{f},\"{pattern}\")");
        return await SearchAsync($"and(eq(attributes/kind,\"machine\"),or({string.Join(",", fields)}))", ct);
    }

    private async Task<List<string>> SearchAsync(string? filter, CancellationToken ct)
    {
        var ids = new List<string>();
        string? cursor = null;
        do
        {
            var form = new Dictionary<string, string>
            {
                ["namespaces"] = _options.Namespace, ["fields"] = "thingId", ["option"] = $"size({PageSize})" + (cursor is null ? "" : $",cursor({cursor})"),
            };
            if (filter is not null) form["filter"] = filter;
            using var response = await SendAsync(Reader, () => new HttpRequestMessage(HttpMethod.Post, "api/2/search/things") { Content = new FormUrlEncodedContent(form) }, ct);
            var page = await ReadAsync<JsonObject>(response, ct);
            ids.AddRange(page["items"]!.AsArray().Select(i => DittoMapping.DeviceIdOf(i!["thingId"]!.GetValue<string>())));
            cursor = page["cursor"]?.GetValue<string>();
        } while (cursor is not null);
        return ids;
    }

    public async Task ProvisionAsync(string machineId, IReadOnlyList<RegistryEntry> entries, CancellationToken ct)
    {
        var policyId = DittoMapping.PolicyId(_options.Namespace, machineId);
        (await SendAsync(Provisioner, () =>
        {
            var request = JsonRequest(HttpMethod.Put, $"api/2/policies/{Uri.EscapeDataString(policyId)}", DittoMapping.Policy(_options));
            request.Headers.TryAddWithoutValidation("if-equal", "skip");   // 412 when the policy is the same already
            return request;
        }, ct, accept: HttpStatusCode.PreconditionFailed)).Dispose();
        foreach (var entry in entries)
        {
            var create = new JsonObject { ["policyId"] = policyId, ["attributes"] = entry.Registry.DeepClone() };
            using var created = await SendAsync(Provisioner, () =>
            {
                var request = JsonRequest(HttpMethod.Put, $"api/2/things/{Thing(entry.DeviceId)}", create);
                request.Headers.TryAddWithoutValidation("If-None-Match", "*");
                return request;
            }, ct, accept: HttpStatusCode.PreconditionFailed);
            if (created.StatusCode != HttpStatusCode.PreconditionFailed) continue;
            // The thing exists: replace the policy reference and the attributes only, so that what devices reported stays.
            (await SendAsync(Provisioner, () => JsonRequest(HttpMethod.Put, $"api/2/things/{Thing(entry.DeviceId)}/policyId", policyId), ct)).Dispose();
            (await SendAsync(Provisioner, () => JsonRequest(HttpMethod.Put, $"api/2/things/{Thing(entry.DeviceId)}/attributes", entry.Registry), ct)).Dispose();
        }
    }

    public async Task RemoveAsync(IReadOnlyCollection<string> deviceIds, CancellationToken ct)
    {
        foreach (var id in deviceIds)
            (await SendAsync(Provisioner, () => new HttpRequestMessage(HttpMethod.Delete, $"api/2/things/{Thing(id)}"), ct, accept: HttpStatusCode.NotFound)).Dispose();
    }

    public async Task MergeDesiredAsync(string deviceId, string feature, JsonObject desired, CancellationToken ct) =>
        (await SendAsync(Service, () =>
        {
            var request = JsonRequest(HttpMethod.Patch, $"api/2/things/{Thing(deviceId)}/features/{Uri.EscapeDataString(feature)}/desiredProperties", desired);
            request.Content!.Headers.ContentType = MergePatch;
            return request;
        }, ct)).Dispose();

    public async Task SendMessageAsync(string deviceId, string subject, JsonNode payload, CancellationToken ct) =>
        // timeout=0: fire and forget. Messages are not idempotent, so they are not retried.
        (await SendAsync(Service, () => JsonRequest(HttpMethod.Post, $"api/2/things/{Thing(deviceId)}/inbox/messages/{Uri.EscapeDataString(subject)}?timeout=0", payload), ct, retry: false)).Dispose();

    public async IAsyncEnumerable<TwinStreamItem> ReadAsync([EnumeratorCancellation] CancellationToken ct)
    {
        using var watchdog = CancellationTokenSource.CreateLinkedTokenSource(ct);
        watchdog.CancelAfter(_options.StreamTimeout);
        HttpResponseMessage response;
        try
        {
            var request = new HttpRequestMessage(HttpMethod.Get, $"api/2/things?namespaces={Uri.EscapeDataString(_options.Namespace)}&fields=thingId,_revision,_context");
            request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("text/event-stream"));
            response = await clients.CreateClient(Reader).SendAsync(request, HttpCompletionOption.ResponseHeadersRead, watchdog.Token);
        }
        catch (Exception e) when (IsConnectionProblem(e, ct)) { throw Unavailable(e); }

        using (response)
        {
            if (!response.IsSuccessStatusCode) throw await FailureAsync(response, ct);
            // Ditto answers once the subscription is active, so nothing is missed from here on.
            yield return new TwinStreamOpened();
            watchdog.CancelAfter(_options.StreamTimeout);
            await using var stream = await response.Content.ReadAsStreamAsync(ct);
            await using var items = SseParser.Create(stream, (_, data) => Encoding.UTF8.GetString(data)).EnumerateAsync(watchdog.Token).GetAsyncEnumerator(watchdog.Token);
            while (true)
            {
                watchdog.CancelAfter(_options.StreamTimeout);
                try { if (!await items.MoveNextAsync()) yield break; }
                catch (Exception e) when (IsConnectionProblem(e, ct)) { throw Unavailable(e); }
                // The consumer may take its time (loading everything): only silence on the wire counts.
                watchdog.CancelAfter(Timeout.InfiniteTimeSpan);
                if (items.Current.Data.Length == 0) continue;
                TwinEvent? twinEvent = null;
                try { twinEvent = JsonNode.Parse(items.Current.Data) is JsonObject o ? DittoMapping.ToEvent(o) : null; }
                catch (Exception e) when (e is JsonException or InvalidOperationException or NullReferenceException) { LogUnreadableEvent(e); }
                if (twinEvent is not null) yield return twinEvent;
            }
        }
    }

    private static HttpRequestMessage JsonRequest(HttpMethod method, string url, JsonNode body) => new(method, url) { Content = JsonContent.Create(body) };

    private async Task<HttpResponseMessage> SendAsync(string identity, Func<HttpRequestMessage> request, CancellationToken ct, HttpStatusCode? accept = null, bool retry = true)
    {
        for (var attempt = 0; ; attempt++)
        {
            Exception problem;
            try
            {
                using var message = request();
                var correlationId = Guid.NewGuid().ToString("N");
                message.Headers.TryAddWithoutValidation("correlation-id", correlationId);
                var response = await clients.CreateClient(identity).SendAsync(message, ct);
                if (response.IsSuccessStatusCode || response.StatusCode == accept) return response;
                using (response) problem = await FailureAsync(response, ct);
                LogFailure(message.Method, message.RequestUri!.AbsolutePath, (int)response.StatusCode, correlationId, problem.Message);
                if (problem is not TwinUnavailableException) throw problem;
            }
            catch (Exception e) when (IsConnectionProblem(e, ct)) { problem = Unavailable(e); }
            if (!retry || attempt >= Retries.Length) throw problem;
            await Task.Delay(Retries[attempt], ct);
        }
    }

    private static async Task<T> ReadAsync<T>(HttpResponseMessage response, CancellationToken ct) where T : JsonNode
    {
        try { return await response.Content.ReadFromJsonAsync<JsonNode>(ct) as T ?? throw new TwinUnavailableException("Ditto answered with unexpected JSON."); }
        catch (Exception e) when (e is JsonException || IsConnectionProblem(e, ct)) { throw Unavailable(e); }
    }

    private static async Task<Exception> FailureAsync(HttpResponseMessage response, CancellationToken ct)
    {
        string? message = null;
        try { message = (await response.Content.ReadFromJsonAsync<JsonObject>(ct))?["message"]?.GetValue<string>(); }
        catch (Exception e) when (e is JsonException or HttpRequestException or IOException or InvalidOperationException) { }
        var status = (int)response.StatusCode;
        message ??= response.ReasonPhrase ?? "no details";
        return status is 408 or 429 or >= 500 ? new TwinUnavailableException($"Ditto is not ready (HTTP {status}: {message})") : new TwinRejectedException(status, $"Ditto refused the request (HTTP {status}: {message})");
    }

    private static bool IsConnectionProblem(Exception e, CancellationToken ct) =>
        e is HttpRequestException or IOException or SocketException || (e is OperationCanceledException && !ct.IsCancellationRequested);

    private static TwinUnavailableException Unavailable(Exception e) =>
        new(e is OperationCanceledException ? "Ditto did not answer in time." : $"Ditto cannot be reached: {e.Message}", e);

    [LoggerMessage(LogLevel.Warning, "Ditto {Method} {Path} failed with {Status} (correlation ID {CorrelationId}): {Problem}")]
    private partial void LogFailure(HttpMethod method, string path, int status, string correlationId, string problem);
    [LoggerMessage(LogLevel.Warning, "Skipped an event from Ditto that could not be read")]
    private partial void LogUnreadableEvent(Exception e);
}
