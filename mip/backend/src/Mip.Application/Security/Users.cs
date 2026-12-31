using System.Text.RegularExpressions;
using Microsoft.AspNetCore.Identity;
using Mip.Application.Audit;

namespace Mip.Application.Security;

public enum Role { Viewer, Operator, Engineer, Administrator }

public static class Permissions
{
    public const string ReadMachines = "machines.read";
    public const string ReadDefinition = "definition.read";
    public const string WriteDefinition = "definition.write";
    public const string WriteConfiguration = "configuration.write";
    public const string UpdateFirmware = "firmware.update";
    public const string ReplaceComponents = "components.replace";
    /// <summary>Saying that work on a machine was done. It changes forecasts, not the machine.</summary>
    public const string RecordMaintenance = "maintenance.record";
    public const string RunSimulation = "simulation.run";
    /// <summary>CAD models, schematics and boards: often confidential, so not for every viewer.</summary>
    public const string ReadFiles = "files.read";
    public const string WriteFiles = "files.write";
    public const string ReadAudit = "audit.read";
    public const string ManageUsers = "users.manage";

    public static readonly IReadOnlyList<string> All =
        [ReadMachines, ReadDefinition, WriteDefinition, WriteConfiguration, UpdateFirmware, ReplaceComponents, RecordMaintenance, RunSimulation, ReadFiles, WriteFiles, ReadAudit, ManageUsers];

    public static IReadOnlyList<string> Of(Role role) => role switch
    {
        Role.Viewer => [ReadMachines],
        Role.Operator => [ReadMachines, RecordMaintenance, RunSimulation, ReadFiles],
        Role.Engineer => [ReadMachines, ReadDefinition, WriteDefinition, WriteConfiguration, UpdateFirmware, ReplaceComponents, RecordMaintenance, RunSimulation, ReadFiles, WriteFiles, ReadAudit],
        Role.Administrator => All,
        _ => [],
    };
}

public sealed record User
{
    public required string Name { get; init; }
    public required Role Role { get; init; }
    public required string PasswordHash { get; init; }
    public bool Disabled { get; init; }
    /// <summary>Changes with the password, role and state; sessions that carry an older one end.</summary>
    public required string SecurityStamp { get; init; }
    public int FailedAttempts { get; init; }
    public DateTimeOffset? LockedUntil { get; init; }
    public required DateTimeOffset CreatedAt { get; init; }
}

public interface IUserStore
{
    Task<User?> FindAsync(string name, CancellationToken ct);
    Task<IReadOnlyList<User>> ListAsync(CancellationToken ct);
    Task<bool> TryAddAsync(User user, CancellationToken ct);
    Task UpdateAsync(User user, CancellationToken ct);
}

public sealed partial class UserService(IUserStore store, AuditLog audit, TimeProvider time)
{
    public const int MinimumPasswordLength = 12;
    private const int AttemptsBeforeLock = 5;
    private static readonly TimeSpan LockDuration = TimeSpan.FromMinutes(5);
    private static readonly PasswordHasher<string> Hasher = new();
    // Verified for unknown users, so that the answer takes as long as for known ones.
    private static readonly string DummyHash = Hasher.HashPassword("", Guid.NewGuid().ToString());

    [GeneratedRegex("^[a-z0-9][a-z0-9._-]{1,63}$")]
    private static partial Regex NamePattern();

