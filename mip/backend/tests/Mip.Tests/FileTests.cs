using System.IO.Compression;
using System.Net;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json.Nodes;
using Mip.Application.Files;

namespace Mip.Tests;

public sealed class FileTests : IAsyncLifetime
{
    private const string Files = $"/api/v1/machines/{ApiFixture.Machine}/files";
    private readonly ApiFixture _app = new();
    private HttpClient _engineer = null!;

    public async ValueTask InitializeAsync() => _engineer = await _app.SignInAsync("engineer");
    public ValueTask DisposeAsync() => _app.DisposeAsync();

    private static ByteArrayContent Body(string text) => new(Encoding.UTF8.GetBytes(text));
    private Task<HttpResponseMessage> Add(string fileName, HttpContent body, string more = "") =>
        _engineer.PostAsync($"{Files}?fileName={Uri.EscapeDataString(fileName)}&comment=test{more}", body);
    private static async Task<JsonNode> Read(HttpResponseMessage response)
    {
        Assert.True(response.IsSuccessStatusCode, $"{response.StatusCode}: {await response.Content.ReadAsStringAsync()}");
        return (await response.Content.ReadFromJsonAsync<JsonNode>())!;
    }
    private async Task<JsonNode> File(string id) => (await _engineer.GetFromJsonAsync<JsonArray>(Files))!.Single(f => (string)f!["id"]! == id)!;

    [Fact]
    public async Task Examples_are_there_from_the_start_and_only_for_those_who_may_see_files()
    {
        var titles = (await _engineer.GetFromJsonAsync<JsonArray>(Files))!.Select(f => (string)f!["title"]!);
        Assert.Contains("Machine assembly", titles);
        Assert.Contains("Sensor electronics", titles);
        Assert.Equal(HttpStatusCode.Forbidden, (await (await _app.SignInAsync("viewer")).GetAsync(Files)).StatusCode);
        var op = await _app.SignInAsync("operator");
        Assert.Equal(HttpStatusCode.OK, (await op.GetAsync(Files)).StatusCode);
        Assert.Equal(HttpStatusCode.Forbidden, (await op.PostAsync($"{Files}?fileName=a.stl&comment=x", Body("x"))).StatusCode);
    }

    [Fact]
    public async Task Every_version_stays_and_a_download_is_audited()
    {
        var file = await Read(await Add("bracket.step", Body("first"), "&componentId=drive-filler&hardwareRevision=B"));
        var id = (string)file["id"]!;
        Assert.Equal("model", (string)file["kind"]!);
        Assert.Equal("bracket", (string)file["title"]!);
        file = await Read(await _engineer.PostAsync($"{Files}/{id}/versions?fileName=bracket-2.stp&comment=new", Body("second")));
        Assert.Equal(2, file["versions"]!.AsArray().Count);
        Assert.Equal("first", await _engineer.GetStringAsync($"{Files}/{id}/versions/1/content"));
        var download = await _engineer.GetAsync($"{Files}/{id}/versions/2/content?download=true");
        Assert.Equal("second", await download.Content.ReadAsStringAsync());
        Assert.Equal("attachment", download.Content.Headers.ContentDisposition!.DispositionType);
        var audit = (await _engineer.GetFromJsonAsync<JsonArray>("/api/v1/audit"))!.Select(a => (string)a!["action"]!).ToList();
        Assert.Equal(["file.download", "file.upload", "file.upload"], audit.Take(3));
        // The hash is what lets anyone check that the file is still the one that was uploaded.
        Assert.Equal("a7937b64b8caa58f03721bb6bacf5c78cb235febe0e70b1b84cd99541461a08e", (string)file["versions"]![0]!["sha256"]!);
    }

    [Fact]
    public async Task A_new_version_has_to_be_the_same_kind_of_file_and_leaves_nothing_behind_when_refused()
    {
        var id = (string)(await Read(await Add("a.step", Body("x"))))["id"]!;
        Assert.Equal(HttpStatusCode.UnprocessableEntity, (await _engineer.PostAsync($"{Files}/{id}/versions?fileName=a.pdf&comment=x", Body("x"))).StatusCode);
        Assert.Single((await File(id))["versions"]!.AsArray());
        Assert.False(Directory.Exists(Path.Combine(_app.FilesPath, id, "v2")));
    }

