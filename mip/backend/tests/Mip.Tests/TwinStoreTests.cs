using System.Text.Json.Nodes;
using Microsoft.Extensions.Time.Testing;
using Mip.Application.Twins;
using Mip.Domain;

namespace Mip.Tests;

public class JsonChangesTests
{
    private static string? Apply(string root, TwinAction action, string? value, params string[] path) =>
        JsonChanges.Apply(JsonNode.Parse(root), path, action, value is null ? null : JsonNode.Parse(value))?.ToJsonString();

    [Fact] public void Modify_replaces() => Assert.Equal("""{"a":{"b":{"x":1}}}""", Apply("""{"a":{"b":{"y":2}}}""", TwinAction.Modified, """{"x":1}""", "a", "b"));
    [Fact] public void Modify_creates_the_way_there() => Assert.Equal("""{"a":{"b":1}}""", Apply("{}", TwinAction.Modified, "1", "a", "b"));
    [Fact] public void Merge_keeps_and_null_removes() => Assert.Equal("""{"a":{"y":2,"x":1}}""", Apply("""{"a":{"y":2,"z":3}}""", TwinAction.Merged, """{"x":1,"z":null}""", "a"));
    [Fact] public void Delete_removes() => Assert.Equal("""{"a":{}}""", Apply("""{"a":{"b":1}}""", TwinAction.Deleted, null, "a", "b"));
    [Fact] public void Deleting_what_is_not_there_changes_nothing() => Assert.Equal("{}", Apply("{}", TwinAction.Deleted, null, "a", "b"));
}

public class TwinStoreTests
{
    private readonly FakeTimeProvider _time = new(DateTimeOffset.Parse("2026-01-01T00:00:00Z"));
    private readonly TwinStore _store;
    private readonly List<TwinChange> _changes = [];

    public TwinStoreTests()
    {
        _store = new TwinStore(_time);
        _store.Changed += _changes.Add;
        _store.Load(new TwinEntity("m.c", 5, JsonNode.Parse("""{"features":{"telemetry":{"reported":{"values":{"rpm":100}}}}}""")!.AsObject()));
        _changes.Clear();
    }

    private bool Telemetry(long revision, double rpm) => _store.TryApply(new TwinEvent("m.c", revision, TwinAction.Modified, ["features", "telemetry", "reported"],
        TestData.Json(new DeviceTelemetry { Timestamp = _time.GetUtcNow(), Values = new Dictionary<string, double> { ["rpm"] = rpm } })));

    [Fact]
    public void The_next_event_is_applied()
    {
        Assert.True(Telemetry(6, 120));
        Assert.Equal(120, _store.Find("m.c")!.Telemetry!.Values["rpm"]);
        Assert.Equal(_time.GetUtcNow(), _store.Find("m.c")!.LastReportAt);
        Assert.True(Assert.Single(_changes).OnlyTelemetry);
    }

    [Fact]
    public void A_gap_asks_for_a_reload_and_changes_nothing()
    {
        Assert.False(Telemetry(8, 120));
        Assert.Equal(100, _store.Find("m.c")!.Telemetry!.Values["rpm"]);
    }

    [Fact]
    public void An_event_that_is_already_included_is_ignored()
    {
        Assert.True(Telemetry(5, 120));
        Assert.Empty(_changes);
    }

    [Fact]
    public void A_twin_created_again_is_loaded_although_its_revision_is_lower()
    {
        Assert.False(_store.TryApply(new TwinEvent("m.c", 1, TwinAction.Created, [], new JsonObject())));
        _store.Load(new TwinEntity("m.c", 1, new JsonObject()));
        Assert.Equal(1, _store.Find("m.c")!.Revision);
    }

    [Fact]
    public void A_desired_value_is_not_a_report_from_the_device()
    {
        _time.Advance(TimeSpan.FromMinutes(1));
        var before = _store.Find("m.c")!.LastReportAt;
        Assert.True(_store.TryApply(new TwinEvent("m.c", 6, TwinAction.Merged, ["features", "firmware", "desired"], TestData.Json(new DesiredFirmware { Version = "2.0.0", OperationId = "o", Sha256 = "x" }))));
        var twin = _store.Find("m.c")!;
        Assert.Equal("2.0.0", twin.DesiredFirmware!.Version);
        Assert.Null(twin.FirmwareVersion);
        Assert.Equal(before, twin.LastReportAt);
    }

    [Fact]
    public void History_is_limited_to_the_asked_window()
    {
        Telemetry(6, 110);
        _time.Advance(TimeSpan.FromMinutes(10));
        Telemetry(7, 120);
        Assert.Equal([120], _store.History("m.c", TimeSpan.FromMinutes(5))["rpm"].Select(s => s.Value));
    }

    [Fact]
    public void Only_changed_states_are_persisted()
    {
        Assert.Single(_store.TakeDirty());
        Assert.Empty(_store.TakeDirty());
        Telemetry(6, 110);
        Assert.Single(_store.TakeDirty());
    }
}
