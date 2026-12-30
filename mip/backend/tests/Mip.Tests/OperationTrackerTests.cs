using System.Text.Json.Nodes;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Time.Testing;
using Mip.Application.Audit;
using Mip.Application.Operations;
using Mip.Application.Twins;
using Mip.Domain;

namespace Mip.Tests;

public sealed class OperationTrackerTests : IAsyncLifetime
{
    private readonly FakeTimeProvider _time = new(DateTimeOffset.Parse("2026-01-01T00:00:00Z"));
    private readonly InMemoryStores _stores = new();
    private readonly OperationRegistry _registry = new();
    private readonly TwinStore _twins;
    private readonly OperationTracker _tracker;

    public OperationTrackerTests()
    {
        _twins = new TwinStore(_time);
        _tracker = new OperationTracker(_twins, _registry, _stores, new AuditLog(_stores, _time), _time, NullLogger<OperationTracker>.Instance);
        _twins.SetLink(TwinLinkState.Connected);
    }

    public async ValueTask InitializeAsync()
    {
        // As after a restart: the open operation comes from the store.
        await _stores.SaveAsync(new Operation
        {
            Id = "op", Kind = OperationKind.FirmwareUpdate, MachineId = "m", ComponentId = "c", RequestedBy = "engineer", RequestedAt = _time.GetUtcNow(), Reason = "x",
            Status = OperationStatus.AcceptedByTwin, UpdatedAt = _time.GetUtcNow(), Steps = [],
        }, default);
        await _tracker.StartAsync(default);
    }
    public async ValueTask DisposeAsync() { await _tracker.StopAsync(default); _tracker.Dispose(); }

    private long _revision;
    private void Load(Connectivity connectivity, ExecutionReport? report = null)
    {
        _twins.Load(new TwinEntity("m", ++_revision, new JsonObject { ["features"] = new JsonObject { ["agent"] = new JsonObject { ["reported"] = TestData.Json(new AgentState { Connected = true }) } } }));
        var features = new JsonObject { ["status"] = new JsonObject { ["reported"] = TestData.Json(new DeviceStatus { Connectivity = connectivity }) } };
        if (report is not null) features["execution"] = new JsonObject { ["reported"] = TestData.Json(report) };
        _twins.Load(new TwinEntity("m.c", ++_revision, new JsonObject { ["features"] = features }));
    }

    [Fact]
    public void A_silent_device_times_out_only_while_it_is_online()
    {
        Load(Connectivity.Offline);
        _time.Advance(OperationTracker.Timeout * 2);
        _tracker.Sweep();
        Assert.Equal(OperationStatus.AcceptedByTwin, _registry.Find("op")!.Status);
        Load(Connectivity.Online);
        _tracker.Sweep();
        Assert.Equal(OperationStatus.TimedOut, _registry.Find("op")!.Status);
    }

    [Fact]
    public async Task A_late_result_still_counts()
    {
        Load(Connectivity.Online);
        _time.Advance(OperationTracker.Timeout * 2);
        _tracker.Sweep();
        Load(Connectivity.Online, new ExecutionReport { OperationId = "op", Phase = ExecutionPhase.Succeeded, Progress = 100, Checksum = ChecksumResult.Matched });
        await ApiFixture.Until(async () => (await _stores.QueryAsync(new OperationQuery(), default)).Single() is { Status: OperationStatus.Succeeded, Checksum: ChecksumResult.Matched });
        Assert.Null(_registry.Find("op"));
    }
}
