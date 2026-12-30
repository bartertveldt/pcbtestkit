using System.IO.Compression;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading.Channels;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using Mip.Application.Audit;
using Mip.Application.Machines;
using Mip.Domain;

namespace Mip.Application.Files;

public sealed record Upload(string FileName, string? Title, string? HardwareRevision, string Comment);
public sealed record FileChange(string? Title = null, string? ComponentId = null, IReadOnlyDictionary<string, string>? PartLinks = null);

/// <summary>CAD models, KiCad projects and documents of machines and their components, with every version kept.</summary>
public sealed partial class EngineeringFiles(IEngineeringFileStore store, IKicadService kicad, DefinitionService definitions, AuditLog audit, TimeProvider time, ILogger<EngineeringFiles> logger)
{
    public const long MaxBytes = 200L * 1024 * 1024;
    private const int MaxLinks = 5000;

    private static readonly Dictionary<string, FileKind> Kinds = new(StringComparer.OrdinalIgnoreCase)
    {
        [".step"] = FileKind.Model, [".stp"] = FileKind.Model, [".iges"] = FileKind.Model, [".igs"] = FileKind.Model, [".brep"] = FileKind.Model, [".brp"] = FileKind.Model,
        [".stl"] = FileKind.Model, [".obj"] = FileKind.Model, [".3mf"] = FileKind.Model, [".glb"] = FileKind.Model,
        [".kicad_pcb"] = FileKind.Kicad, [".kicad_sch"] = FileKind.Kicad,
        [".pdf"] = FileKind.Drawing, [".png"] = FileKind.Image, [".jpg"] = FileKind.Image, [".jpeg"] = FileKind.Image, [".webp"] = FileKind.Image, [".svg"] = FileKind.Image,
    };

    private readonly Lock _gate = new();
    private readonly Dictionary<string, EngineeringFile> _files = [];
    private readonly HashSet<string> _uploading = [];
    private readonly SemaphoreSlim _changing = new(1, 1);
    private readonly Channel<bool> _work = Channel.CreateBounded<bool>(new BoundedChannelOptions(1) { FullMode = BoundedChannelFullMode.DropWrite });

    /// <summary>The ID of the machine whose files changed.</summary>
    public event Action<string>? Changed;

    /// <summary>Tells browsers to load again what belongs to the machine's files.</summary>
    public void Announce(string machineId) => Changed?.Invoke(machineId);

    public async Task InitializeAsync(string examplesPath, CancellationToken ct)
    {
        foreach (var f in await store.LoadAsync(ct)) _files[f.Id] = f;
        await SeedAsync(examplesPath, ct);
        _work.Writer.TryWrite(true);
    }

    public IReadOnlyList<EngineeringFile> List(string machineId)
    {
        definitions.Get(machineId);
        lock (_gate) return [.. _files.Values.Where(f => f.MachineId == machineId).OrderBy(f => f.ComponentId is not null).ThenBy(f => f.Title, StringComparer.OrdinalIgnoreCase)];
    }

    public EngineeringFile Get(string machineId, string fileId)
    {
        lock (_gate) return _files.GetValueOrDefault(fileId) is { } f && f.MachineId == machineId ? f : throw new NotFoundProblem("The file");
    }

    public (EngineeringFile File, FileVersion Version) Get(string machineId, string fileId, int version)
    {
        var file = Get(machineId, fileId);
        return (file, file.Versions.FirstOrDefault(v => v.Version == version) ?? throw new NotFoundProblem($"Version {version} of the file"));
    }

    public Stream OpenContent(EngineeringFile file, FileVersion version) => store.OpenContent(file.Id, version.Version);
    public Stream OpenPreview(EngineeringFile file, FileVersion version, string part) => store.OpenPreview(file.Id, version.Version, part) ?? throw new NotFoundProblem("The preview");

    public Task AuditDownloadAsync(EngineeringFile file, FileVersion version, Actor actor, CancellationToken ct) =>
        audit.WriteAsync(actor, "file.download", AuditOutcome.Succeeded, $"Downloaded version {version.Version} of '{file.Title}' ({version.FileName}).", file.MachineId, file.ComponentId, Details(file, version), ct);

