using Mip.Domain;

namespace Mip.Tests;

public sealed class PrognosisTests
{
    private static readonly DateTimeOffset Now = DateTimeOffset.Parse("2026-06-01T12:00:00Z");

    /// <summary>Hourly averages with day and night and noise, as a real machine would give them.</summary>
    private static List<ConditionPoint> History(double days, Func<double, double> value, int seed = 1, double noise = 0.6, Func<double, string>? setup = null)
    {
        var random = new Random(seed);
        return [.. Enumerable.Range(0, (int)(days * 24)).Select(h => (h + 0.5) / 24 - days).Select(day =>
            new ConditionPoint(Now.AddDays(day), value(day) + Math.Sin(day * Math.Tau) + (random.NextDouble() - 0.5) * 2 * noise, 1, setup?.Invoke(day) ?? ""))];
    }
    private static double Days(DateTimeOffset at) => (at - Now).TotalDays;

    [Fact]
    public void A_steady_climb_is_forecast_with_a_range_around_the_truth()
    {
        // 69 now, 1 a day: 75 in six days, 90 in three weeks. A 90 % range may miss now and then.
        var hits = 0;
        for (var seed = 1; seed <= 20; seed++)
        {
            var f = Prognosis.Of(History(20, d => 69 + d, seed), Now, 75, 90);
            Assert.Equal(Trend.Rising, f.Trend);
            Assert.InRange(f.Level!.Value, 68.4, 69.6);
            Assert.InRange(Days(f.Warning!.Expected), 5.3, 6.7);
            Assert.InRange(Days(f.Error!.Expected), 19, 23);
            if (Days(f.Warning.Earliest) <= 6 && Days(f.Warning.Latest!.Value) >= 6) hits++;
            Assert.InRange(f.Check!.Measured - f.Check.Predicted, -1.5, 1.5);
        }
        Assert.InRange(hits, 17, 20);
    }

    /// <summary>Values that wander for days, as with load and weather.</summary>
    private static List<ConditionPoint> Wandering(int seed, double days, Func<double, double> value)
    {
        var random = new Random(seed);
        double Normal() => Math.Sqrt(-2 * Math.Log(1 - random.NextDouble())) * Math.Cos(Math.Tau * random.NextDouble());
        var drift = Normal();
        return [.. History(days, value, seed).Select(p => p with { Value = p.Value + (drift = drift * 0.96 + Normal() * 0.28) })];   // about a day long, 1 degree wide
    }

    [Fact]
    public void The_range_is_as_reliable_as_it_claims()
    {
        int right = 0, asked = 0, false_ = 0;
        for (var seed = 1; seed <= 300; seed++)
        {
            if (Prognosis.Of(Wandering(seed, 25, d => 65 + d * 0.8), Now, 75, 90).Warning is { } w)   // reached in 12.5 days
            {
                asked++;
                if (Days(w.Earliest) <= 12.5 && (w.Latest is null || Days(w.Latest.Value) >= 12.5)) right++;
            }
            if (Prognosis.Of(Wandering(seed, 45, _ => 60), Now, 75, 90) is { Warning: not null }) false_++;
        }
        Assert.True(asked > 290, $"Only {asked} of 300 climbs were found.");
        Assert.True(right > asked * 0.88, $"The truth lay in the range {right} of {asked} times.");
        Assert.True(false_ <= 6, $"{false_} of 300 healthy signals were given a date.");
        TestContext.Current.TestOutputHelper?.WriteLine($"{right}/{asked} in range, {false_} false dates");
    }

    /// <summary>A setting changed late in the wear must not bring the healthy weeks back into the slope and push the date away.</summary>
    [Theory]
    [InlineData(0.1, 0)]
    [InlineData(0.1, -4)]
    [InlineData(5, -4)]
    [InlineData(12, 3)]
    public void Changing_a_setting_does_not_make_wear_look_slower(double daysAgo, double shift)
    {
        var points = History(45, d => 48 + Math.Max(0, d + 20) + (d > -daysAgo ? shift : 0))
            .Select(p => (p.At - Now).TotalDays > -daysAgo ? p with { Setup = "other" } : p).ToList();
        var f = Prognosis.Of(points, Now, 75, 90);
        Assert.InRange(f.Line!.PerDay, 0.9, 1.1);
        Assert.InRange(Days(f.Warning!.Expected), 7 - shift - 1.5, 7 - shift + 1.5);
    }

    [Fact]
    public void Noise_alone_is_not_a_trend()
    {
        var found = Enumerable.Range(1, 200).Select(seed => Prognosis.Of(History(45, _ => 48, seed), Now, 75, 90)).Count(f => f.Trend != Trend.Steady);
        Assert.True(found <= 2, $"{found} of 200 steady signals were given a trend.");
    }

