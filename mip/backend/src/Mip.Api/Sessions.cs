using System.Security.Claims;
using System.Threading.RateLimiting;
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.Authentication.Cookies;
using Microsoft.AspNetCore.DataProtection;
using Microsoft.AspNetCore.RateLimiting;
using Mip.Application.Audit;
using Mip.Application.Security;

namespace Mip.Api;

/// <summary>
/// Cookie sessions: the browser keeps the credential out of JavaScript's reach, and EventSource sends it by itself.
/// Another sign-in method (OpenID Connect, client certificates) only has to issue the same claims.
/// </summary>
public static class Sessions
{
    public const string RequestHeader = "X-MIP-Request";
    public const string LoginLimit = "login";
    private const string StampClaim = "mip:stamp", PermissionClaim = "mip:permission";

    public static void AddSessions(this WebApplicationBuilder builder, MipOptions options)
    {
        var protection = builder.Services.AddDataProtection().SetApplicationName("mip");
        if (!string.IsNullOrEmpty(options.DataProtectionPath)) protection.PersistKeysToFileSystem(new DirectoryInfo(options.DataProtectionPath));

        builder.Services.AddAuthentication(CookieAuthenticationDefaults.AuthenticationScheme).AddCookie(o =>
        {
            o.Cookie.Name = "__Host-mip";
            o.Cookie.HttpOnly = true;
            o.Cookie.SecurePolicy = CookieSecurePolicy.Always;
            o.Cookie.SameSite = SameSiteMode.Strict;
            o.Cookie.Path = "/";
            o.ExpireTimeSpan = TimeSpan.FromHours(options.SessionHours);
            o.SlidingExpiration = true;
            // An API answers with a status, not with a redirect to a page.
            o.Events.OnRedirectToLogin = c => { c.Response.StatusCode = StatusCodes.Status401Unauthorized; return Task.CompletedTask; };
            o.Events.OnRedirectToAccessDenied = c => { c.Response.StatusCode = StatusCodes.Status403Forbidden; return Task.CompletedTask; };
            o.Events.OnValidatePrincipal = async c =>
            {
                // Every request: a disabled user or a changed role or password ends the session at once.
                var users = c.HttpContext.RequestServices.GetRequiredService<UserService>();
                if (!await IsCurrentAsync(users, c.Principal, c.HttpContext.RequestAborted)) { c.RejectPrincipal(); await c.HttpContext.SignOutAsync(); }
            };
        });
        var authorization = builder.Services.AddAuthorizationBuilder();
        foreach (var permission in Permissions.All) authorization.AddPolicy(permission, p => p.RequireAuthenticatedUser().RequireClaim(PermissionClaim, permission));
        authorization.SetFallbackPolicy(new Microsoft.AspNetCore.Authorization.AuthorizationPolicyBuilder().RequireAuthenticatedUser().Build());

        builder.Services.AddRateLimiter(o =>
        {
            o.RejectionStatusCode = StatusCodes.Status429TooManyRequests;
            o.AddPolicy(LoginLimit, c => RateLimitPartition.GetFixedWindowLimiter(c.Connection.RemoteIpAddress?.ToString() ?? "",
                _ => new FixedWindowRateLimiterOptions { PermitLimit = 20, Window = TimeSpan.FromMinutes(1) }));
        });
    }

    public static async Task<bool> IsCurrentAsync(UserService users, ClaimsPrincipal? principal, CancellationToken ct) =>
        principal?.Identity?.Name is { } name && await users.FindAsync(name, ct) is { Disabled: false } user && user.SecurityStamp == principal.FindFirstValue(StampClaim);

    public static ClaimsPrincipal Principal(User user) => new(new ClaimsIdentity(
        [new Claim(ClaimTypes.Name, user.Name), new Claim(ClaimTypes.Role, user.Role.ToString()), new Claim(StampClaim, user.SecurityStamp),
            .. Permissions.Of(user.Role).Select(p => new Claim(PermissionClaim, p))], CookieAuthenticationDefaults.AuthenticationScheme));

    public static Actor Actor(this HttpContext context) => new(context.User.Identity!.Name!, context.Connection.RemoteIpAddress?.ToString());

    /// <summary>
    /// Second line of defence against cross-site requests, next to SameSite=Strict: changes need a header that a page of
    /// another origin can only send after a CORS preflight, which this API never grants.
    /// </summary>
    public static void UseRequestHeaderCheck(this WebApplication app) => app.Use(async (context, next) =>
    {
        if (context.Request.Path.StartsWithSegments("/api") && !HttpMethods.IsGet(context.Request.Method) && !HttpMethods.IsHead(context.Request.Method)
            && !context.Request.Headers.ContainsKey(RequestHeader))
        {
            await Results.Problem($"Requests that change something need the header {RequestHeader}.", statusCode: StatusCodes.Status400BadRequest).ExecuteAsync(context);
            return;
        }
        await next();
    });
}