    public async Task<EngineeringFile> AddAsync(string machineId, string? componentId, Upload upload, Stream content, Actor actor, CancellationToken ct)
    {
        CheckPlace(machineId, componentId);
        upload = Check(upload);
        var id = Guid.CreateVersion7().ToString("N");
        var title = string.IsNullOrWhiteSpace(upload.Title) ? Path.GetFileNameWithoutExtension(upload.FileName) : upload.Title.Trim();
        return await StoreAsync(id, 1, upload, content, actor, (kind, version) => new EngineeringFile
        {
            Id = id, MachineId = machineId, ComponentId = componentId, Title = title, Kind = kind, Versions = [version],
        }, ct);
    }

    public async Task<EngineeringFile> AddVersionAsync(string machineId, string fileId, Upload upload, Stream content, Actor actor, CancellationToken ct)
    {
        Get(machineId, fileId);
        upload = Check(upload);
        // Uploads can take minutes, so they do not hold up other changes; only a second one to the same file has to wait.
        lock (_gate) if (!_uploading.Add(fileId)) throw new ConflictProblem("Somebody is already uploading a new version of this file.");
        try
        {
            var next = Get(machineId, fileId).Versions[^1].Version + 1;
            return await StoreAsync(fileId, next, upload, content, actor, (kind, version) =>
            {
                var current = Get(machineId, fileId);
                if (kind != current.Kind) throw new ValidationProblem("fileName", "A new version has to be the same kind of file. Add this one as a new file.");
                return current with { Versions = [.. current.Versions, version] };
            }, ct);
        }
        finally { lock (_gate) _uploading.Remove(fileId); }
    }

    public async Task<EngineeringFile> ChangeAsync(string machineId, string fileId, FileChange change, Actor actor, CancellationToken ct)
    {
        await _changing.WaitAsync(ct);
        try
        {
            var file = Get(machineId, fileId);
            var next = file;
            if (change.Title is not null) next = next with { Title = CheckText("title", change.Title, 200) };
            if (change.ComponentId is not null)
            {
                var component = change.ComponentId.Length == 0 ? null : change.ComponentId;
                CheckPlace(machineId, component);
                next = next with { ComponentId = component };
            }
            if (change.PartLinks is { } links)
            {
                if (file.Kind != FileKind.Model) throw new ValidationProblem("partLinks", "Only 3D models have parts.");
                if (links.Count > MaxLinks || links.Keys.Any(k => k.Length is 0 or > 1000)) throw new ValidationProblem("partLinks", "Too many links, or a part's name is too long.");
                foreach (var id in links.Values.Where(v => v.Length > 0).Distinct()) definitions.GetComponent(machineId, id);
                next = next with { PartLinks = links };
            }
            await audit.WriteAsync(actor, "file.change", AuditOutcome.Succeeded, $"Changed '{next.Title}'.", machineId, next.ComponentId,
                new JsonObject { ["fileId"] = fileId, ["before"] = Properties(file), ["after"] = Properties(next) }, ct);
            await SaveAsync(next, ct);
            return next;
        }
        finally { _changing.Release(); }
    }

    public async Task DeleteAsync(string machineId, string fileId, Actor actor, CancellationToken ct)
    {
        await _changing.WaitAsync(ct);
        try
        {
            var file = Get(machineId, fileId);
            await audit.WriteAsync(actor, "file.delete", AuditOutcome.Succeeded, $"Deleted '{file.Title}' with {file.Versions.Count} version(s).", machineId, file.ComponentId, Details(file, file.Versions[^1]), ct);
            await store.DeleteAsync(fileId, ct);
            lock (_gate) _files.Remove(fileId);
        }
        finally { _changing.Release(); }
        Changed?.Invoke(machineId);
    }

