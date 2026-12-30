using System.Security.Cryptography;
using System.Text;

namespace Mip.Domain;

public sealed record FirmwareRelease
{
    public required string Manufacturer { get; init; }
    public required string Model { get; init; }
    public required string Version { get; init; }
    public required DateOnly ReleaseDate { get; init; }
    public required string Notes { get; init; }
    /// <summary>Hardware revisions this release runs on; empty = all.</summary>
    public IReadOnlyList<string> HardwareRevisions { get; init; } = [];
    /// <summary>Versions this release can be installed from.</summary>
    public string UpgradeFrom { get; init; } = "*";
    public IReadOnlyList<FirmwareRequirement> Requires { get; init; } = [];
}

/// <summary>A component the updated one depends on must run a firmware in this range.</summary>
public sealed record FirmwareRequirement
{
    public required ComponentType ComponentType { get; init; }
    public required string Versions { get; init; }
}

public enum CompatibilityStatus { UpToDate, Compatible, Incompatible, NoRelease }

public sealed record FirmwareAssessment(CompatibilityStatus Status, FirmwareRelease? Release, IReadOnlyList<string> Reasons);

public static class FirmwareCompatibility
{
    /// <summary>The best newer release for a component: the newest compatible one, else the newest with the reasons against it.</summary>
    public static FirmwareAssessment Assess(IEnumerable<FirmwareRelease> catalog, MachineDefinition machine, ComponentDefinition component,
        string hardwareRevision, string currentVersion, Func<string, string?> runningVersionOf)
    {
        var releases = catalog.Where(r => r.Manufacturer == component.Manufacturer && r.Model == component.Model)
            .OrderByDescending(r => SemanticVersion.Parse(r.Version)).ToList();
        if (releases.Count == 0) return new FirmwareAssessment(CompatibilityStatus.NoRelease, null, []);
        if (!SemanticVersion.TryParse(currentVersion, out var current))
            return new FirmwareAssessment(CompatibilityStatus.Incompatible, null, [$"The running version '{currentVersion}' is not known."]);
        var newer = releases.Where(r => SemanticVersion.Parse(r.Version).CompareTo(current) > 0).ToList();
        if (newer.Count == 0) return new FirmwareAssessment(CompatibilityStatus.UpToDate, null, []);
        foreach (var release in newer)
            if (Check(release, machine, component, hardwareRevision, currentVersion, runningVersionOf).Count == 0)
                return new FirmwareAssessment(CompatibilityStatus.Compatible, release, []);
        return new FirmwareAssessment(CompatibilityStatus.Incompatible, newer[0],
            Check(newer[0], machine, component, hardwareRevision, currentVersion, runningVersionOf));
    }

    /// <summary>Every reason a release cannot be installed; empty when it can.</summary>
    public static IReadOnlyList<string> Check(FirmwareRelease release, MachineDefinition machine, ComponentDefinition component,
        string hardwareRevision, string currentVersion, Func<string, string?> runningVersionOf)
    {
        var reasons = new List<string>();
        if (release.Manufacturer != component.Manufacturer || release.Model != component.Model)
            return [$"The release is for {release.Manufacturer} {release.Model}."];
        if (release.HardwareRevisions.Count > 0 && !release.HardwareRevisions.Contains(hardwareRevision))
            reasons.Add($"Needs hardware revision {string.Join(" or ", release.HardwareRevisions)}; this component has {hardwareRevision}.");
        if (!SemanticVersion.TryParse(currentVersion, out var current)) reasons.Add($"The running version '{currentVersion}' is not known.");
        else if (!VersionRange.Parse(release.UpgradeFrom).Contains(current))
            reasons.Add($"Can only be installed from versions {release.UpgradeFrom}; this component runs {current}.");
        foreach (var requirement in release.Requires)
        {
            var range = VersionRange.Parse(requirement.Versions);
            foreach (var other in component.Dependencies.Select(d => machine.FindComponent(d.ComponentId)!)
                         .Where(o => o.Type == requirement.ComponentType))
                if (!SemanticVersion.TryParse(runningVersionOf(other.Id), out var version) || !range.Contains(version))
                    reasons.Add($"{other.Name} must run {requirement.Versions}; it runs {runningVersionOf(other.Id) ?? "an unknown version"}.");
        }
        return reasons;
    }

    /// <summary>
    /// The prototype has no real firmware images. This stands in for one, so that the checksum the simulated device computes
    /// is a real SHA-256 over what it "downloaded". It proves integrity only: releases are not signed.
    /// </summary>
    public static byte[] SimulatedImage(string manufacturer, string model, string version) =>
        Encoding.UTF8.GetBytes($"MIP simulated firmware image\n{manufacturer}\n{model}\n{version}\n");

    public static string Sha256(byte[] image) => Convert.ToHexStringLower(SHA256.HashData(image));
}
