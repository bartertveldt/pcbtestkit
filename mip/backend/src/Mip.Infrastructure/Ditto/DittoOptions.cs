using System.ComponentModel.DataAnnotations;

namespace Mip.Infrastructure.Ditto;

/// <summary>
/// Three identities with separate credentials. What each may do is enforced by Ditto's policies, not only by this code:
/// Reader reads; Service also writes desired state and sends messages; Provisioner creates things and policies.
/// </summary>
public sealed class DittoOptions
{
    [Required] public string BaseUrl { get; set; } = "https://ditto-proxy:8443";
    [Required, RegularExpression(@"^[a-zA-Z]\w*(\.[a-zA-Z]\w*)*$")] public string Namespace { get; set; } = "mip.assets";
    /// <summary>PEM file with the CA that signed the Ditto proxy's certificate; the system's trust store when empty.</summary>
    public string? CaCertificateFile { get; set; }
    public DittoCredential Reader { get; set; } = new() { UserName = "mip-reader" };
    public DittoCredential Service { get; set; } = new() { UserName = "mip-service" };
    public DittoCredential Provisioner { get; set; } = new() { UserName = "mip-provisioner" };
    /// <summary>Ditto sends an empty event every second; a stream that is silent for longer is dead.</summary>
    public TimeSpan StreamTimeout { get; set; } = TimeSpan.FromSeconds(15);
}

public sealed class DittoCredential
{
    [Required] public string UserName { get; set; } = "";
    [Required] public string Password { get; set; } = "";
}
