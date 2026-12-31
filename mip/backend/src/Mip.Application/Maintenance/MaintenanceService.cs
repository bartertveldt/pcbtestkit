using System.Text.Json.Nodes;
using Mip.Application.Audit;
using Mip.Application.Machines;
using Mip.Domain;

namespace Mip.Application.Maintenance;

public enum Urgency { Now, Soon, Later }

/// <summary>A signal on its way to a limit.</summary>
public sealed record WearSign(string Key, string Name, string Unit, double Level, double PerDay, Crossing? Warning, Crossing? Error);
/// <summary>Work that is due after some running hours.</summary>
public sealed record HoursDue(double Every, double Done, DateTimeOffset Since);

public sealed record MaintenanceJob
{
    public required string Id { get; init; }
    public required string MachineId { get; init; }
    public required string MachineName { get; init; }
    public required string ComponentId { get; init; }
    public required string ComponentName { get; init; }
    public string? TaskId { get; init; }
    public required string Work { get; init; }
    public int? DurationMinutes { get; init; }
    /// <summary>The careful date: when the limit is reached at the earliest, or the hours are up.</summary>
    public required DateTimeOffset Before { get; init; }
    public required Urgency Urgency { get; init; }
    public WearSign? Sign { get; init; }
    public HoursDue? Hours { get; init; }
    /// <summary>What the machine loses from the warning limit on, and when the component trips at the error limit.</summary>
    public required Criticality AtWarning { get; init; }
    public required Criticality AtFailure { get; init; }
}

/// <summary>Jobs that are close enough together to stop the machine once instead of several times.</summary>
public sealed record PlannedStop(DateTimeOffset Before, IReadOnlyList<string> Jobs, int Minutes);
/// <summary>A signal's level in the days before and after work.</summary>
public sealed record Effect(string Signal, string Name, string Unit, double? Before, double? After, EffectVerdict Verdict);
/// <summary>NotNeeded: the signal was neither rising nor above its limit, so it says nothing about the work.</summary>
public enum EffectVerdict { NotMeasured, Helped, NotEnough, NotNeeded }
public sealed record DoneWork(MaintenanceRecord Record, string ComponentId, string ComponentName, IReadOnlyList<Effect> Effects);
/// <param name="Watched">Signals that have a limit; Learning of them have too little history for a forecast.</param>
public sealed record MaintenancePlan(DateTimeOffset At, IReadOnlyList<MaintenanceJob> Jobs, IReadOnlyList<PlannedStop> Stops, IReadOnlyList<DoneWork> Done, int Watched, int Learning, bool SimulatedHistory);

public sealed record SignalCondition(SignalDefinition Signal, IReadOnlyList<HistoryPoint> Points, Forecast Forecast);
public sealed record HistoryPoint(DateTimeOffset At, double Value);
public sealed record TaskState(MaintenanceTask Task, double RunningHours, DateTimeOffset? Since, DateTimeOffset? DoneAt, DateTimeOffset? DueAt);
/// <param name="SimulatedUntil">Up to here the history was made up for a simulated device.</param>
public sealed record ConditionReport(string ComponentId, DateTimeOffset At, DateTimeOffset? RecordedSince, DateTimeOffset? SimulatedUntil, IReadOnlyList<SignalCondition> Signals,
    IReadOnlyList<TaskState> Tasks, IReadOnlyList<DoneWork> Done);

/// <summary>Work that was done: a task of the component, or other work in words with the signals it should have improved.</summary>
public sealed record WorkDone(string? TaskId, string? Work, IReadOnlyList<string>? Signals, string? Note);

/// <summary>Turns the history into what to do, by when, and what happens otherwise. It plans and records; it never acts on a machine.</summary>
public sealed class MaintenanceService(ConditionHistory history, DefinitionService definitions, WhatIfService whatIf, AuditLog audit, TimeProvider time)
{
    private const double SoonDays = 14, OneStopDays = 14, ShownIntervalDays = 90;

    public IReadOnlyList<MaintenanceJob> AllJobs() => [.. definitions.All.SelectMany(d => Jobs(d.Definition)).OrderBy(j => j.Before)];

    public MaintenancePlan Plan(string machineId)
    {
        var machine = definitions.Get(machineId).Definition;
        var jobs = Jobs(machine);
        var watched = machine.Components.SelectMany(c => c.Telemetry.Where(HasLimit).Select(s => history.Forecast(DeviceId.For(machineId, c.Id), s))).ToList();
        return new MaintenancePlan(time.GetUtcNow(), jobs, Stops(jobs), [.. machine.Components.SelectMany(c => Done(machine, c)).OrderByDescending(d => d.Record.At).Take(50)],
            watched.Count, watched.Count(f => f.Trend == Trend.NotEnoughData), machine.Components.Any(c => history.Samples(DeviceId.For(machineId, c.Id)).Any(s => s.Simulated)));
    }

    private static bool HasLimit(SignalDefinition s) => (s.WarnAbove ?? s.ErrorAbove) is not null;

