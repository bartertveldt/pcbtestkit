using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.Extensions.Logging;
using Mip.Application.Audit;
using Mip.Application.Machines;
using Mip.Domain;

namespace Mip.Application.Files;

/// <summary>Production: PCB TestKit's runner, on the fixture. Field: somebody measured the board of an installed component.</summary>
public enum TestSource { Production, Field }
public enum CheckStatus { Pass, Fail, NotJudged }

public sealed record TestCheck(string Id, CheckStatus Status, double? Value = null, double? Min = null, double? Max = null, string? Unit = null, string? Note = null);

/// <summary>One test of one unit, found again through the serial number the device reports.</summary>
public sealed record TestRecord
{
    public required string Id { get; init; }
    public required TestSource Source { get; init; }
    public required string Board { get; init; }
    public required string SerialNumber { get; init; }
    public required DateTimeOffset At { get; init; }
    public required bool Passed { get; init; }
    /// <summary>No real hardware was measured.</summary>
    public bool Simulated { get; init; }
    public required IReadOnlyList<TestCheck> Checks { get; init; }
    public required string RecordedBy { get; init; }
    public string? MachineId { get; init; }
    public string? ComponentId { get; init; }
    public string? Note { get; init; }
}

public sealed record UnitHistory(string SerialNumber, IReadOnlyList<TestRecord> Records);

/// <summary>Records are only ever added.</summary>
public interface ITestRecordStore
{
    Task<IReadOnlyList<TestRecord>> LoadAsync(CancellationToken ct);
    Task AppendAsync(TestRecord record, CancellationToken ct);
}

/// <summary>What was measured on each board: when it was made, and when it was repaired.</summary>
public sealed partial class TestRecords(ITestRecordStore store, EngineeringFiles files, MachineQueries machines, DefinitionService definitions, AuditLog audit, TimeProvider time, ILogger<TestRecords> logger)
{
    private const int MaxChecks = 5000;
    private readonly Lock _gate = new();
    private readonly Dictionary<string, TestRecord> _records = [];
    private readonly SemaphoreSlim _adding = new(1, 1);

    public async Task InitializeAsync(string examplesPath, CancellationToken ct)
    {
        foreach (var r in await store.LoadAsync(ct)) _records[r.Id] = r;
        if (!Directory.Exists(examplesPath)) return;
        foreach (var path in Directory.GetFiles(examplesPath, "*.json"))
        {
            try { await ImportAsync(JsonNode.Parse(await File.ReadAllTextAsync(path, ct)) as JsonObject ?? [], TimeSpan.Zero, Actor.System, ct); }
            catch (Exception e) when (e is ApplicationProblem or JsonException) { LogExampleFailed(Path.GetFileName(path), e.Message); }
        }
    }

    public UnitHistory Of(string machineId, string componentId)
    {
        var serial = Serial(machines.GetComponent(machineId, componentId));
        return new UnitHistory(serial, Of(serial));
    }

    private List<TestRecord> Of(string serial)
    {
        lock (_gate) return [.. _records.Values.Where(r => r.SerialNumber.Equals(serial, StringComparison.OrdinalIgnoreCase)).OrderByDescending(r => r.At)];
    }

    private static string Serial(ComponentView c) => c.Identity?.SerialNumber ?? c.RegisteredSerialNumber;

