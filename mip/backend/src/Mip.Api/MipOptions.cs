namespace Mip.Api;

public sealed class MipOptions
{
    public string DefinitionsPath { get; set; } = "definitions";
    /// <summary>Where uploaded CAD files, KiCad projects and documents are kept.</summary>
    public string FilesPath { get; set; } = "files";
    public string? DataProtectionPath { get; set; }
    /// <summary>Creates engineer, operator and viewer next to the administrator, when their passwords are configured.</summary>
    public bool SeedDemoUsers { get; set; }
    public bool EnableSimulation { get; set; }
    public double SessionHours { get; set; } = 8;
    public BootstrapUsers Bootstrap { get; set; } = new();
}

/// <summary>Initial passwords. They are used once, when the user does not exist yet.</summary>
public sealed class BootstrapUsers
{
    public string? AdminPassword { get; set; }
    public string? EngineerPassword { get; set; }
    public string? OperatorPassword { get; set; }
    public string? ViewerPassword { get; set; }
}
