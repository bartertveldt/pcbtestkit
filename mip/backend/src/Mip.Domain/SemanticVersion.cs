using System.Diagnostics.CodeAnalysis;
using System.Globalization;

namespace Mip.Domain;

/// <summary>major.minor.patch. Firmware versions with other shapes are rejected when a definition is validated.</summary>
public readonly record struct SemanticVersion(int Major, int Minor, int Patch) : IComparable<SemanticVersion>
{
    public static bool TryParse([NotNullWhen(true)] string? text, out SemanticVersion version)
    {
        version = default;
        var parts = text?.Split('.');
        if (parts is not { Length: 3 }) return false;
        Span<int> n = stackalloc int[3];
        for (var i = 0; i < 3; i++)
            if (!int.TryParse(parts[i], NumberStyles.None, CultureInfo.InvariantCulture, out n[i])) return false;
        version = new SemanticVersion(n[0], n[1], n[2]);
        return true;
    }

    public static SemanticVersion Parse(string text) =>
        TryParse(text, out var v) ? v : throw new FormatException($"'{text}' is not a version (expected major.minor.patch).");

    public int CompareTo(SemanticVersion other) => (Major, Minor, Patch).CompareTo((other.Major, other.Minor, other.Patch));
    public override string ToString() => string.Create(CultureInfo.InvariantCulture, $"{Major}.{Minor}.{Patch}");
}

/// <summary>Comparisons joined by spaces, all of which must hold: "&gt;=2.0.0 &lt;3.0.0". "*" matches everything.</summary>
public sealed class VersionRange
{
    private static readonly string[] Operators = [">=", "<=", ">", "<", "="];
    private readonly List<(string Op, SemanticVersion Version)> _terms = [];

    private VersionRange() { }

    public static bool TryParse(string? text, [NotNullWhen(true)] out VersionRange? range)
    {
        range = null;
        if (string.IsNullOrWhiteSpace(text)) return false;
        var result = new VersionRange();
        if (text.Trim() != "*")
        {
            foreach (var term in text.Split(' ', StringSplitOptions.RemoveEmptyEntries))
            {
                var op = Operators.FirstOrDefault(o => term.StartsWith(o, StringComparison.Ordinal));
                if (!SemanticVersion.TryParse(term[(op?.Length ?? 0)..], out var version)) return false;
                result._terms.Add((op ?? "=", version));
            }
        }
        range = result;
        return true;
    }

    public static VersionRange Parse(string text) =>
        TryParse(text, out var r) ? r : throw new FormatException($"'{text}' is not a version range.");

    public bool Contains(SemanticVersion version) => _terms.TrueForAll(t =>
    {
        var c = version.CompareTo(t.Version);
        return t.Op switch { ">=" => c >= 0, "<=" => c <= 0, ">" => c > 0, "<" => c < 0, _ => c == 0 };
    });
}
