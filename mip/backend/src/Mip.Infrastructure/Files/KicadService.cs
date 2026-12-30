using System.IO.Compression;
using System.Net;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Mip.Application.Files;

namespace Mip.Infrastructure.Files;

/// <summary>The container that runs KiCad (infra/kicad/server.py). It handles untrusted files, so its answers are not trusted either.</summary>
public sealed class KicadService(IHttpClientFactory clients) : IKicadService
{
    public const string Client = "kicad";
    private const long MaxPreview = 1024L * 1024 * 1024;

    public bool IsConfigured => clients.CreateClient(Client).BaseAddress is not null;

    public async Task<IReadOnlyDictionary<string, byte[]>> ConvertAsync(string fileName, Stream content, CancellationToken ct)
    {
        try
        {
            using var request = new HttpRequestMessage(HttpMethod.Post, "convert") { Content = new StreamContent(content) };
            request.Content.Headers.ContentLength = content.Length;
            // Only the ending matters to the service, and headers are ASCII.
            request.Headers.TryAddWithoutValidation("X-File-Name", string.Concat(fileName.Select(c => char.IsAsciiLetterOrDigit(c) || c is '.' or '_' or '-' ? c : '_')));
            using var response = await clients.CreateClient(Client).SendAsync(request, ct);
            if (response.StatusCode == HttpStatusCode.UnprocessableEntity)
                throw new PreviewRefusedException(JsonNode.Parse(await response.Content.ReadAsStringAsync(ct))?["message"]?.GetValue<string>() ?? "KiCad cannot show this file.");
            if (!response.IsSuccessStatusCode) throw new PreviewUnavailableException($"The KiCad service answered with status {(int)response.StatusCode}.", true);
            return Unpack(await response.Content.ReadAsStreamAsync(ct));
        }
        catch (HttpRequestException e) { throw new PreviewUnavailableException(e.Message, e.HttpRequestError is not (HttpRequestError.ConnectionError or HttpRequestError.NameResolutionError), e); }
        catch (Exception e) when (e is IOException or JsonException or InvalidDataException) { throw new PreviewUnavailableException(e.Message, true, e); }
        catch (OperationCanceledException e) when (!ct.IsCancellationRequested) { throw new PreviewUnavailableException("The KiCad service took too long.", true, e); }
    }

    private static Dictionary<string, byte[]> Unpack(Stream answer)
    {
        var parts = new Dictionary<string, byte[]>();
        using var zip = new ZipArchive(answer, ZipArchiveMode.Read, false, Encoding.UTF8);
        if (zip.Entries.Count > 1000 || zip.Entries.Sum(e => e.Length) > MaxPreview) throw new InvalidDataException("The preview is too large.");
        foreach (var entry in zip.Entries)
        {
            using var source = entry.Open();
            var data = new byte[entry.Length];
            source.ReadExactly(data);
            parts[entry.FullName] = data;
        }
        return parts.ContainsKey("result.json") ? parts : throw new InvalidDataException("The preview has no description.");
    }
}
