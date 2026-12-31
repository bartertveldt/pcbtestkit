using System.ComponentModel;
using System.Net.ServerSentEvents;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.Http.HttpResults;
using Microsoft.Extensions.Options;
using Mip.Application;
using Mip.Application.Audit;
using Mip.Application.Machines;
using Mip.Application.Operations;
using Mip.Application.Security;
using Mip.Application.Twins;
using Mip.Domain;

namespace Mip.Api;

public sealed record LoginRequest(string UserName, string Password);
public sealed record SessionView(string UserName, Role Role, IReadOnlyList<string> Permissions);
public sealed record SystemView(string Version, TwinLink Twin, bool SimulationEnabled);
public sealed record ConfigurationRequest(Dictionary<string, JsonNode?> Values, string Reason);
public sealed record FirmwareUpdateRequest(string Version, string Reason);
public sealed record ReplacementRequest(string SerialNumber, string Reason);
public sealed record DefinitionRequest(JsonObject Definition, int BasedOnVersion, string Comment);
public sealed record ValidationResult(bool Valid, IReadOnlyList<ValidationIssue> Issues);
public sealed record SimulationRequest(string ComponentId, string Scenario);
public sealed record UserView(string Name, Role Role, bool Disabled, DateTimeOffset CreatedAt);
public sealed record NewUserRequest(string Name, Role Role, string Password);
public sealed record UserChangeRequest(Role? Role, bool? Disabled, string? Password);
public sealed record FirmwareOverview(string ComponentId, string Name, string HardwareRevision, FirmwareView Firmware, IReadOnlyList<Operation> ActiveOperations);

public static class Endpoints
{
    private const int MaxDefinitionBytes = 2 * 1024 * 1024;

    public static void MapApi(this WebApplication app)
    {
        var api = app.MapGroup("/api/v1");
        MapSession(api.MapGroup("").WithTags("Session"));
        MapMachines(api.MapGroup("/machines").WithTags("Machines").RequireAuthorization(Permissions.ReadMachines));
        MapDefinitions(api.MapGroup("/machines").WithTags("Definitions"));
        MapOperations(api.MapGroup("").WithTags("Operations"));
        if (app.Services.GetRequiredService<IOptions<MipOptions>>().Value.EnableSimulation) MapSimulation(api.MapGroup("").WithTags("Simulation"));
        FileEndpoints.Map(api.MapGroup("/machines/{machineId}/files").WithTags("Engineering files"));
        MaintenanceEndpoints.Map(api.MapGroup("").WithTags("Maintenance"));
        MapAdministration(api.MapGroup("").WithTags("Administration"));

        api.MapGet("/stream", (LiveUpdates live, UserService users, HttpContext context, CancellationToken ct) =>
                TypedResults.ServerSentEvents(StreamAsync(live, users, context, ct)))
            .RequireAuthorization(Permissions.ReadMachines).WithTags("Machines")
            .WithSummary("Live updates (Server-Sent Events)")
            .WithDescription("Event types: link (state of the twin backend), component (status and telemetry; structural = load the machine again), machine (load it again), files (the machine's engineering files changed), operation, heartbeat (every 10 s).");
    }

    private static async IAsyncEnumerable<SseItem<JsonNode>> StreamAsync(LiveUpdates live, UserService users, HttpContext context, [EnumeratorCancellation] CancellationToken ct)
    {
        await foreach (var update in live.SubscribeAsync(ct))
        {
            // The stream outlives the check made when it was opened: end it when the session is no longer valid.
            if (update is Heartbeat && !await Sessions.IsCurrentAsync(users, context.User, ct)) yield break;
            yield return new SseItem<JsonNode>(JsonSerializer.SerializeToNode(update, update.GetType(), MipJson.Options)!, update.Type);
        }
    }