    private async Task<EngineeringFile> StoreAsync(string id, int number, Upload upload, Stream content, Actor actor, Func<FileKind, FileVersion, EngineeringFile> build, CancellationToken ct)
    {
        try
        {
            var stored = await store.WriteContentAsync(id, number, content, MaxBytes, ct);
            if (stored.Size == 0) throw new ValidationProblem("file", "The file is empty.");
            var kind = KindOf(id, number, upload.FileName);
            await _changing.WaitAsync(ct);
            try
            {
                var file = build(kind, new FileVersion
                {
                    Version = number, FileName = upload.FileName, Size = stored.Size, Sha256 = stored.Sha256, HardwareRevision = upload.HardwareRevision, Comment = upload.Comment,
                    UploadedAt = time.GetUtcNow(), UploadedBy = actor.Name, Preview = kind == FileKind.Kicad ? PreviewStatus.Pending : PreviewStatus.NotNeeded,
                });
                await audit.WriteAsync(actor, "file.upload", AuditOutcome.Succeeded, $"Uploaded version {number} of '{file.Title}' ({upload.FileName}).", file.MachineId, file.ComponentId, Details(file, file.Versions[^1]), ct);
                await SaveAsync(file, ct);
                _work.Writer.TryWrite(true);
                return file;
            }
            finally { _changing.Release(); }
        }
        catch (Exception e)
        {
            await store.DeleteContentAsync(id, number, CancellationToken.None);
            if (e is FileTooLargeException) throw new ValidationProblem("file", e.Message);
            throw;
        }
    }

    private FileKind KindOf(string id, int version, string fileName)
    {
        var extension = Path.GetExtension(fileName);
        if (Kinds.TryGetValue(extension, out var kind)) return kind;
        if (!extension.Equals(".zip", StringComparison.OrdinalIgnoreCase)) return FileKind.Other;
        try
        {
            using var zip = new ZipArchive(store.OpenContent(id, version), ZipArchiveMode.Read);
            return zip.Entries.Any(e => Path.GetExtension(e.FullName).ToLowerInvariant() is ".kicad_pcb" or ".kicad_sch") ? FileKind.Kicad : FileKind.Other;
        }
        catch (InvalidDataException) { throw new ValidationProblem("file", "The zip archive is damaged."); }
    }

    private async Task SaveAsync(EngineeringFile file, CancellationToken ct)
    {
        await store.SaveAsync(file, ct);
        lock (_gate) _files[file.Id] = file;
        Changed?.Invoke(file.MachineId);
    }

    private void CheckPlace(string machineId, string? componentId)
    {
        if (componentId is null) definitions.Get(machineId); else definitions.GetComponent(machineId, componentId);
    }

    private static Upload Check(Upload u)
    {
        // Browsers send the bare name; anything else is reduced to it.
        var name = u.FileName.Replace('\\', '/').Split('/')[^1].Trim();
        name = string.Concat(name.Where(c => !char.IsControl(c)));
        if (name.Length is 0 or > 200 || name is "." or "..") throw new ValidationProblem("fileName", "Between 1 and 200 characters.");
        if (u.Title is not null) CheckText("title", u.Title, 200);
        var revision = string.IsNullOrWhiteSpace(u.HardwareRevision) ? null : CheckText("hardwareRevision", u.HardwareRevision, 50);
        return u with { FileName = name, HardwareRevision = revision, Comment = CheckText("comment", u.Comment, 500) };
    }

    private static string CheckText(string path, string? value, int max) =>
        string.IsNullOrWhiteSpace(value) || value.Length > max ? throw new ValidationProblem(path, $"Between 1 and {max} characters.") : value.Trim();

    private static JsonObject Details(EngineeringFile f, FileVersion v) => new() { ["fileId"] = f.Id, ["version"] = v.Version, ["fileName"] = v.FileName, ["size"] = v.Size, ["sha256"] = v.Sha256 };
    private static JsonObject Properties(EngineeringFile f) => new() { ["title"] = f.Title, ["componentId"] = f.ComponentId, ["partLinks"] = JsonSerializer.SerializeToNode(f.PartLinks) };

    // --- examples -----------------------------------------------------------------------------------------------------

    private sealed record Example(string File, string MachineId, string? ComponentId, string Title, string? HardwareRevision, string Comment);

