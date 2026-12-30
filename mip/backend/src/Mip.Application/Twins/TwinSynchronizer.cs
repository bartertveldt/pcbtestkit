using System.Text.Json.Nodes;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using Mip.Application.Machines;

namespace Mip.Application.Twins;

/// <summary>
/// Keeps <see cref="TwinStore"/> equal to the twin backend: opens the event stream, loads everything, then follows events.
/// When the stream breaks it reconnects with growing pauses and loads again; a gap in a device's revisions reloads the device.
/// </summary>
public sealed partial class TwinSynchronizer(ITwinEventSource events, ITwinRepository repository, TwinStore store, DefinitionService definitions,
    ISnapshotStore snapshots, TimeProvider time, ILogger<TwinSynchronizer> logger) : BackgroundService
{
    private static readonly TimeSpan MaxPause = TimeSpan.FromSeconds(10);

    public override async Task StartAsync(CancellationToken cancellationToken)
    {
        foreach (var s in await snapshots.LoadAsync(cancellationToken))
            if (JsonNode.Parse(s.StateJson) is JsonObject state) store.Load(new TwinEntity(s.DeviceId, s.Revision, state), s.LastReportAt, persisted: true);
        await base.StartAsync(cancellationToken);
    }

    protected override async Task ExecuteAsync(CancellationToken stoppingToken) =>
        await Task.WhenAll(FollowAsync(stoppingToken), PersistAsync(stoppingToken));

    private async Task FollowAsync(CancellationToken ct)
    {
        var failures = 0;
        while (!ct.IsCancellationRequested)
        {
            string problem;
            try
            {
                await foreach (var item in events.ReadAsync(ct))
                {
                    if (item is TwinStreamOpened)
                    {
                        await definitions.ProvisionAllAsync(ct);
                        await LoadAllAsync(ct);
                        failures = 0;
                        store.SetLink(TwinLinkState.Connected);
                        LogConnected(store.DeviceIds.Count);
                    }
                    else if (item is TwinEvent e && !store.TryApply(e)) await ReloadAsync(e.DeviceId, ct);
                }
                problem = "The twin backend closed the event stream.";
            }
            catch (OperationCanceledException) when (ct.IsCancellationRequested) { return; }
            catch (Exception e)
            {
                problem = e is TwinUnavailableException or TwinRejectedException ? e.Message : "Unexpected error while following the twin backend.";
                LogFailure(e, e.Message);
            }
            store.SetLink(TwinLinkState.Disconnected, problem);
            failures++;
            var pause = TimeSpan.FromSeconds(Math.Min(MaxPause.TotalSeconds, Math.Pow(2, Math.Min(failures - 1, 5))) * (0.75 + Random.Shared.NextDouble() * 0.5));
            await Task.Delay(pause, time, ct).ConfigureAwait(ConfigureAwaitOptions.SuppressThrowing);
        }
    }

    private async Task LoadAllAsync(CancellationToken ct)
    {
        // The search index lags behind, so devices from the definitions are asked for by ID as well.
        var known = definitions.DeviceIds.ToHashSet();
        known.UnionWith(await repository.ListDeviceIdsAsync(ct));
        var loaded = await repository.GetAsync(known, ct);
        foreach (var entity in loaded) store.Load(entity);
        var gone = store.DeviceIds.Except(loaded.Select(l => l.DeviceId)).ToList();
        if (gone.Count == 0) return;
        foreach (var id in gone) store.Remove(id);
        await snapshots.RemoveAsync(gone, ct);
    }

    private async Task ReloadAsync(string deviceId, CancellationToken ct)
    {
        LogGap(deviceId);
        foreach (var entity in await repository.GetAsync([deviceId], ct)) store.Load(entity);
    }

    private async Task PersistAsync(CancellationToken ct)
    {
        while (!ct.IsCancellationRequested)
        {
            await Task.Delay(TimeSpan.FromSeconds(10), time, ct).ConfigureAwait(ConfigureAwaitOptions.SuppressThrowing);
            var dirty = store.TakeDirty();
            if (dirty.Count == 0) continue;
            try { await snapshots.SaveAsync(dirty, CancellationToken.None); }
            catch (Exception e)
            {
                store.MarkDirty(dirty.Select(d => d.DeviceId));
                LogPersistFailure(e);
            }
        }
    }

    [LoggerMessage(LogLevel.Information, "Following the twin backend; {Count} devices loaded")]
    private partial void LogConnected(int count);
    [LoggerMessage(LogLevel.Warning, "Lost the twin backend: {Problem}")]
    private partial void LogFailure(Exception e, string problem);
    [LoggerMessage(LogLevel.Information, "Reloading {DeviceId}: it is new, or events are missing")]
    private partial void LogGap(string deviceId);
    [LoggerMessage(LogLevel.Error, "Could not persist the last known states; trying again")]
    private partial void LogPersistFailure(Exception e);
}