    /// <summary>Takes a result file of PCB TestKit's runner as it is. The same file twice is one record.</summary>
    /// <param name="offset">The tester's offset from UTC: the runner writes local time without one.</param>
    public async Task<TestRecord> ImportAsync(JsonObject result, TimeSpan offset, Actor actor, CancellationToken ct)
    {
        if (offset.Duration() > TimeSpan.FromHours(14) || offset.Ticks % TimeSpan.TicksPerMinute != 0) throw new ValidationProblem("utcOffsetMinutes", "Whole minutes, at most 14 hours.");
        TestRecord record;
        try
        {
            var board = Text("board.name", result["board"]?["name"], 200);
            var serial = Text("serial", result["serial"], 100);
            var stamp = Text("time", result["time"], 20);
            if (!DateTime.TryParseExact(stamp, "yyyyMMdd-HHmmss", null, System.Globalization.DateTimeStyles.None, out var at)) throw new ValidationProblem("time", "Expected a time like 20260131-142500.");
            var results = result["results"] as JsonArray ?? throw new ValidationProblem("results", "The list of checks is missing.");
            if (results.Count > MaxChecks) throw new ValidationProblem("results", $"More than {MaxChecks} checks.");
            record = new TestRecord
            {
                Id = Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(JsonSerializer.Serialize(new[] { board, serial, stamp, result["site"]?.ToJsonString() }))))[..32],
                Source = TestSource.Production, Board = board, SerialNumber = serial, At = new DateTimeOffset(at, offset).ToUniversalTime(),
                Passed = Text("verdict", result["verdict"], 20) == "PASS", Simulated = result["simulated"]?.GetValue<bool>() ?? false, RecordedBy = actor.Name,
                Checks = [.. results.Select(r => new TestCheck(Text("results.check", r?["check"], 200), (string?)r!["status"] switch { "pass" => CheckStatus.Pass, "fail" => CheckStatus.Fail, _ => CheckStatus.NotJudged },
                    (double?)r["value"], (double?)r["limits"]?[0], (double?)r["limits"]?[1], Short(r["unit"], 20), Short(r["note"], 300)))],
            };
        }
        catch (Exception e) when (e is InvalidOperationException or FormatException or ArgumentOutOfRangeException) { throw new ValidationProblem("", "This is not a result file of PCB TestKit's test runner."); }
        return await AddAsync(record, "test.import", $"Added a production test of {record.Board}, serial number {record.SerialNumber}: {(record.Passed ? "passed" : "failed")}.", actor, ct);
    }

    /// <summary>Judges voltages measured at the test points of an installed board, and keeps them with the unit.</summary>
    public async Task<TestRecord> MeasureAsync(string machineId, string fileId, int version, IReadOnlyDictionary<string, double> voltages, string? note, Actor actor, CancellationToken ct)
    {
        var (file, v) = files.Get(machineId, fileId, version);
        if (file.ComponentId is not { } componentId) throw new ValidationProblem("fileId", "This file does not belong to a component, so there is no unit to record measurements for.");
        if (voltages.Count is 0 or > MaxChecks || voltages.Values.Any(x => !double.IsFinite(x) || Math.Abs(x) > 100_000)) throw new ValidationProblem("voltages", "Give at least one voltage.");
        if (note?.Length > 500) throw new ValidationProblem("note", "At most 500 characters.");
        JsonNode kit;
        await using (var content = files.OpenPreview(file, v, "test-kit.json")) kit = (await JsonNode.ParseAsync(content, cancellationToken: ct))!;
        var nets = kit["nets"]!.AsArray().ToDictionary(n => (string)n!["name"]!, n => n!);
        var checks = voltages.Select(m =>
        {
            if (!nets.TryGetValue(m.Key, out var net)) throw new ValidationProblem("voltages", $"The board has no net '{m.Key}'.");
            var (min, max) = ((double?)net["min"], (double?)net["max"]);
            var status = min is null && max is null ? CheckStatus.NotJudged : m.Value >= (min ?? double.MinValue) && m.Value <= (max ?? double.MaxValue) ? CheckStatus.Pass : CheckStatus.Fail;
            return new TestCheck((string?)net["voltageCheck"] ?? $"V_{m.Key}", status, m.Value, min, max, "V");
        }).ToList();
        var component = machines.GetComponent(machineId, componentId);
        var record = new TestRecord
        {
            Id = Guid.CreateVersion7().ToString("N"), Source = TestSource.Field, Board = (string)kit["board"]!, SerialNumber = Serial(component), At = time.GetUtcNow(),
            Passed = checks.All(c => c.Status != CheckStatus.Fail), Simulated = component.Simulated, Checks = checks, RecordedBy = actor.Name,
            MachineId = machineId, ComponentId = componentId, Note = string.IsNullOrWhiteSpace(note) ? null : note.Trim(),
        };
        return await AddAsync(record, "test.measure", $"Measured the board of serial number {record.SerialNumber}: {checks.Count(c => c.Status == CheckStatus.Fail)} of {checks.Count} voltages out of range.", actor, ct);
    }

    /// <summary>Adds what is known about the unit's production test, for components whose board is known here.</summary>
    public DiagnosticReport AddTo(DiagnosticReport report)
    {
        var unit = Of(report.MachineId, report.ComponentId);
        var test = unit.Records.FirstOrDefault(r => r.Source == TestSource.Production);
        if (test is null && !files.List(report.MachineId).Any(f => f.Kind == FileKind.Kicad && f.ComponentId == report.ComponentId)) return report;
        var check = new DiagnosticCheck("production-test", "Production test", test is null ? CheckResult.Attention : test.Passed ? CheckResult.Passed : CheckResult.Failed,
            test is null ? $"There is no production test on file for serial number {unit.SerialNumber}."
                : FormattableString.Invariant($"Serial number {unit.SerialNumber} {(test.Passed ? "passed" : "failed")} on {test.At:yyyy-MM-dd}{(test.Simulated ? " (simulated test)" : "")}."));
        return report with { Checks = [.. report.Checks, check] };
    }

    private async Task<TestRecord> AddAsync(TestRecord record, string action, string summary, Actor actor, CancellationToken ct)
    {
        await _adding.WaitAsync(ct);
        try
        {
            lock (_gate) if (_records.TryGetValue(record.Id, out var known)) return known;
            await audit.WriteAsync(actor, action, AuditOutcome.Succeeded, summary, record.MachineId, record.ComponentId, new JsonObject { ["recordId"] = record.Id, ["serialNumber"] = record.SerialNumber, ["simulated"] = record.Simulated }, ct);
            await store.AppendAsync(record, ct);
            lock (_gate) _records[record.Id] = record;
        }
        finally { _adding.Release(); }
        foreach (var m in definitions.All.Select(d => d.Definition).Where(m => m.Components.Any(c => Serial(machines.GetComponent(m.Id, c.Id)).Equals(record.SerialNumber, StringComparison.OrdinalIgnoreCase))))
            files.Announce(m.Id);
        return record;
    }

    private static string Text(string path, JsonNode? value, int max) =>
        value?.GetValue<string>() is { } s && !string.IsNullOrWhiteSpace(s) && s.Length <= max ? s.Trim() : throw new ValidationProblem(path, $"Between 1 and {max} characters.");
    private static string? Short(JsonNode? value, int max) => value?.GetValue<string>() is { Length: > 0 } s ? s[..Math.Min(s.Length, max)] : null;

    [LoggerMessage(LogLevel.Warning, "Could not add the example test record {File}: {Problem}")]
    private partial void LogExampleFailed(string file, string problem);
}
