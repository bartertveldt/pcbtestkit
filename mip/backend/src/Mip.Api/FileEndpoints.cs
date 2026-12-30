using System.ComponentModel;
using Mip.Application.Files;
using Mip.Application.Security;

namespace Mip.Api;

public sealed record FileChangeRequest(string? Title, [property: Description("Empty for the whole machine")] string? ComponentId, Dictionary<string, string>? PartLinks);

public static class FileEndpoints
{
    // Shown by the browser as what they are. Everything else is only data to it.
    private static readonly Dictionary<string, string> Shown = new(StringComparer.OrdinalIgnoreCase)
    {
        [".pdf"] = "application/pdf", [".png"] = "image/png", [".jpg"] = "image/jpeg", [".jpeg"] = "image/jpeg", [".webp"] = "image/webp", [".svg"] = "image/svg+xml",
    };

    public static void Map(RouteGroupBuilder g)
    {
        g.MapGet("", (string machineId, EngineeringFiles files) => TypedResults.Ok(files.List(machineId))).RequireAuthorization(Permissions.ReadFiles)
            .WithSummary("CAD models, KiCad projects and documents of a machine, with all their versions");
        g.MapPost("", async (string machineId, string fileName, string comment, string? componentId, string? title, string? hardwareRevision, EngineeringFiles files, HttpContext c, CancellationToken ct) =>
            {
                var file = await files.AddAsync(machineId, string.IsNullOrEmpty(componentId) ? null : componentId, new Upload(fileName, title, hardwareRevision, comment), c.Request.Body, c.Actor(), ct);
                return TypedResults.Created($"/api/v1/machines/{machineId}/files", file);
            }).RequireAuthorization(Permissions.WriteFiles).WithMetadata(new Endpoints.RequestSize(EngineeringFiles.MaxBytes + 1))
            .WithSummary("Add a file").WithDescription("The request body is the file itself, up to 200 MB. A KiCad project is sent as a zip of its folder.");
        g.MapPost("/{fileId}/versions", async (string machineId, string fileId, string fileName, string comment, string? hardwareRevision, EngineeringFiles files, HttpContext c, CancellationToken ct) =>
                TypedResults.Ok(await files.AddVersionAsync(machineId, fileId, new Upload(fileName, null, hardwareRevision, comment), c.Request.Body, c.Actor(), ct)))
            .RequireAuthorization(Permissions.WriteFiles).WithMetadata(new Endpoints.RequestSize(EngineeringFiles.MaxBytes + 1))
            .WithSummary("Add a new version of a file").WithDescription("The request body is the file itself. Earlier versions stay available.");
        g.MapPatch("/{fileId}", async (string machineId, string fileId, FileChangeRequest r, EngineeringFiles files, HttpContext c, CancellationToken ct) =>
                TypedResults.Ok(await files.ChangeAsync(machineId, fileId, new FileChange(r.Title, r.ComponentId, r.PartLinks), c.Actor(), ct)))
            .RequireAuthorization(Permissions.WriteFiles).WithMetadata(new Endpoints.RequestSize(1024 * 1024))
            .WithSummary("Rename or move a file, or link the parts of a 3D model to components");
        g.MapDelete("/{fileId}", async (string machineId, string fileId, EngineeringFiles files, HttpContext c, CancellationToken ct) =>
            {
                await files.DeleteAsync(machineId, fileId, c.Actor(), ct);
                return TypedResults.NoContent();
            }).RequireAuthorization(Permissions.WriteFiles).WithSummary("Delete a file with all its versions");
        g.MapGet("/{fileId}/versions/{version:int}/content", async (string machineId, string fileId, int version, bool? download, EngineeringFiles files, HttpContext c, CancellationToken ct) =>
            {
                var (file, v) = files.Get(machineId, fileId, version);
                var type = Shown.GetValueOrDefault(Path.GetExtension(v.FileName), "application/octet-stream");
                if (download == true) await files.AuditDownloadAsync(file, v, c.Actor(), ct);
                Protect(c, scriptless: type != "application/pdf");
                return TypedResults.Stream(files.OpenContent(file, v), type, download == true ? v.FileName : null);
            }).RequireAuthorization(Permissions.ReadFiles).WithSummary("The original file").WithDescription("With download=true as an attachment, recorded in the audit log.");
        g.MapGet("/{fileId}/versions/{version:int}/preview/{part}", (string machineId, string fileId, int version, string part, EngineeringFiles files, HttpContext c) =>
            {
                var (file, v) = files.Get(machineId, fileId, version);
                var content = files.OpenPreview(file, v, part);
                Protect(c, scriptless: true);
                return TypedResults.Stream(content, Path.GetExtension(part) switch { ".svg" => "image/svg+xml", ".json" => "application/json", _ => "model/gltf-binary" });
            }).RequireAuthorization(Permissions.ReadFiles).WithSummary("Part of a KiCad preview").WithDescription("result.json lists the pictures, the 3D model, the parts list and the check results.");
    }

    /// <summary>Uploaded content comes from the application's own origin: it must never run as part of it.</summary>
    private static void Protect(HttpContext context, bool scriptless)
    {
        context.Response.Headers.CacheControl = "private, max-age=3600";   // a version never changes
        context.Response.Headers.XContentTypeOptions = "nosniff";
        if (scriptless) context.Response.Headers.ContentSecurityPolicy = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox";
    }
}