    [Fact]
    public void Wear_that_began_recently_is_not_averaged_away_by_the_healthy_time_before()
    {
        var f = Prognosis.Of(History(45, d => 48 + Math.Max(0, d + 15) * 1.2), Now, 75, 90);   // 66 now
        Assert.InRange(f.Line!.PerDay, 1.0, 1.3);
        Assert.InRange(Days(f.Warning!.Expected), 6, 9);
        Assert.InRange(f.Days, 9, 16);   // the healthy days are left out, so the range is as narrow as the wear is regular
        Assert.True(f.Line.PerDay - f.Flattest!.PerDay < 0.15 && f.Steepest!.PerDay - f.Line.PerDay is > 0 and < 0.15);
    }

    [Fact]
    public void Another_setting_shifts_the_level_but_is_no_wear()
    {
        var f = Prognosis.Of(History(30, d => d < -10 ? 48 : 58, setup: d => d < -10 ? "slow" : "fast"), Now, 75, 90);
        Assert.Equal(Trend.Steady, f.Trend);
        Assert.InRange(f.Level!.Value, 57.5, 58.5);
        // A step for an unknown reason is no slow wear either: no date is made of it.
        Assert.Null(Prognosis.Of(History(30, d => d < -10 ? 48 : 58), Now, 75, 90).Warning);
        // And wear is still seen across the change.
        var worn = Prognosis.Of(History(30, d => 60 + d * 0.4 + (d < -10 ? 0 : 5), setup: d => d < -10 ? "slow" : "fast"), Now, 75, 90);
        Assert.InRange(worn.Line!.PerDay, 0.35, 0.45);
        Assert.InRange(worn.Level!.Value, 64.4, 65.6);
    }

    [Fact]
    public void Too_little_history_and_distant_limits_give_no_date()
    {
        Assert.Equal(Trend.NotEnoughData, Prognosis.Of(History(2, d => 60 + d), Now, 75, 90).Trend);
        Assert.Equal(Trend.NotEnoughData, Prognosis.Of([], Now, 75, 90).Trend);
        var slow = Prognosis.Of(History(20, d => 50 + d * 0.3), Now, 75, 90);   // 83 days away on 20 days of history
        Assert.Equal(Trend.Rising, slow.Trend);
        Assert.Null(slow.Warning);
        Assert.Equal(Trend.Falling, Prognosis.Of(History(20, d => 50 - d * 0.3), Now, 75, 90).Trend);
    }

    [Fact]
    public void A_few_wild_hours_change_nothing()
    {
        var points = History(20, d => 69 + d);
        for (var i = 100; i < 480; i += 95) points[i] = points[i] with { Value = 300 };
        Assert.InRange(Days(Prognosis.Of(points, Now, 75, 90).Warning!.Expected), 4.5, 7);
    }

    [Fact]
    public void A_passed_limit_is_due_now()
    {
        var f = Prognosis.Of(History(30, d => 80 + d), Now, 75, 90);
        Assert.Equal(Now, f.Warning!.Expected);
        Assert.InRange(Days(f.Error!.Expected), 9, 11);
    }

    [Fact]
    public void The_example_that_ships_tells_its_story_on_any_day()
    {
        var past = SimulatedPast.Load(Path.Combine(TestData.DefinitionsPath, "simulated-past.json"));
        var line = TestData.FillingLine;
        Forecast At(DateTimeOffset now, string component, string signal)
        {
            var c = line.FindComponent(component)!;
            var wear = past.Of(line.Id, component, now);
            var hours = Enumerable.Range(1, (int)past.HistoryDays * 24).Select(h => now.AddHours(-h));
            return Prognosis.Of([.. hours.Select(t => new ConditionPoint(t.AddMinutes(30), SimulatedPast.Hour(c, wear, t)[signal], 1, ""))], now, c.Telemetry.Single(s => s.Key == signal).WarnAbove, null);
        }
        List<double> drive = [], valve = [];
        for (var day = 0; day < 366; day += 3)
        {
            var now = Now.AddDays(day).AddHours(day % 24);
            double Before(string c, string s) => At(now, c, s).Warning is { } w ? (w.Earliest - now).TotalDays : throw new InvalidOperationException($"No date for {c} on {now:d}.");
            drive.Add(Before("drive-filler", "temperature"));
            valve.Add(Before("valve-filling", "pressure"));
            Assert.Null(At(now, "drive-conveyor", "temperature").Warning);
        }
        TestContext.Current.TestOutputHelper?.WriteLine($"drive {drive.Min():0.0}-{drive.Max():0.0}, valve {valve.Min():0.0}-{valve.Max():0.0}");
        Assert.True(drive.Min() > 2 && drive.Max() < 8, $"The drive is due in {drive.Min()} to {drive.Max()} days.");
        Assert.True(valve.Zip(drive).All(x => x.First > x.Second && x.First < x.Second + 14), "The valve's work does not fit the drive's stop on some days.");
    }
}
