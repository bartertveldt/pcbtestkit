using System.Text.Json;
using System.Text.Json.Nodes;

namespace Mip.Domain;

/// <summary>A signal of a simulated device that rises a little every day, as with a clogging filter or a worn bearing.</summary>
public sealed record Wear(string Signal, DateTimeOffset Since, double PerDay)
{
    public double At(DateTimeOffset time) => Math.Max(0, (time - Since).TotalDays) * PerDay;
}

/// <summary>
/// The past that simulated devices pretend to have. The simulator and the application read the same file, so that the live
/// values continue where the simulated history ends.
/// </summary>
public sealed record SimulatedPast
{
    public sealed record Entry(string MachineId, string ComponentId, string Signal, double StartedDaysAgo, double PerDay);

    public double HistoryDays { get; init; }
    public IReadOnlyList<Entry> Wear { get; init; } = [];

    public static SimulatedPast Load(string file) => File.Exists(file) ? JsonSerializer.Deserialize<SimulatedPast>(File.ReadAllText(file), MipJson.Strict)! : new SimulatedPast();

    public IReadOnlyList<Wear> Of(string machineId, string componentId, DateTimeOffset now) =>
        [.. Wear.Where(w => w.MachineId == machineId && w.ComponentId == componentId).Select(w => new Wear(w.Signal, now.AddDays(-w.StartedDaysAgo), w.PerDay))];

    /// <summary>Wear for the scenario: began three weeks ago and is about a week from the warning limit. Null when no signal has one.</summary>
    public static Wear? Example(ComponentDefinition component, DateTimeOffset now) =>
        component.Telemetry.FirstOrDefault(s => s.WarnAbove > s.Nominal) is { } s ? new Wear(s.Key, now.AddDays(-21), (s.WarnAbove!.Value - s.Nominal) * 0.75 / 21) : null;

    /// <summary>What a signal shows in normal operation.</summary>
    public static double Normal(ComponentDefinition component, SignalDefinition signal, IReadOnlyDictionary<string, JsonValue> configuration)
    {
        if (signal.SetpointKey is null || ConfigurationValidator.AsNumber(configuration[signal.SetpointKey]) is not { } setpoint) return signal.Nominal;
        // The drive never runs faster than its configured limit, whatever the setpoint asks for.
        var limits = component.Capabilities.Where(c => c.Kind == CapabilityKind.Range && c.Unit == signal.Unit && c.ConfigurationKey is not null)
            .Select(c => ConfigurationValidator.AsNumber(configuration[c.ConfigurationKey!])).OfType<double>();
        return limits.Append(setpoint).Min();
    }

    /// <summary>
    /// Load and weather move real values for days at a time, which makes forecasts harder. The live device and the past
    /// use the same function of time, so one continues the other.
    /// </summary>
    public static double Wandering(ComponentDefinition component, SignalDefinition signal, DateTimeOffset at)
    {
        if (!(signal.WarnAbove > signal.Nominal)) return 0;
        var days = at.ToUnixTimeSeconds() / 86400.0 + component.Id.Sum(c => c) % 17;
        var warmth = signal.Unit == "°C" ? 1.2 * Math.Sin((at.UtcDateTime.TimeOfDay.TotalHours - 9) / 24 * Math.Tau) : 0;
        return warmth + (signal.WarnAbove.Value - signal.Nominal) * 0.03 * (Math.Sin(days / 8.7 * Math.Tau) * 0.7 + Math.Sin(days / 3.9 * Math.Tau) + Math.Sin(days / 2.3 * Math.Tau) * 0.8);
    }

    /// <summary>An hour's averages with some noise. The same hour always gives the same values.</summary>
    public static Dictionary<string, double> Hour(ComponentDefinition component, IReadOnlyList<Wear> wear, DateTimeOffset at)
    {
        var configuration = component.Configuration.ToDictionary(p => p.Key, p => p.Default);
        var random = new Random(unchecked((int)(at.ToUnixTimeSeconds() / 3600) * 31 + component.Id.Sum(c => c * 7)));
        return component.Telemetry.ToDictionary(s => s.Key, s =>
        {
            var value = Normal(component, s, configuration) * (1 + (random.NextDouble() - 0.5) * 0.03) + Wandering(component, s, at) + wear.Where(w => w.Signal == s.Key).Sum(w => w.At(at));
            return Math.Round(value, 2);
        });
    }
}
