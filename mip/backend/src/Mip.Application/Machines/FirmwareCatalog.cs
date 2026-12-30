using System.Text.Json;
using Mip.Domain;

namespace Mip.Application.Machines;

/// <summary>Known firmware releases. Checked when loaded, so that a broken catalogue stops the start instead of an update.</summary>
public sealed class FirmwareCatalog
{
    public FirmwareCatalog(IReadOnlyList<FirmwareRelease> releases)
    {
        foreach (var r in releases)
        {
            SemanticVersion.Parse(r.Version);
            VersionRange.Parse(r.UpgradeFrom);
            foreach (var requirement in r.Requires) VersionRange.Parse(requirement.Versions);
        }
        Releases = releases;
    }

    public IReadOnlyList<FirmwareRelease> Releases { get; }

    public static FirmwareCatalog Load(string file) =>
        new(JsonSerializer.Deserialize<List<FirmwareRelease>>(File.ReadAllText(file), MipJson.Strict) ?? []);
}