    private static void MapSession(RouteGroupBuilder g)
    {
        g.MapPost("/auth/login", async Task<Results<Ok<SessionView>, ProblemHttpResult>> (LoginRequest request, UserService users, HttpContext context, CancellationToken ct) =>
            {
                var user = await users.AuthenticateAsync(request.UserName, request.Password, context.Connection.RemoteIpAddress?.ToString(), ct);
                if (user is null) return TypedResults.Problem("The user name or password is wrong, or the account is locked.", statusCode: 401, title: "Sign-in failed");
                await context.SignInAsync(Sessions.Principal(user));
                return TypedResults.Ok(Session(user));
            })
            .AllowAnonymous().RequireRateLimiting(Sessions.LoginLimit).WithSummary("Sign in; answers with a session cookie");
        g.MapPost("/auth/logout", async (HttpContext context) => { await context.SignOutAsync(); return TypedResults.NoContent(); }).WithSummary("Sign out");
        g.MapGet("/auth/session", async (HttpContext context, UserService users, CancellationToken ct) => TypedResults.Ok(Session((await users.FindAsync(context.User.Identity!.Name!, ct))!)))
            .WithSummary("The signed-in user and what they may do");
        g.MapGet("/system", (TwinStore store, IOptions<MipOptions> options) => TypedResults.Ok(new SystemView(
                typeof(Endpoints).Assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>()!.InformationalVersion.Split('+')[0], store.Link, options.Value.EnableSimulation)))
            .RequireAuthorization(Permissions.ReadMachines).WithSummary("Version and the state of the connection to the digital twin backend");
    }

    private static SessionView Session(User u) => new(u.Name, u.Role, Permissions.Of(u.Role));

    private static void MapMachines(RouteGroupBuilder g)
    {
        g.MapGet("", async (string? search, MachineQueries q, CancellationToken ct) => TypedResults.Ok(await q.ListAsync(search, ct))).WithSummary("Registered machines")
            .WithDescription("search matches ID, name, model, serial number and location; it uses the twin backend's search.");
        g.MapGet("/{machineId}", (string machineId, MachineQueries q) => TypedResults.Ok(q.GetMachine(machineId))).WithSummary("A machine with all its components and warnings");
        g.MapGet("/{machineId}/components/{componentId}", (string machineId, string componentId, MachineQueries q) => TypedResults.Ok(q.GetComponent(machineId, componentId)))
            .WithSummary("One component: registered data, reported state, requested state");
        g.MapGet("/{machineId}/components/{componentId}/diagnostics", (string machineId, string componentId, MachineQueries q) => TypedResults.Ok(q.Diagnose(machineId, componentId)))
            .WithSummary("Diagnostic checks of a component");
        g.MapGet("/{machineId}/components/{componentId}/telemetry", (string machineId, string componentId, double? minutes, DefinitionService definitions, TwinStore store) =>
            {
                definitions.GetComponent(machineId, componentId);
                return TypedResults.Ok(store.History(DeviceId.For(machineId, componentId), TimeSpan.FromMinutes(Math.Clamp(minutes ?? 5, 0.1, 15))));
            }).WithSummary("Recent telemetry per signal").WithDescription("Up to 15 minutes, kept in memory. For weeks, see the component's condition.");
        g.MapGet("/{machineId}/capabilities", (string machineId, MachineQueries q) => TypedResults.Ok(q.GetCapabilities(machineId)))
            .WithSummary("What the machine can do, per layer: hardware, firmware, configured, operational");
        g.MapGet("/{machineId}/criticality", (string machineId, WhatIfService w) => TypedResults.Ok(w.Rank(machineId)))
            .WithSummary("What stops when each component fails").WithDescription("Starts from a machine without problems, with its current firmware and configuration.");
        g.MapPost("/{machineId}/what-if", (string machineId, WhatIfRequest request, WhatIfService w) => TypedResults.Ok(w.Calculate(machineId, request)))
            .WithSummary("What the machine could do under assumptions").WithDescription("Only calculates: nothing is sent to the machine or stored. Components fail, warn or work, run other firmware or have other settings.");
        g.MapGet("/{machineId}/firmware", (string machineId, MachineQueries q) => TypedResults.Ok(q.GetMachine(machineId).Components
            .Select(c => new FirmwareOverview(c.Id, c.Name, c.Identity?.HardwareRevision ?? c.RegisteredHardwareRevision, c.Firmware, [.. c.ActiveOperations.Where(o => o.Kind == OperationKind.FirmwareUpdate)]))))
            .WithSummary("Running and available firmware of every component");
    }

