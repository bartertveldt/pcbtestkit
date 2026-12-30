using System.Text.Json.Nodes;

namespace Mip.Application.Twins;

/// <summary>
/// The digital twin infrastructure as the application sees it. Nothing here is specific to Eclipse Ditto: device state is
/// neutral JSON of the form { "registry": {...}, "features": { name: { "reported": {...}, "desired": {...} } } }.
/// Another twin backend is another implementation of these two interfaces.
/// </summary>
public interface ITwinRepository
{
    Task<IReadOnlyList<TwinEntity>> GetAsync(IReadOnlyCollection<string> deviceIds, CancellationToken ct);
    /// <summary>The IDs of every device the twin backend knows.</summary>
    Task<IReadOnlyList<string>> ListDeviceIdsAsync(CancellationToken ct);
    /// <summary>Machine IDs whose name, model, serial number, location or ID contains the text.</summary>
    Task<IReadOnlyList<string>> SearchMachinesAsync(string text, CancellationToken ct);
    /// <summary>Creates or updates the given registry entries of a machine, and its access policy (also when there are no entries).</summary>
    Task ProvisionAsync(string machineId, IReadOnlyList<RegistryEntry> entries, CancellationToken ct);
    Task RemoveAsync(IReadOnlyCollection<string> deviceIds, CancellationToken ct);
    /// <summary>
    /// Merges into a feature's desired state. Success means that the twin stored the request, not that a device did anything.
    /// </summary>
    Task MergeDesiredAsync(string deviceId, string feature, JsonObject desired, CancellationToken ct);
    /// <summary>Sends a one-way message to a device (used for simulation scenarios only).</summary>
    Task SendMessageAsync(string deviceId, string subject, JsonNode payload, CancellationToken ct);
}

public interface ITwinEventSource
{
    /// <summary>
    /// Opens a stream of changes and yields until it breaks. The first item is <see cref="TwinStreamOpened"/>: changes after
    /// that point are not missed, so a full load started then is complete.
    /// </summary>
    IAsyncEnumerable<TwinStreamItem> ReadAsync(CancellationToken ct);
}

public abstract record TwinStreamItem;
public sealed record TwinStreamOpened : TwinStreamItem;
/// <param name="Path">Neutral path, for example ["features", "status", "reported"].</param>
public sealed record TwinEvent(string DeviceId, long Revision, TwinAction Action, IReadOnlyList<string> Path, JsonNode? Value) : TwinStreamItem;
public enum TwinAction { Created, Modified, Merged, Deleted }

public sealed record TwinEntity(string DeviceId, long Revision, JsonObject State);
public sealed record RegistryEntry(string DeviceId, JsonObject Registry);

/// <summary>The twin backend cannot be reached or is not ready; trying again later may work.</summary>
public sealed class TwinUnavailableException(string message, Exception? inner = null) : Exception(message, inner);

/// <summary>The twin backend answered and refused.</summary>
public sealed class TwinRejectedException(int status, string message) : Exception(message)
{
    public int Status { get; } = status;
}

/// <summary>Last known twin states, so that a restart without the twin backend still shows them (marked as stale).</summary>
public interface ISnapshotStore
{
    Task<IReadOnlyList<TwinSnapshot>> LoadAsync(CancellationToken ct);
    Task SaveAsync(IReadOnlyCollection<TwinSnapshot> snapshots, CancellationToken ct);
    Task RemoveAsync(IReadOnlyCollection<string> deviceIds, CancellationToken ct);
}

public sealed record TwinSnapshot(string DeviceId, long Revision, string StateJson, DateTimeOffset? LastReportAt);
