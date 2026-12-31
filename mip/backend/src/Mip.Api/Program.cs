using System.Net;
using Microsoft.AspNetCore.HttpOverrides;
using Mip.Api;
using Mip.Application.Audit;
using Mip.Application.Files;
using Mip.Application.Machines;
using Mip.Application.Maintenance;
using Mip.Application.Operations;
using Mip.Application.Security;
using Mip.Application.Twins;
using Mip.Domain;
using Mip.Infrastructure;
using Mip.Infrastructure.Mongo;

// The container's health check: the image has no curl.
if (args is ["--healthcheck"])
{
    using var probe = new HttpClient { Timeout = TimeSpan.FromSeconds(4) };
    try { return (await probe.GetAsync("http://127.0.0.1:8080/health/live")).StatusCode == HttpStatusCode.OK ? 0 : 1; }
    catch (Exception e) when (e is HttpRequestException or TaskCanceledException) { return 1; }
}

var builder = WebApplication.CreateBuilder(args);
// Docker and Kubernetes secrets: one file per setting, for example Ditto__Reader__Password.
if (builder.Configuration["Mip:SecretsPath"] is { Length: > 0 } secrets && Directory.Exists(secrets)) builder.Configuration.AddKeyPerFile(secrets, optional: true);
builder.WebHost.ConfigureKestrel(k => { k.AddServerHeader = false; k.Limits.MaxRequestBodySize = 256 * 1024; });

var options = builder.Configuration.GetSection("Mip").Get<MipOptions>() ?? new MipOptions();
builder.Services.Configure<MipOptions>(builder.Configuration.GetSection("Mip"));
builder.Services.ConfigureHttpJsonOptions(o => MipJson.Create(o.SerializerOptions));
builder.Services.AddProblemDetails().AddExceptionHandler<ErrorHandler>();
builder.Services.AddOpenApi(o => o.AddDocumentTransformer((document, _, _) =>
{
    document.Info.Title = "Machine Intelligence Platform API";
    document.Info.Description = "Sign in with POST /api/v1/auth/login; the session is a cookie. Requests other than GET need the header X-MIP-Request (any value).";
    document.Servers = [];
    return Task.CompletedTask;
}));
builder.AddSessions(options);

builder.Services.AddSingleton(TimeProvider.System);
builder.Services.AddMongoStores(builder.Configuration).AddDittoTwins(builder.Configuration).AddEngineeringFiles(options.FilesPath, builder.Configuration);
builder.Services.AddSingleton(_ => FirmwareCatalog.Load(Path.Combine(options.DefinitionsPath, "firmware-catalog.json")));
builder.Services.AddSingleton<AuditLog>().AddSingleton<UserService>().AddSingleton<TwinStore>().AddSingleton<DefinitionService>()
    .AddSingleton<OperationRegistry>().AddSingleton<MachineQueries>().AddSingleton<WhatIfService>().AddSingleton<OperationService>().AddSingleton<SimulationService>().AddSingleton<EngineeringFiles>()
    .AddSingleton<ConditionHistory>().AddSingleton<MaintenanceService>().AddSingleton<LiveUpdates>();
builder.Services.AddHostedService<TwinSynchronizer>().AddHostedService<OperationTracker>().AddHostedService<FreshnessMonitor>().AddHostedService<PreviewWorker>().AddHostedService<ConditionRecorder>();

var app = builder.Build();
// The only client that reaches this service is the web server in front of it.
var forwarded = new ForwardedHeadersOptions { ForwardedHeaders = ForwardedHeaders.XForwardedFor | ForwardedHeaders.XForwardedProto, ForwardLimit = 1 };
forwarded.KnownIPNetworks.Clear();
forwarded.KnownProxies.Clear();
app.UseForwardedHeaders(forwarded);
app.UseExceptionHandler();
app.UseStatusCodePages();
app.UseRequestHeaderCheck();
// A change that has begun is finished even when the browser goes away: closing a tab must not leave a request half sent.
app.Use((context, next) =>
{
    if (!HttpMethods.IsGet(context.Request.Method)) context.RequestAborted = CancellationToken.None;
    return next(context);
});
app.UseRateLimiter();
app.UseAuthentication();
app.UseAuthorization();

app.MapGet("/health/live", () => "ok").AllowAnonymous().ExcludeFromDescription();
app.MapGet("/health/ready", async (IServiceProvider services, TwinStore store, CancellationToken ct) =>
{
    // The twin backend is reported but not required: the application still serves the last known state without it.
    if (services.GetService<MongoContext>() is { } db) await db.PingAsync(ct);
    return Results.Ok(new { status = "ready", twin = store.Link.State.ToString().ToLowerInvariant() });
}).AllowAnonymous().ExcludeFromDescription();
app.MapOpenApi().AllowAnonymous();
app.MapApi();

if (app.Services.GetService<MongoContext>() is { } mongo) await mongo.PrepareAsync(app.Lifetime.ApplicationStopping);
var users = app.Services.GetRequiredService<UserService>();
(string Name, Role Role, string? Password)[] initial =
[
    ("admin", Role.Administrator, options.Bootstrap.AdminPassword),
    .. options.SeedDemoUsers ? [("engineer", Role.Engineer, options.Bootstrap.EngineerPassword), ("operator", Role.Operator, options.Bootstrap.OperatorPassword), ("viewer", Role.Viewer, options.Bootstrap.ViewerPassword)]
        : Array.Empty<(string, Role, string?)>(),
];
foreach (var (name, role, password) in initial) if (!string.IsNullOrEmpty(password)) await users.EnsureAsync(name, role, password, default);
var machines = Path.Combine(options.DefinitionsPath, "machines");
await app.Services.GetRequiredService<DefinitionService>().InitializeAsync(Directory.Exists(machines) ? Directory.GetFiles(machines, "*.json").Order() : [], default);
await app.Services.GetRequiredService<EngineeringFiles>().InitializeAsync(Path.Combine(options.DefinitionsPath, "files"), default);
await app.Services.GetRequiredService<MaintenanceService>().InitializeAsync(options.EnableSimulation ? SimulatedPast.Load(Path.Combine(options.DefinitionsPath, "simulated-past.json")) : null, default);
await app.RunAsync();
return 0;

public partial class Program;