    private static void MapDefinitions(RouteGroupBuilder g)
    {
        g.MapGet("/{machineId}/definition", (string machineId, DefinitionService d) => TypedResults.Ok(d.Get(machineId))).RequireAuthorization(Permissions.ReadDefinition)
            .WithSummary("The current definition with its version");
        g.MapGet("/{machineId}/definition/export", async (string machineId, DefinitionService d, AuditLog audit, HttpContext context, CancellationToken ct) =>
            {
                var version = d.Get(machineId);
                await audit.WriteAsync(context.Actor(), "definition.export", AuditOutcome.Succeeded, $"Exported version {version.Version} of the definition.", machineId, ct: ct);
                return TypedResults.File(JsonSerializer.SerializeToUtf8Bytes(version.Definition, MipJson.Strict), "application/json", $"{machineId}-v{version.Version}.json");
            }).RequireAuthorization(Permissions.ReadDefinition).WithSummary("Download the definition as a JSON file");
        g.MapGet("/{machineId}/definition/versions", async (string machineId, DefinitionService d, CancellationToken ct) => TypedResults.Ok(await d.HistoryAsync(machineId, ct)))
            .RequireAuthorization(Permissions.ReadDefinition).WithSummary("Earlier versions");
        g.MapPost("/definition/validate", (JsonObject definition) =>
            {
                var issues = DefinitionValidator.Read(definition.ToJsonString()).Issues;
                return TypedResults.Ok(new ValidationResult(issues.Count == 0, issues));
            }).RequireAuthorization(Permissions.WriteDefinition).WithSummary("Check a definition without saving it").WithMetadata(new RequestSize(MaxDefinitionBytes));
        g.MapPost("", async (DefinitionRequest request, DefinitionService d, HttpContext context, CancellationToken ct) =>
            {
                var saved = await d.SaveAsync(Read(request), 0, request.Comment, context.Actor(), ct);
                return TypedResults.Created($"/api/v1/machines/{saved.Definition.Id}", saved);
            }).RequireAuthorization(Permissions.WriteDefinition).WithSummary("Register a machine").WithMetadata(new RequestSize(MaxDefinitionBytes));
        g.MapPut("/{machineId}/definition", async (string machineId, DefinitionRequest request, DefinitionService d, HttpContext context, CancellationToken ct) =>
            {
                d.Get(machineId);
                var definition = Read(request);
                if (definition.Id != machineId) throw new Application.ValidationProblem("$.id", "The ID of a machine cannot change.");
                if (request.BasedOnVersion < 1) throw new Application.ValidationProblem("basedOnVersion", "Name the version your change is based on.");
                return TypedResults.Ok(await d.SaveAsync(definition, request.BasedOnVersion, request.Comment, context.Actor(), ct));
            }).RequireAuthorization(Permissions.WriteDefinition).WithSummary("Save a new version of the definition").WithMetadata(new RequestSize(MaxDefinitionBytes));

        static MachineDefinition Read(DefinitionRequest request)
        {
            if (string.IsNullOrWhiteSpace(request.Comment) || request.Comment.Length > 500) throw new Application.ValidationProblem("comment", "Describe the change in at most 500 characters.");
            var (definition, issues) = DefinitionValidator.Read(request.Definition.ToJsonString());
            return definition is not null && issues.Count == 0 ? definition : throw new Application.ValidationProblem(issues);
        }
    }