    private async Task SeedAsync(string path, CancellationToken ct)
    {
        var list = Path.Combine(path, "files.json");
        if (!File.Exists(list)) return;
        foreach (var e in JsonSerializer.Deserialize<List<Example>>(await File.ReadAllTextAsync(list, ct), MipJson.Options)!)
        {
            try
            {
                if (definitions.Find(e.MachineId) is null) continue;
                await using var content = File.OpenRead(Path.Combine(path, e.File));
                if (!await store.TryMarkSeededAsync(e.File, ct)) continue;
                await AddAsync(e.MachineId, e.ComponentId, new Upload(e.File, e.Title, e.HardwareRevision, e.Comment), content, Actor.System, ct);
            }
            catch (Exception x) when (x is ApplicationProblem or IOException) { LogExampleFailed(e.File, x.Message); }
        }
    }

    // --- previews -----------------------------------------------------------------------------------------------------

    /// <summary>Completes when there may be something to do.</summary>
    public ValueTask<bool> WaitForWorkAsync(CancellationToken ct) => _work.Reader.ReadAsync(ct);

    /// <summary>Prepares every preview that is still missing. False when the KiCad service cannot be reached now.</summary>
    public async Task<bool> PreparePreviewsAsync(Dictionary<(string, int), int> attempts, CancellationToken ct)
    {
        while (NextPending() is var (file, version))
        {
            try
            {
                if (!kicad.IsConfigured) throw new PreviewRefusedException("This installation has no KiCad service.");
                await using var content = store.OpenContent(file.Id, version.Version);
                await store.WritePreviewAsync(file.Id, version.Version, await kicad.ConvertAsync(version.FileName, content, ct), ct);
                await SetPreviewAsync(file, version, PreviewStatus.Ready, null, ct);
            }
            catch (PreviewRefusedException e) { await SetPreviewAsync(file, version, PreviewStatus.Failed, e.Message, ct); }
            catch (PreviewUnavailableException e)
            {
                // A file that makes the service fall over must not be tried for ever.
                var key = (file.Id, version.Version);
                if (e.Reached && (attempts[key] = attempts.GetValueOrDefault(key) + 1) >= 3) await SetPreviewAsync(file, version, PreviewStatus.Failed, "KiCad could not process this file.", ct);
                else return false;
            }
            catch (IOException) when (!Exists(file.Id)) { }   // deleted meanwhile
        }
        return true;
    }

    private bool Exists(string id) { lock (_gate) return _files.ContainsKey(id); }

    private (EngineeringFile, FileVersion)? NextPending()
    {
        lock (_gate)
            foreach (var f in _files.Values)
                if (f.Versions.LastOrDefault(v => v.Preview == PreviewStatus.Pending) is { } v) return (f, v);
        return null;
    }

    private async Task SetPreviewAsync(EngineeringFile file, FileVersion version, PreviewStatus status, string? problem, CancellationToken ct)
    {
        await _changing.WaitAsync(ct);
        try
        {
            EngineeringFile? current;
            lock (_gate) current = _files.GetValueOrDefault(file.Id);
            if (current is null) { await store.DeleteAsync(file.Id, ct); return; }
            await SaveAsync(current with { Versions = [.. current.Versions.Select(v => v.Version == version.Version ? v with { Preview = status, PreviewProblem = problem } : v)] }, ct);
        }
        finally { _changing.Release(); }
    }

    [LoggerMessage(LogLevel.Warning, "Could not add the example file {File}: {Problem}")]
    private partial void LogExampleFailed(string file, string problem);
}

public sealed partial class PreviewWorker(EngineeringFiles files, TimeProvider time, ILogger<PreviewWorker> logger) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        var attempts = new Dictionary<(string, int), int>();
        try
        {
            while (await files.WaitForWorkAsync(stoppingToken))
                while (!await TryAsync(attempts, stoppingToken)) await Task.Delay(TimeSpan.FromSeconds(10), time, stoppingToken);
        }
        catch (OperationCanceledException) { }
    }

    private async Task<bool> TryAsync(Dictionary<(string, int), int> attempts, CancellationToken ct)
    {
        try { return await files.PreparePreviewsAsync(attempts, ct); }
        catch (Exception e) when (e is not OperationCanceledException) { LogFailed(e); return false; }
    }

    [LoggerMessage(LogLevel.Error, "Preparing a preview failed")]
    private partial void LogFailed(Exception e);
}
