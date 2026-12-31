namespace Mip.Domain;

/// <summary>A signal's average over some operating time. Setup says with which settings and firmware the component ran.</summary>
public readonly record struct ConditionPoint(DateTimeOffset At, double Value, double Hours, string Setup);

public enum Trend { NotEnoughData, Steady, Falling, Rising }

/// <summary>When a limit is reached if the trend goes on. Without a latest date it may also not happen.</summary>
public sealed record Crossing(Severity Severity, double Limit, DateTimeOffset Expected, DateTimeOffset Earliest, DateTimeOffset? Latest);

/// <summary>What the same calculation would have said some days ago about today: how far a forecast can be trusted.</summary>
public sealed record ForecastCheck(double DaysAgo, double Predicted, double Measured);

/// <summary>A straight line through a moment, usually now.</summary>
public sealed record TrendLine(double Level, double PerDay);

public sealed record Forecast
{
    public required Trend Trend { get; init; }
    /// <summary>Days of history the result rests on.</summary>
    public required double Days { get; init; }
    /// <summary>The level now, without the day's ups and downs.</summary>
    public double? Level { get; init; }
    public TrendLine? Line { get; init; }
    /// <summary>The ends of the 90 % range of the trend.</summary>
    public TrendLine? Steepest { get; init; }
    public TrendLine? Flattest { get; init; }
    public Crossing? Warning { get; init; }
    public Crossing? Error { get; init; }
    /// <summary>Limits further away are not forecast: a line drawn that far says nothing.</summary>
    public double HorizonDays { get; init; }
    public ForecastCheck? Check { get; init; }
}

/// <summary>
/// Forecasts when a slowly rising signal reaches its limits. Plain statistics that can be recalculated by hand, chosen to
/// survive outliers: the slope is the median of all slopes between two points (Theil-Sen, with Sen's confidence range), and
/// a trend counts only when the Mann-Kendall test finds it, allowing for days that resemble each other, and it is
/// larger than the scatter. Points measured with
/// different settings are never compared with each other, so a changed speed is not mistaken for wear.
/// </summary>
public static class Prognosis
{
    public const double MinimumDays = 3, MaximumHorizonDays = 180;
    private const int MinimumPoints = 8;
    private const double LongestLookBack = 56;

    /// <summary>A day's average, or that of a quarter of it. At is in days from now, so it is negative.</summary>
    private sealed record Day(double At, double Value, string Setup);

    private sealed record Fit(double Slope, double Low, double High, double Level, double LevelLow, double LevelHigh, double Scatter, bool Significant, double Span);

    public static Forecast Of(IReadOnlyList<ConditionPoint> points, DateTimeOffset now, double? warnAbove, double? errorAbove)
    {
        var usable = points.Where(p => p.At <= now && p.Hours > 0).OrderBy(p => p.At).ToList();
        var level = Level(usable, now);
        if (Best(usable, now) is not { } fit)
            return new Forecast { Trend = Trend.NotEnoughData, Days = usable.Count == 0 ? 0 : (now - usable[0].At).TotalDays, Level = level };

        var trend = !fit.Significant || Math.Abs(fit.Slope) * fit.Span <= 2 * fit.Scatter ? Trend.Steady : fit.Slope > 0 ? Trend.Rising : Trend.Falling;
        var result = new Forecast { Trend = trend, Days = fit.Span, Level = trend == Trend.Steady ? level : fit.Level, HorizonDays = Math.Min(MaximumHorizonDays, 3 * fit.Span) };
        if (trend != Trend.Rising) return result;
        return result with
        {
            Line = new TrendLine(fit.Level, fit.Slope), Steepest = new TrendLine(fit.LevelHigh, fit.High), Flattest = new TrendLine(fit.LevelLow, fit.Low),
            Warning = Cross(Severity.Warning, warnAbove), Error = Cross(Severity.Error, errorAbove), Check = Check(usable, now, fit),
        };

        Crossing? Cross(Severity severity, double? limit)
        {
            if (limit is not { } l) return null;
            DateTimeOffset At(double days) => now.AddDays(Math.Max(0, days));
            var days = (l - fit.Level) / fit.Slope;
            if (days > result.HorizonDays) return null;
            var latest = fit.Low > 0 ? (l - fit.LevelLow + fit.Scatter) / fit.Low : double.PositiveInfinity;
            return new Crossing(severity, l, At(days), At(Math.Min(days, (l - fit.LevelHigh - fit.Scatter) / fit.High)),
                latest <= MaximumHorizonDays ? At(Math.Max(days, latest)) : null);
        }
    }

    private static ForecastCheck? Check(List<ConditionPoint> points, DateTimeOffset now, Fit today)
    {
        var days = Math.Round(Math.Min(7, today.Span / 3));
        if (days < 1) return null;
        var then = now.AddDays(-days);
        return Best(points.Where(p => p.At <= then).ToList(), then) is { } fit ? new ForecastCheck(days, fit.Level + (fit.Significant ? fit.Slope * days : 0), today.Level) : null;
    }

