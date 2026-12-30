using System.Text.Json.Nodes;
using Mip.Domain;

namespace Mip.Application.Operations;

public enum OperationKind { ConfigurationChange, FirmwareUpdate }

/// <summary>
/// How far a request really got. Only the device's own reports move an operation past <see cref="AcceptedByTwin"/>.
/// </summary>
public enum OperationStatus
{
    /// <summary>Stored by the application, not sent yet.</summary>
    Requested,
    /// <summary>The twin stored the desired state. The device has not confirmed anything.</summary>
    AcceptedByTwin,
    /// <summary>The device confirmed that it received the request.</summary>
    Acknowledged,
    /// <summary>The device reports that it is carrying it out.</summary>
    Executing,
    /// <summary>The device reported success.</summary>
    Succeeded,
    /// <summary>The device reported failure, or the twin refused the request.</summary>
    Failed,
    /// <summary>The outcome is unknown: no answer in time, from the device or the twin backend. A late report still counts.</summary>
    TimedOut,
}

public sealed record OperationStep(OperationStatus Status, DateTimeOffset At, string Source, string Message);

public sealed record Operation
{
    public required string Id { get; init; }
    public required OperationKind Kind { get; init; }
    public required string MachineId { get; init; }
    public required string ComponentId { get; init; }
    public required string RequestedBy { get; init; }
    public required DateTimeOffset RequestedAt { get; init; }
    public required string Reason { get; init; }
    public string? FromVersion { get; init; }
    public string? ToVersion { get; init; }
    public JsonObject? Before { get; init; }
    public JsonObject? Requested { get; init; }
    public required OperationStatus Status { get; init; }
    public ExecutionPhase? Phase { get; init; }
    public int Progress { get; init; }
    public ChecksumResult Checksum { get; init; }
    public required DateTimeOffset UpdatedAt { get; init; }
    public required IReadOnlyList<OperationStep> Steps { get; init; }

    public bool IsFinished => Status is OperationStatus.Succeeded or OperationStatus.Failed;
    public bool IsActive => !IsFinished && Status != OperationStatus.TimedOut;
}

public sealed record OperationQuery(string? MachineId = null, string? ComponentId = null, OperationKind? Kind = null, int Limit = 100);

public interface IOperationStore
{
    Task SaveAsync(Operation operation, CancellationToken ct);
    Task<IReadOnlyList<Operation>> QueryAsync(OperationQuery query, CancellationToken ct);
    /// <summary>Operations that are not finished (timed-out ones included: the device may still report).</summary>
    Task<IReadOnlyList<Operation>> LoadOpenAsync(CancellationToken ct);
}

/// <summary>Open operations in memory; the store has all of them.</summary>
public sealed class OperationRegistry
{
    private readonly Lock _gate = new();
    private readonly Dictionary<string, Operation> _open = [];

    public event Action<Operation>? Changed;

    public Operation? Find(string id) { lock (_gate) return _open.GetValueOrDefault(id); }

    public IReadOnlyList<Operation> Open { get { lock (_gate) return [.. _open.Values]; } }

    public IReadOnlyList<Operation> Active(string machineId, string componentId)
    {
        lock (_gate) return [.. _open.Values.Where(o => o.IsActive && o.MachineId == machineId && o.ComponentId == componentId).OrderBy(o => o.RequestedAt)];
    }

    /// <summary>Adds an operation unless the component has an active one: a device reports on one operation at a time.</summary>
    public bool TryStart(Operation operation)
    {
        lock (_gate)
        {
            if (_open.Values.Any(o => o.IsActive && o.MachineId == operation.MachineId && o.ComponentId == operation.ComponentId)) return false;
            _open[operation.Id] = operation;
        }
        Changed?.Invoke(operation);
        return true;
    }

    public void Restore(Operation operation) { lock (_gate) _open[operation.Id] = operation; }

    /// <summary>Atomically replaces an open operation; null when it is not open or the change has nothing to do.</summary>
    public Operation? Update(string id, Func<Operation, Operation?> change)
    {
        Operation? next;
        lock (_gate)
        {
            if (!_open.TryGetValue(id, out var current) || (next = change(current)) is null) return null;
            if (next.IsFinished) _open.Remove(id); else _open[id] = next;
        }
        Changed?.Invoke(next);
        return next;
    }
}
