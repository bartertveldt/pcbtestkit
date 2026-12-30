namespace Mip.Application.Files;

public enum FileKind
{
    /// <summary>A 3D model the browser can show: STEP, IGES, BREP, STL, OBJ, 3MF, GLB.</summary>
    Model,
    /// <summary>A KiCad project (zip), board or schematic, shown through KiCad itself.</summary>
    Kicad,
    /// <summary>A PDF.</summary>
    Drawing,
    Image,
    /// <summary>Kept, versioned and downloadable, without a preview: native CAD files, Gerber data, DXF and so on.</summary>
    Other,
}

public enum PreviewStatus { NotNeeded, Pending, Ready, Failed }

public sealed record FileVersion
{
    public required int Version { get; init; }
    public required string FileName { get; init; }
    public required long Size { get; init; }
    public required string Sha256 { get; init; }
    /// <summary>The hardware revision the file describes, to compare with what the device reports.</summary>
    public string? HardwareRevision { get; init; }
    public required string Comment { get; init; }
    public required DateTimeOffset UploadedAt { get; init; }
    public required string UploadedBy { get; init; }
    public PreviewStatus Preview { get; init; }
    public string? PreviewProblem { get; init; }
}

public sealed record EngineeringFile
{
    public required string Id { get; init; }
    public required string MachineId { get; init; }
    /// <summary>Null for a file about the whole machine.</summary>
    public string? ComponentId { get; init; }
    public required string Title { get; init; }
    public required FileKind Kind { get; init; }
    /// <summary>Oldest first. Versions are never changed, only added.</summary>
    public required IReadOnlyList<FileVersion> Versions { get; init; }
    /// <summary>
    /// Which part of a 3D model is which component, by the part's path in the assembly. An empty value means "none", also
    /// where the names would match.
    /// </summary>
    public IReadOnlyDictionary<string, string> PartLinks { get; init; } = new Dictionary<string, string>();
}

public sealed record StoredContent(long Size, string Sha256);

/// <summary>Where files are kept. Nothing above this interface knows whether that is a disk, a database or a PLM system.</summary>
public interface IEngineeringFileStore
{
    Task<IReadOnlyList<EngineeringFile>> LoadAsync(CancellationToken ct);
    Task SaveAsync(EngineeringFile file, CancellationToken ct);
    Task DeleteAsync(string fileId, CancellationToken ct);
    /// <summary>Stores the content of a version that is not listed in the file's data yet.</summary>
    Task<StoredContent> WriteContentAsync(string fileId, int version, Stream content, long limit, CancellationToken ct);
    Task DeleteContentAsync(string fileId, int version, CancellationToken ct);
    Stream OpenContent(string fileId, int version);
    Task WritePreviewAsync(string fileId, int version, IReadOnlyDictionary<string, byte[]> parts, CancellationToken ct);
    Stream? OpenPreview(string fileId, int version, string part);
    /// <summary>False when this was called with the name before: an example that was deleted does not come back.</summary>
    Task<bool> TryMarkSeededAsync(string name, CancellationToken ct);
}

public sealed class FileTooLargeException(long limit) : Exception($"The file is larger than {limit / 1024 / 1024} MB.");

/// <summary>KiCad cannot show this file; the message says why.</summary>
public sealed class PreviewRefusedException(string message) : Exception(message);
/// <param name="reached">True when the service was working on the file when it was lost.</param>
public sealed class PreviewUnavailableException(string message, bool reached, Exception? inner = null) : Exception(message, inner)
{
    public bool Reached { get; } = reached;
}

public interface IKicadService
{
    bool IsConfigured { get; }
    /// <summary>The files of a preview by name; "result.json" describes them.</summary>
    Task<IReadOnlyDictionary<string, byte[]>> ConvertAsync(string fileName, Stream content, CancellationToken ct);
}
