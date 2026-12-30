using System.Security.Cryptography;
using System.Text.Json;
using System.Text.RegularExpressions;
using Mip.Application.Files;
using Mip.Domain;

namespace Mip.Infrastructure.Files;

/// <summary>
/// One folder per file: file.json, and v1, v2, … with "content" and the preview's parts. Names chosen by users never become
/// paths.
/// </summary>
public sealed partial class DiskFileStore(string root) : IEngineeringFileStore
{
    [GeneratedRegex(@"\A[a-z0-9-]{1,60}\.(svg|glb|json)\z")]
    private static partial Regex PreviewPart();
    [GeneratedRegex(@"\A[0-9a-f]{32}\z")]
    private static partial Regex Id();

    private string Folder(string id) => Id().IsMatch(id) ? Path.Combine(root, id) : throw new ArgumentException("Not a file ID.", nameof(id));
    private string Folder(string id, int version) => Path.Combine(Folder(id), $"v{version}");
    private string Content(string id, int version) => Path.Combine(Folder(id, version), "content");

    public async Task<IReadOnlyList<EngineeringFile>> LoadAsync(CancellationToken ct)
    {
        Directory.CreateDirectory(root);
        var files = new List<EngineeringFile>();
        foreach (var folder in Directory.GetDirectories(root))
        {
            var data = Path.Combine(folder, "file.json");
            // A folder without data is an upload that was cut off by a crash.
            if (File.Exists(data)) files.Add(JsonSerializer.Deserialize<EngineeringFile>(await File.ReadAllTextAsync(data, ct), MipJson.Options)!);
            else if (Id().IsMatch(Path.GetFileName(folder))) Directory.Delete(folder, true);
        }
        return files;
    }

    public async Task SaveAsync(EngineeringFile file, CancellationToken ct)
    {
        var path = Path.Combine(Folder(file.Id), "file.json");
        await File.WriteAllBytesAsync(path + ".tmp", JsonSerializer.SerializeToUtf8Bytes(file, MipJson.Options), ct);
        File.Move(path + ".tmp", path, overwrite: true);
    }

    public Task DeleteAsync(string fileId, CancellationToken ct)
    {
        if (Directory.Exists(Folder(fileId))) Directory.Delete(Folder(fileId), true);
        return Task.CompletedTask;
    }

    public async Task<StoredContent> WriteContentAsync(string fileId, int version, Stream content, long limit, CancellationToken ct)
    {
        Directory.CreateDirectory(Folder(fileId, version));
        await using var file = new FileStream(Content(fileId, version), FileMode.Create, FileAccess.Write, FileShare.None, 1 << 16, true);
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        var buffer = new byte[1 << 16];
        long size = 0;
        for (int read; (read = await content.ReadAsync(buffer, ct)) > 0;)
        {
            if ((size += read) > limit) throw new FileTooLargeException(limit);
            hash.AppendData(buffer, 0, read);
            await file.WriteAsync(buffer.AsMemory(0, read), ct);
        }
        return new StoredContent(size, Convert.ToHexStringLower(hash.GetHashAndReset()));
    }

    public Task DeleteContentAsync(string fileId, int version, CancellationToken ct)
    {
        if (Directory.Exists(Folder(fileId, version))) Directory.Delete(Folder(fileId, version), true);
        if (Directory.Exists(Folder(fileId)) && !Directory.EnumerateFileSystemEntries(Folder(fileId)).Any()) Directory.Delete(Folder(fileId));
        return Task.CompletedTask;
    }

    public Stream OpenContent(string fileId, int version) => new FileStream(Content(fileId, version), FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete, 1 << 16, true);

    public async Task WritePreviewAsync(string fileId, int version, IReadOnlyDictionary<string, byte[]> parts, CancellationToken ct)
    {
        foreach (var (name, data) in parts)
            if (PreviewPart().IsMatch(name)) await File.WriteAllBytesAsync(Path.Combine(Folder(fileId, version), name), data, ct);
    }

    public Stream? OpenPreview(string fileId, int version, string part)
    {
        if (!PreviewPart().IsMatch(part)) return null;
        var path = Path.Combine(Folder(fileId, version), part);
        return File.Exists(path) ? new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete, 1 << 16, true) : null;
    }

    public async Task<bool> TryMarkSeededAsync(string name, CancellationToken ct)
    {
        var path = Path.Combine(root, "examples.txt");
        if (File.Exists(path) && (await File.ReadAllLinesAsync(path, ct)).Contains(name)) return false;
        await File.AppendAllLinesAsync(path, [name], ct);
        return true;
    }
}