    /// <summary>The level of the last three days with the newest settings.</summary>
    public static double? Level(IReadOnlyList<ConditionPoint> points, DateTimeOffset now)
    {
        if (points.Count == 0) return null;
        var newest = points.MaxBy(p => p.At);
        return Median([.. points.Where(p => p.Setup == newest.Setup && p.At >= newest.At.AddDays(-3) && p.At <= now).Select(p => p.Value)]);
    }

    private static Fit? Best(List<ConditionPoint> points, DateTimeOffset now)
    {
        points = [.. points.Where(p => p.At >= now.AddDays(-LongestLookBack))];
        if (points.Count == 0) return null;
        var span = (now - points[0].At).TotalDays;
        if (span < MinimumDays) return null;
        // Whole days, counted back from now, leave no trace of day and night. There are too few of them in a short history.
        var size = span >= 10 ? 1 : 0.25;
        var p = points.GroupBy(x => (Slot: Math.Floor((now - x.At).TotalDays / size), x.Setup)).Select(g =>
        {
            var hours = g.Sum(x => x.Hours);
            return new Day(g.Sum(x => (x.At - now).TotalDays * x.Hours) / hours, g.Sum(x => x.Value * x.Hours) / hours, g.Key.Setup);
        }).OrderBy(x => x.At).ToList();
        return p.Count < MinimumPoints ? null : Calculate([.. p.Skip(Turn(p))]);
    }

    /// <summary>
    /// Wear seldom starts on the first day and seldom goes on evenly. When two lines describe the days much better than
    /// one, only those since the turn tell where the signal is going. Returns the first of them.
    /// </summary>
    private static int Turn(List<Day> p)
    {
        var (best, turn) = (Misfit(p, 0, p.Count) * 0.5, 0);
        for (var i = 4; i <= p.Count - MinimumPoints && p[i].At <= -MinimumPoints + 1; i++)
            if (Misfit(p, 0, i) + Misfit(p, i, p.Count) is var two && two < best) (best, turn) = (two, i);
        return turn;
    }

    /// <summary>
    /// The squared distances of the days from the slope that fits them best. Each setting has a level of its own, so
    /// changing one neither looks like a turn nor hides one.
    /// </summary>
    private static double Misfit(List<Day> p, int from, int to)
    {
        double xx = 0, xy = 0, yy = 0;
        foreach (var group in p.Skip(from).Take(to - from).GroupBy(d => d.Setup))
        {
            double x = group.Average(d => d.At), y = group.Average(d => d.Value);
            foreach (var d in group) { var (dx, dy) = (d.At - x, d.Value - y); xx += dx * dx; xy += dx * dy; yy += dy * dy; }
        }
        return xx == 0 ? 0 : Math.Max(0, yy - xy * xy / xx);
    }

    private static Fit? Calculate(List<Day> p)
    {
        var span = -p[0].At;
        var slopes = new List<double>();
        double s = 0, variance = 0;
        foreach (var group in p.GroupBy(x => x.Setup).Select(g => g.ToList()))
        {
            double n = group.Count;
            variance += n * (n - 1) * (2 * n + 5) / 18;
            for (var i = 0; i < group.Count; i++)
                for (var k = i + 1; k < group.Count; k++)
                {
                    var difference = group[k].Value - group[i].Value;
                    s += Math.Sign(difference);
                    slopes.Add(difference / (group[k].At - group[i].At));
                }
        }
        if (slopes.Count < MinimumPoints) return null;
        slopes.Sort();
        var slope = Sorted(slopes);

        // The slope comes from all settings, the level from the newest ones only.
        var newest = p.Where(x => x.Setup == p[^1].Setup).ToList();
        double LevelFor(double slope) => Median([.. newest.Select(x => x.Value - slope * x.At)]);
        var level = LevelFor(slope);
        var residuals = newest.Select(x => x.Value - level - slope * x.At).ToList();

        // Load and weather move a value for days, so neighbouring points tell less than their number suggests.
        var squares = residuals.Sum(r => r * r);
        var kinship = residuals.Count < MinimumPoints || squares == 0 ? 0 : Math.Clamp(residuals.Zip(residuals.Skip(1), (x, y) => x * y).Sum() / squares, 0, 0.8);
        variance *= (1 + kinship) / (1 - kinship);
        var margin = 1.645 * Math.Sqrt(variance);
        double Rank(double r) => slopes[Math.Clamp((int)Math.Round(r), 0, slopes.Count - 1)];
        double low = Rank((slopes.Count - margin) / 2 - 1), high = Rank((slopes.Count + margin) / 2);
        var scatter = 1.4826 * Median([.. residuals.Select(Math.Abs)]);
        return new Fit(slope, low, high, level, LevelFor(low), LevelFor(high), scatter, variance > 0 && (Math.Abs(s) - 1) / Math.Sqrt(variance) > 2.576, span);
    }

    private static double Median(List<double> values) { values.Sort(); return Sorted(values); }
    private static double Sorted(List<double> values) => values.Count % 2 == 1 ? values[values.Count / 2] : (values[values.Count / 2 - 1] + values[values.Count / 2]) / 2;
}