    public async Task<User?> AuthenticateAsync(string name, string password, string? address, CancellationToken ct)
    {
        name = name.Trim().ToLowerInvariant();
        var user = NamePattern().IsMatch(name) ? await store.FindAsync(name, ct) : null;
        var result = Hasher.VerifyHashedPassword(name, user?.PasswordHash ?? DummyHash, password);
        var now = time.GetUtcNow();
        var locked = user?.LockedUntil > now;
        if (user is null || user.Disabled || locked || result == PasswordVerificationResult.Failed)
        {
            await audit.WriteAsync(new Actor(user?.Name ?? "unknown", address), "session.login", AuditOutcome.Rejected,
                user is null ? "Sign-in with an unknown user name." : user.Disabled ? "Sign-in to a disabled account." : locked ? "Sign-in to a locked account." : "Wrong password.", ct: ct);
            if (user is { Disabled: false } && !locked)
            {
                var attempts = user.FailedAttempts + 1;
                await store.UpdateAsync(user with { FailedAttempts = attempts % AttemptsBeforeLock, LockedUntil = attempts >= AttemptsBeforeLock ? now + LockDuration : null }, ct);
            }
            return null;
        }
        if (user.FailedAttempts > 0 || user.LockedUntil is not null || result == PasswordVerificationResult.SuccessRehashNeeded)
            await store.UpdateAsync(user = user with
            {
                FailedAttempts = 0, LockedUntil = null,
                PasswordHash = result == PasswordVerificationResult.SuccessRehashNeeded ? Hasher.HashPassword(name, password) : user.PasswordHash,
            }, ct);
        await audit.WriteAsync(new Actor(user.Name, address), "session.login", AuditOutcome.Succeeded, "Signed in.", ct: ct);
        return user;
    }

    public Task<User?> FindAsync(string name, CancellationToken ct) => store.FindAsync(name, ct);
    public Task<IReadOnlyList<User>> ListAsync(CancellationToken ct) => store.ListAsync(ct);

    public async Task<User> CreateAsync(string name, Role role, string password, Actor actor, CancellationToken ct)
    {
        if (!NamePattern().IsMatch(name)) throw new ValidationProblem("name", "2 to 64 lower-case letters, digits, dots, dashes or underscores.");
        CheckPassword(password);
        var user = New(name, role, password);
        if (await store.FindAsync(name, ct) is not null) throw new ConflictProblem($"User '{name}' already exists.");
        await audit.WriteAsync(actor, "user.create", AuditOutcome.Succeeded, $"Created user '{name}' with role {role}.", ct: ct);
        return await store.TryAddAsync(user, ct) ? user : throw new ConflictProblem($"User '{name}' already exists.");
    }

    public async Task<User> ChangeAsync(string name, Role? role, bool? disabled, string? password, Actor actor, CancellationToken ct)
    {
        var user = await store.FindAsync(name, ct) ?? throw new NotFoundProblem($"User '{name}'");
        if (password is not null) CheckPassword(password);
        // An administrator who locks out themselves could leave the system without one.
        if (actor.Name == name && (disabled == true || (role is { } r && r != user.Role))) throw new ConflictProblem("You cannot disable yourself or change your own role.");
        var changed = user with
        {
            Role = role ?? user.Role, Disabled = disabled ?? user.Disabled, PasswordHash = password is null ? user.PasswordHash : Hasher.HashPassword(name, password),
            SecurityStamp = Guid.NewGuid().ToString("N"), FailedAttempts = 0, LockedUntil = null,
        };
        var what = new List<string>();
        if (changed.Role != user.Role) what.Add($"role {user.Role} to {changed.Role}");
        if (changed.Disabled != user.Disabled) what.Add(changed.Disabled ? "disabled" : "enabled");
        if (password is not null) what.Add("password");
        if (what.Count == 0) return user;
        await audit.WriteAsync(actor, "user.change", AuditOutcome.Succeeded, $"Changed user '{name}': {string.Join(", ", what)}.", ct: ct);
        await store.UpdateAsync(changed, ct);
        return changed;
    }

    /// <summary>Creates a user at start-up when it does not exist. An existing user, and its password, is never touched.</summary>
    public async Task EnsureAsync(string name, Role role, string password, CancellationToken ct)
    {
        if (await store.FindAsync(name, ct) is not null) return;
        await audit.WriteAsync(Actor.System, "user.create", AuditOutcome.Succeeded, $"Created user '{name}' with role {role} at start-up.", ct: ct);
        await store.TryAddAsync(New(name, role, password), ct);
    }

    private User New(string name, Role role, string password) => new()
    {
        Name = name, Role = role, PasswordHash = Hasher.HashPassword(name, password), SecurityStamp = Guid.NewGuid().ToString("N"), CreatedAt = time.GetUtcNow(),
    };

    private static void CheckPassword(string password)
    {
        if (password.Length is < MinimumPasswordLength or > 256) throw new ValidationProblem("password", $"Between {MinimumPasswordLength} and 256 characters.");
    }
}