    private List<MaintenanceJob> Jobs(MachineDefinition machine)
    {
        var now = time.GetUtcNow();
        var jobs = new List<MaintenanceJob>();
        foreach (var c in machine.Components)
        {
            var id = DeviceId.For(machine.Id, c.Id);
            void Add(string key, MaintenanceTask? task, DateTimeOffset before, WearSign? sign, HoursDue? hours)
            {
                var (warning, failure) = whatIf.Consequences(machine.Id, c.Id);
                jobs.Add(new MaintenanceJob
                {
                    Id = $"{c.Id}.{key}", MachineId = machine.Id, MachineName = machine.Name, ComponentId = c.Id, ComponentName = c.Name, TaskId = task?.Id, Work = task?.Name ?? $"Inspect: {sign!.Name.ToLowerInvariant()} is rising",
                    DurationMinutes = task?.DurationMinutes, Before = before, Urgency = before <= now ? Urgency.Now : before <= now.AddDays(SoonDays) ? Urgency.Soon : Urgency.Later,
                    Sign = sign, Hours = hours, AtWarning = warning, AtFailure = failure,
                });
            }
            foreach (var s in c.Telemetry.Where(HasLimit))
            {
                var f = history.Forecast(id, s);
                if (f.Trend != Trend.Rising || (f.Warning ?? f.Error) is not { } next) continue;
                // Past the warning, what counts is the time left until the component trips.
                Add(s.Key, c.Maintenance.FirstOrDefault(t => t.Signals.Contains(s.Key)), f.Level >= next.Limit ? now : next.Earliest, new WearSign(s.Key, s.Name, s.Unit, f.Level!.Value, f.Line!.PerDay, f.Warning, f.Error), null);
            }
            foreach (var t in Tasks(machine, c).Where(t => t.DueAt <= now.AddDays(ShownIntervalDays)))
            {
                // The same work is asked for once: whichever reason comes first.
                if (jobs.FirstOrDefault(j => j.ComponentId == c.Id && j.TaskId == t.Task.Id) is { } same)
                {
                    if (same.Before <= t.DueAt) continue;
                    jobs.Remove(same);
                }
                Add($"hours-{t.Task.Id}", t.Task, t.DueAt!.Value, null, new HoursDue(t.Task.EveryRunningHours!.Value, Math.Round(t.RunningHours), t.Since!.Value));
            }
        }
        return [.. jobs.OrderBy(j => j.Before)];
    }

    private static List<PlannedStop> Stops(List<MaintenanceJob> jobs)
    {
        var stops = new List<PlannedStop>();
        for (var rest = jobs; rest.Count > 0;)
        {
            var together = rest.Where(j => j.Before <= rest[0].Before.AddDays(OneStopDays)).ToList();
            stops.Add(new PlannedStop(rest[0].Before, [.. together.Select(j => j.Id)], together.Sum(j => j.DurationMinutes ?? 0)));
            rest = [.. rest.Except(together)];
        }
        return stops;
    }

    private IEnumerable<TaskState> Tasks(MachineDefinition machine, ComponentDefinition c)
    {
        if (c.Maintenance.Count == 0) yield break;
        var id = DeviceId.For(machine.Id, c.Id);
        var now = time.GetUtcNow();
        var samples = history.Samples(id);
        var recent = samples.Where(s => s.Until > now.AddDays(-14)).ToList();
        var perDay = recent.Count == 0 ? 0 : recent.Sum(s => s.Hours) / Math.Max(1, (now - recent[0].From).TotalDays);
        foreach (var t in c.Maintenance)
        {
            var done = history.Records(id).LastOrDefault(r => r.TaskId == t.Id || r.SerialNumber is not null);
            var since = done?.At ?? (samples.Count > 0 ? samples[0].From : (DateTimeOffset?)null);
            var hours = samples.Where(s => s.From >= since).Sum(s => s.Hours);
            DateTimeOffset? due = t.EveryRunningHours is not { } every || since is null ? null : hours >= every ? now : perDay > 0.01 ? now.AddDays(Math.Min(3650, (every - hours) / perDay)) : null;
            yield return new TaskState(t, Math.Round(hours, 1), since, done?.At, due);
        }
    }

    private IEnumerable<DoneWork> Done(MachineDefinition machine, ComponentDefinition c)
    {
        var id = DeviceId.For(machine.Id, c.Id);
        var samples = history.Samples(id);
        var records = history.Records(id);
        return records.Select(r => new DoneWork(r, c.Id, c.Name, [.. c.Telemetry.Where(HasLimit).Where(s => r.SerialNumber is not null || r.Signals.Contains(s.Key)).Select(s =>
        {
            var next = records.FirstOrDefault(n => n.At > r.At && (n.SerialNumber is not null || n.Signals.Contains(s.Key)))?.At;
            var before = ConditionHistory.Points(samples, s.Key, history.Renewed(id, s.Key, r.At)?.At, r.At);
            var after = ConditionHistory.Points(samples, s.Key, r.At, next);
            // A rising value is judged by where it stood on the day, not by the average of the days before.
            var then = Prognosis.Of(before, r.At, null, null);
            var now = Prognosis.Level(after, time.GetUtcNow());
            return new Effect(s.Key, s.Name, s.Unit, then.Level, now, Judge(then, now, s.WarnAbove ?? s.ErrorAbove));
        })]));
    }