    [Theory]
    [InlineData("../../etc/passwd", "passwd")]
    [InlineData("C:\\work\\part.stl", "part.stl")]
    public async Task A_file_name_never_becomes_a_path(string sent, string kept)
    {
        var file = await Read(await Add(sent, Body("x")));
        Assert.Equal(kept, (string)file["versions"]![0]!["fileName"]!);
        Assert.True(System.IO.File.Exists(Path.Combine(_app.FilesPath, (string)file["id"]!, "v1", "content")));
    }

    [Fact]
    public async Task Empty_files_and_unknown_components_are_refused()
    {
        var before = Directory.GetDirectories(_app.FilesPath).Length;
        Assert.Equal(HttpStatusCode.UnprocessableEntity, (await Add("a.step", Body(""))).StatusCode);
        Assert.Equal(HttpStatusCode.NotFound, (await Add("a.step", Body("x"), "&componentId=nothing")).StatusCode);
        Assert.Equal(before, Directory.GetDirectories(_app.FilesPath).Length);
    }

    private static ByteArrayContent Zip(string entry)
    {
        using var data = new MemoryStream();
        using (var zip = new ZipArchive(data, ZipArchiveMode.Create, true)) zip.CreateEntry(entry).Open().Dispose();
        return new ByteArrayContent(data.ToArray());
    }

    [Fact]
    public async Task A_KiCad_project_gets_a_preview_and_other_archives_do_not()
    {
        Assert.Equal("other", (string)(await Read(await Add("gerbers.zip", Zip("top.gbr"))))["kind"]!);
        var id = (string)(await Read(await Add("board.zip", Zip("board/board.kicad_pcb"))))["id"]!;
        await ApiFixture.Until(async () => (string)(await File(id))["versions"]![0]!["preview"]! == "ready");
        var picture = await _engineer.GetAsync($"{Files}/{id}/versions/1/preview/board-front.svg");
        Assert.Equal("image/svg+xml", picture.Content.Headers.ContentType!.MediaType);
        Assert.Contains("sandbox", picture.Headers.GetValues("Content-Security-Policy").Single());
        Assert.Equal(HttpStatusCode.NotFound, (await _engineer.GetAsync($"{Files}/{id}/versions/1/preview/..%2F..%2Ffile.json")).StatusCode);
        Assert.Empty(Directory.GetFiles(_app.FilesPath, "escape.svg", SearchOption.AllDirectories));
    }

    [Fact]
    public async Task A_file_KiCad_cannot_open_says_why()
    {
        _app.Kicad.Answer = _ => throw new PreviewRefusedException("Too new.");
        var id = (string)(await Read(await Add("board.kicad_pcb", Body("x"))))["id"]!;
        await ApiFixture.Until(async () => (string)(await File(id))["versions"]![0]!["preview"]! == "failed");
        Assert.Equal("Too new.", (string)(await File(id))["versions"]![0]!["previewProblem"]!);
    }

    [Fact]
    public async Task Parts_are_linked_to_existing_components_only()
    {
        var id = (string)(await Read(await Add("line.step", Body("x"))))["id"]!;
        Assert.Equal(HttpStatusCode.NotFound, (await _engineer.PatchAsJsonAsync($"{Files}/{id}", new { partLinks = new Dictionary<string, string> { ["Line/PLC"] = "nothing" } })).StatusCode);
        var file = await Read(await _engineer.PatchAsJsonAsync($"{Files}/{id}", new { partLinks = new Dictionary<string, string> { ["Line/PLC"] = "plc-01", ["Line/Frame"] = "" } }));
        Assert.Equal("plc-01", (string)file["partLinks"]!["Line/PLC"]!);
        Assert.Equal(HttpStatusCode.NoContent, (await _engineer.DeleteAsync($"{Files}/{id}")).StatusCode);
        Assert.False(Directory.Exists(Path.Combine(_app.FilesPath, id)));
    }
}