    private static void MapOperations(RouteGroupBuilder g)
    {
        g.MapPut("/machines/{machineId}/components/{componentId}/configuration",
                async (string machineId, string componentId, ConfigurationRequest r, OperationService o, HttpContext c, CancellationToken ct) =>
                    Accepted(await o.ChangeConfigurationAsync(machineId, componentId, r.Values, r.Reason, c.Actor(), ct)))
            .RequireAuthorization(Permissions.WriteConfiguration).WithSummary("Request a configuration change")
            .WithDescription("202 means that the digital twin stored the request. Follow the operation to see what the device did.");
        g.MapPost("/machines/{machineId}/components/{componentId}/firmware-updates",
                async (string machineId, string componentId, FirmwareUpdateRequest r, OperationService o, HttpContext c, CancellationToken ct) =>
                    Accepted(await o.UpdateFirmwareAsync(machineId, componentId, r.Version, r.Reason, c.Actor(), ct)))
            .RequireAuthorization(Permissions.UpdateFirmware).WithSummary("Request a (simulated) firmware update");
        g.MapPost("/machines/{machineId}/components/{componentId}/replacement",
                async (string machineId, string componentId, ReplacementRequest r, OperationService o, HttpContext c, CancellationToken ct) =>
                    TypedResults.Ok(await o.ConfirmReplacementAsync(machineId, componentId, r.SerialNumber, r.Reason, c.Actor(), ct)))
            .RequireAuthorization(Permissions.ReplaceComponents).WithSummary("Register the hardware a replaced component reports");
        g.MapGet("/operations", async (string? machineId, string? componentId, [Description("configuration-change or firmware-update")] string? kind, int? limit, OperationService o, CancellationToken ct) =>
                TypedResults.Ok(await o.QueryAsync(new OperationQuery(machineId, componentId, ParseKind(kind), limit ?? 100), ct)))
            .RequireAuthorization(Permissions.ReadMachines).WithSummary("Operations and update history, newest first");
        g.MapGet("/firmware/releases", (FirmwareCatalog catalog) => TypedResults.Ok(catalog.Releases)).RequireAuthorization(Permissions.ReadMachines).WithSummary("The firmware catalogue");

        // Query values are bound without the JSON naming, so 'firmware-update' has to be read here.
        static OperationKind? ParseKind(string? kind) => kind switch
        {
            null or "" => null,
            "configuration-change" => OperationKind.ConfigurationChange,
            "firmware-update" => OperationKind.FirmwareUpdate,
            _ => throw new Application.ValidationProblem("kind", "Use configuration-change or firmware-update."),
        };

        static Accepted<Operation> Accepted(Operation o) => TypedResults.Accepted($"/api/v1/operations?machineId={o.MachineId}&componentId={o.ComponentId}", o);
    }

    private static void MapSimulation(RouteGroupBuilder g)
    {
        g.MapGet("/simulation/scenarios", () => TypedResults.Ok(SimulationService.Scenarios)).RequireAuthorization(Permissions.RunSimulation).WithSummary("Available scenarios");
        g.MapPost("/machines/{machineId}/simulation", async (string machineId, SimulationRequest r, SimulationService s, HttpContext c, CancellationToken ct) =>
        {
            await s.RunAsync(machineId, r.ComponentId, r.Scenario, c.Actor(), ct);
            return TypedResults.Accepted((string?)null);
        }).RequireAuthorization(Permissions.RunSimulation).WithSummary("Run a scenario on a simulated component");
    }

    private static void MapAdministration(RouteGroupBuilder g)
    {
        g.MapGet("/audit", async (string? machineId, string? componentId, string? actor, string? action, DateTimeOffset? before, int? limit, AuditLog audit, CancellationToken ct) =>
                TypedResults.Ok(await audit.QueryAsync(new AuditQuery(machineId, componentId, actor, action, before, limit ?? 100), ct)))
            .RequireAuthorization(Permissions.ReadAudit).WithSummary("Audit log, newest first");
        g.MapGet("/users", async (UserService users, CancellationToken ct) => TypedResults.Ok((await users.ListAsync(ct)).Select(View))).RequireAuthorization(Permissions.ManageUsers).WithSummary("Users");
        g.MapPost("/users", async (NewUserRequest r, UserService users, HttpContext c, CancellationToken ct) =>
                TypedResults.Created((string?)null, View(await users.CreateAsync(r.Name, r.Role, r.Password, c.Actor(), ct)))).RequireAuthorization(Permissions.ManageUsers).WithSummary("Create a user");
        g.MapPatch("/users/{name}", async (string name, UserChangeRequest r, UserService users, HttpContext c, CancellationToken ct) =>
                TypedResults.Ok(View(await users.ChangeAsync(name, r.Role, r.Disabled, r.Password, c.Actor(), ct)))).RequireAuthorization(Permissions.ManageUsers)
            .WithSummary("Change a user's role, state or password").WithDescription("Ends the user's sessions.");

        static UserView View(User u) => new(u.Name, u.Role, u.Disabled, u.CreatedAt);
    }

    internal sealed record RequestSize(long Bytes) : Microsoft.AspNetCore.Http.Metadata.IRequestSizeLimitMetadata
    {
        public long? MaxRequestBodySize => Bytes;
    }
}