    /// <summary>Work helped when it undid at least half of the climb. A few degrees less can be the weather.</summary>
    public static EffectVerdict Judge(Forecast before, double? after, double? limit)
    {
        if (before.Level is not { } level || after is not { } value) return EffectVerdict.NotMeasured;
        if (before is { Trend: Trend.Rising, Line: { } line }) return level - value >= line.PerDay * before.Days / 2 ? EffectVerdict.Helped : EffectVerdict.NotEnough;
        return !(level > limit) ? EffectVerdict.NotNeeded : value <= limit ? EffectVerdict.Helped : EffectVerdict.NotEnough;
    }

    public ConditionReport Condition(string machineId, string componentId)
    {
        var (version, c) = definitions.GetComponent(machineId, componentId);
        var id = DeviceId.For(machineId, componentId);
        var now = time.GetUtcNow();
        var samples = history.Samples(id);
        var signals = c.Telemetry.Select(s =>
        {
            // Half days are enough to see weeks. Work done splits them, so that a drop is seen where it happened.
            var renewed = history.Records(id).Where(r => r.SerialNumber is not null || r.Signals.Contains(s.Key)).Select(r => r.At).ToList();
            var points = ConditionHistory.Points(samples.Where(x => x.Until > now.AddDays(-60)), s.Key)
                .GroupBy(p => (Slot: Math.Floor((now - p.At).TotalHours / 12), Part: renewed.Count(r => r <= p.At)))
                .Select(g => (At: g.Max(p => p.At), Value: g.Sum(p => p.Value * p.Hours) / g.Sum(p => p.Hours))).OrderBy(p => p.At)
                .Select(p => new HistoryPoint(p.At, Math.Round(p.Value, 2)));
            return new SignalCondition(s, [.. points], history.Forecast(id, s));
        });
        return new ConditionReport(c.Id, now, samples.Count > 0 ? samples[0].From : null, samples.LastOrDefault(s => s.Simulated)?.Until, [.. signals], [.. Tasks(version.Definition, c)],
            [.. Done(version.Definition, c).OrderByDescending(d => d.Record.At).Take(50)]);
    }

    /// <summary>Records work that someone did at the machine. From here on its trend is judged anew.</summary>
    public async Task<MaintenanceRecord> RecordAsync(string machineId, string componentId, WorkDone work, Actor actor, CancellationToken ct)
    {
        var (_, c) = definitions.GetComponent(machineId, componentId);
        var issues = new List<ValidationIssue>();
        var task = string.IsNullOrEmpty(work.TaskId) ? null : c.Maintenance.FirstOrDefault(t => t.Id == work.TaskId);
        if (!string.IsNullOrEmpty(work.TaskId) && task is null) issues.Add(new ValidationIssue("taskId", $"The component has no task '{work.TaskId}'."));
        if (string.IsNullOrEmpty(work.TaskId) && string.IsNullOrWhiteSpace(work.Work)) issues.Add(new ValidationIssue("work", "Say what was done."));
        if (work.Work?.Length > 200) issues.Add(new ValidationIssue("work", "At most 200 characters."));
        if (work.Note?.Length > 500) issues.Add(new ValidationIssue("note", "At most 500 characters."));
        issues.AddRange((work.Signals ?? []).Where(s => c.Telemetry.All(t => t.Key != s)).Select(s => new ValidationIssue("signals", $"The component has no signal '{s}'.")));
        if (issues.Count > 0) throw new ValidationProblem(issues);

        var record = new MaintenanceRecord
        {
            Id = Guid.CreateVersion7().ToString("N"), At = time.GetUtcNow(), By = actor.Name, TaskId = task?.Id, Work = task?.Name ?? work.Work!.Trim(),
            Note = string.IsNullOrWhiteSpace(work.Note) ? null : work.Note.Trim(), Signals = [.. (task?.Signals ?? work.Signals ?? []).Distinct()],
        };
        await audit.WriteAsync(actor, "maintenance.record", AuditOutcome.Succeeded, $"Recorded work on {c.Name}: {record.Work}.", machineId, componentId,
            new JsonObject { ["note"] = record.Note, ["trendsRestarted"] = new JsonArray([.. record.Signals.Select(s => (JsonNode)s)]) }, ct);
        await history.RecordAsync(machineId, componentId, record, ct);
        return record;
    }

    /// <summary>Gives the simulated components of machines without any history a past, once.</summary>
    public async Task InitializeAsync(SimulatedPast? past, CancellationToken ct)
    {
        await history.LoadAsync(ct);
        if (past is null || past.HistoryDays <= 0) return;
        foreach (var machine in definitions.All.Select(d => d.Definition).Where(m => past.Wear.Any(w => w.MachineId == m.Id) && !history.Knows(m.Id)))
            foreach (var c in machine.Components.Where(c => c.Simulated))
                await history.SimulateAsync(machine.Id, c, past.Of(machine.Id, c.Id, time.GetUtcNow()), past.HistoryDays, ct);
    }
}
