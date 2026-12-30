using System.Text.Json.Nodes;

namespace Mip.Application.Audit;

public enum AuditOutcome { Succeeded, Rejected, Failed }

public sealed record AuditEntry
{
    public required string Id { get; init; }
    public required DateTimeOffset At { get; init; }
    /// <summary>User name, "device:…" for outcomes reported by a device, or "system".</summary>
    public required string Actor { get; init; }
    public required string Action { get; init; }
    public required AuditOutcome Outcome { get; init; }
    public string? MachineId { get; init; }
    public string? ComponentId { get; init; }
    public required string Summary { get; init; }
    public JsonObject? Details { get; init; }
    public string? Address { get; init; }
}

public sealed record AuditQuery(string? MachineId = null, string? ComponentId = null, string? Actor = null, string? Action = null,
    DateTimeOffset? Before = null, int Limit = 100);

/// <summary>Append-only: there is deliberately no way to change or remove an entry.</summary>
public interface IAuditStore
{
    Task AppendAsync(AuditEntry entry, CancellationToken ct);
    Task<IReadOnlyList<AuditEntry>> QueryAsync(AuditQuery query, CancellationToken ct);
}

/// <summary>Who is acting, taken from the authenticated request.</summary>
public sealed record Actor(string Name, string? Address)
{
    public static readonly Actor System = new("system", null);
}

public sealed class AuditLog(IAuditStore store, TimeProvider time)
{
    /// <summary>Throws when the entry cannot be stored; callers write it before they act, so nothing happens unaudited.</summary>
    public Task WriteAsync(Actor actor, string action, AuditOutcome outcome, string summary, string? machineId = null, string? componentId = null,
        JsonObject? details = null, CancellationToken ct = default) =>
        store.AppendAsync(new AuditEntry
        {
            Id = Guid.CreateVersion7().ToString("N"), At = time.GetUtcNow(), Actor = actor.Name, Address = actor.Address, Action = action, Outcome = outcome,
            Summary = summary, MachineId = machineId, ComponentId = componentId, Details = details,
        }, ct);

    public Task<IReadOnlyList<AuditEntry>> QueryAsync(AuditQuery query, CancellationToken ct) => store.QueryAsync(query, ct);
}
