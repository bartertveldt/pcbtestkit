using System.Text.Json;
using System.Text.RegularExpressions;

namespace Mip.Domain;

public sealed record ValidationIssue(string Path, string Message);

public static partial class DefinitionValidator
{
    [GeneratedRegex("^[a-z0-9]+(-[a-z0-9]+)*$")]
    private static partial Regex Slug();

    [GeneratedRegex("^[a-z][A-Za-z0-9]*$")]
    private static partial Regex Key();

    /// <summary>Reads a definition strictly: unknown members, wrong types and missing members are errors.</summary>
    public static (MachineDefinition? Definition, IReadOnlyList<ValidationIssue> Issues) Read(string json)
    {
        try
        {
            var definition = JsonSerializer.Deserialize<MachineDefinition>(json, MipJson.Strict);
            return definition is null
                ? (null, [new ValidationIssue("$", "The definition is empty.")])
                : (definition, Validate(definition));
        }
        catch (JsonException e)
        {
            var message = e.Message.Split(" Path:")[0].Replace("Mip.Domain.", "", StringComparison.Ordinal);
            return (null, [new ValidationIssue(e.Path ?? "$", message)]);
        }
    }

    public static IReadOnlyList<ValidationIssue> Validate(MachineDefinition m)
    {
        var issues = new List<ValidationIssue>();
        void Add(string path, string message) => issues.Add(new ValidationIssue(path, message));
        void Text(string path, string? value, int max = 200)
        {
            if (string.IsNullOrWhiteSpace(value)) Add(path, "A value is required.");
            else if (value.Length > max) Add(path, $"At most {max} characters.");
        }
        void Id(string path, string value)
        {
            if (value.Length > 64 || !Slug().IsMatch(value))
                Add(path, "Use lower-case letters, digits and single dashes (at most 64 characters).");
        }
        void Unique(string path, IEnumerable<string> values, string what)
        {
            foreach (var g in values.GroupBy(v => v).Where(g => g.Count() > 1)) Add(path, $"The {what} '{g.Key}' is used more than once.");
        }

        if (m.SchemaVersion != 1) Add("$.schemaVersion", "Only schema version 1 is supported.");
        Id("$.id", m.Id);
        Text("$.name", m.Name); Text("$.manufacturer", m.Manufacturer); Text("$.model", m.Model); Text("$.serialNumber", m.SerialNumber);
        if (m.Components.Count is 0 or > 500) Add("$.components", "A machine has between 1 and 500 components.");
        if (m.Components.Count(c => c.Type == ComponentType.MainController) != 1)
            Add("$.components", "A machine has exactly one component of type 'main-controller'.");
        Unique("$.components", m.Components.Select(c => c.Id), "component ID");

        var byId = m.Components.GroupBy(c => c.Id).ToDictionary(g => g.Key, g => g.First());
        for (var i = 0; i < m.Components.Count; i++)
        {
            var c = m.Components[i];
            var p = $"$.components[{i}]";
            Id($"{p}.id", c.Id);
            Text($"{p}.name", c.Name); Text($"{p}.manufacturer", c.Manufacturer); Text($"{p}.model", c.Model);
            Text($"{p}.serialNumber", c.SerialNumber); Text($"{p}.hardwareRevision", c.HardwareRevision, 32);
            if (!SemanticVersion.TryParse(c.FirmwareVersion, out _)) Add($"{p}.firmwareVersion", "Expected major.minor.patch.");
            if (c.ParentId is not null && !byId.ContainsKey(c.ParentId)) Add($"{p}.parentId", $"There is no component '{c.ParentId}'.");
            else if (HasCycle(c, byId)) Add($"{p}.parentId", "The hierarchy has a cycle.");

            for (var d = 0; d < c.Dependencies.Count; d++)
            {
                var target = c.Dependencies[d].ComponentId;
                if (target == c.Id) Add($"{p}.dependencies[{d}]", "A component cannot depend on itself.");
                else if (!byId.ContainsKey(target)) Add($"{p}.dependencies[{d}]", $"There is no component '{target}'.");
            }
            for (var d = 0; d < c.Documentation.Count; d++)
            {
                Text($"{p}.documentation[{d}].title", c.Documentation[d].Title);
                if (!Uri.TryCreate(c.Documentation[d].Url, UriKind.Absolute, out var uri) || uri.Scheme is not ("https" or "http"))
                    Add($"{p}.documentation[{d}].url", "Expected an http(s) URL.");
            }

            Unique($"{p}.configuration", c.Configuration.Select(x => x.Key), "parameter");
            for (var k = 0; k < c.Configuration.Count; k++)
            {
                var param = c.Configuration[k];
                var pp = $"{p}.configuration[{k}]";
                if (!Key().IsMatch(param.Key)) Add($"{pp}.key", "Use camelCase letters and digits.");
                Text($"{pp}.name", param.Name);
                if (param.Min > param.Max) Add($"{pp}.min", "The minimum is above the maximum.");
                if (param.Type == ParameterType.Choice && param.Options is not { Count: > 0 }) Add($"{pp}.options", "A choice needs options.");
                else if (ConfigurationValidator.Check(param, param.Default) is { } problem) Add($"{pp}.default", problem);
            }

            Unique($"{p}.telemetry", c.Telemetry.Select(x => x.Key), "signal");
            for (var k = 0; k < c.Telemetry.Count; k++)
            {
                var s = c.Telemetry[k];
                if (!Key().IsMatch(s.Key)) Add($"{p}.telemetry[{k}].key", "Use camelCase letters and digits.");
                if (s.WarnAbove > s.ErrorAbove) Add($"{p}.telemetry[{k}].warnAbove", "The warning limit is above the error limit.");
                if (s.SetpointKey is not null && c.Configuration.All(x => x.Key != s.SetpointKey))
                    Add($"{p}.telemetry[{k}].setpointKey", $"There is no parameter '{s.SetpointKey}'.");
            }

            Unique($"{p}.maintenance", c.Maintenance.Select(x => x.Id), "task");
            for (var k = 0; k < c.Maintenance.Count; k++)
            {
                var t = c.Maintenance[k];
                var tp = $"{p}.maintenance[{k}]";
                Id($"{tp}.id", t.Id);
                Text($"{tp}.name", t.Name);
                foreach (var key in t.Signals.Where(key => c.Telemetry.All(x => x.Key != key))) Add($"{tp}.signals", $"There is no signal '{key}'.");
                if (t.Signals.Count == 0 && t.EveryRunningHours is null) Add(tp, "Name the running hours after which the work is due, signals that show the wear, or both.");
                if (t.EveryRunningHours is <= 0) Add($"{tp}.everyRunningHours", "Expected more than zero.");
                if (t.DurationMinutes is <= 0) Add($"{tp}.durationMinutes", "Expected more than zero.");
            }

            Unique($"{p}.capabilities", c.Capabilities.Select(x => x.Id), "capability");
            for (var k = 0; k < c.Capabilities.Count; k++) ValidateCapability(c, c.Capabilities[k], $"{p}.capabilities[{k}]", Add);
        }

        Unique("$.capabilities", m.Capabilities.Select(x => x.Id), "capability");
        for (var i = 0; i < m.Capabilities.Count; i++)
        {
            var rule = m.Capabilities[i];
            var p = $"$.capabilities[{i}]";
            Text($"{p}.id", rule.Id); Text($"{p}.name", rule.Name);
            if (rule.Inputs.Count == 0) Add($"{p}.inputs", "A machine capability needs at least one input.");
            for (var k = 0; k < rule.Inputs.Count; k++)
            {
                var input = rule.Inputs[k];
                var capability = byId.GetValueOrDefault(input.ComponentId)?.Capabilities.FirstOrDefault(x => x.Id == input.CapabilityId);
                if (capability is null) Add($"{p}.inputs[{k}]", $"There is no capability '{input.CapabilityId}' on component '{input.ComponentId}'.");
                else if (rule.Rule != AggregationRule.All && capability.Kind != CapabilityKind.Range)
                    Add($"{p}.inputs[{k}]", $"The rule '{rule.Rule.ToString().ToLowerInvariant()}' needs range capabilities.");
                if (!(input.Factor > 0)) Add($"{p}.inputs[{k}].factor", "The factor must be above zero.");
            }
        }
        return issues;
    }

    private static void ValidateCapability(ComponentDefinition c, CapabilityDefinition cap, string p, Action<string, string> add)
    {
        if (string.IsNullOrWhiteSpace(cap.Id)) add($"{p}.id", "A value is required.");
        if (string.IsNullOrWhiteSpace(cap.Name)) add($"{p}.name", "A value is required.");
        if (cap.Kind == CapabilityKind.Range && !(cap.HardwareMax > 0)) add($"{p}.hardwareMax", "A range capability needs a hardware limit above zero.");
        if (cap.WarningDerating is < 0 or > 1) add($"{p}.warningDerating", "Expected a share between 0 and 1.");
        for (var f = 0; f < cap.Firmware.Count; f++)
            if (!VersionRange.TryParse(cap.Firmware[f].Versions, out _)) add($"{p}.firmware[{f}].versions", "Expected a range such as '>=2.0.0 <3.0.0'.");
        if (cap.ConfigurationKey is null) return;
        var parameter = c.Configuration.FirstOrDefault(x => x.Key == cap.ConfigurationKey);
        var expected = cap.Kind == CapabilityKind.Range ? ParameterType.Number : ParameterType.Boolean;
        if (parameter is null) add($"{p}.configurationKey", $"There is no parameter '{cap.ConfigurationKey}'.");
        else if (parameter.Type != expected) add($"{p}.configurationKey", $"'{cap.ConfigurationKey}' must be a {expected.ToString().ToLowerInvariant()} parameter.");
    }

    private static bool HasCycle(ComponentDefinition start, Dictionary<string, ComponentDefinition> byId)
    {
        var seen = new HashSet<string>();
        for (var c = start; c is not null; c = c.ParentId is null ? null : byId.GetValueOrDefault(c.ParentId))
            if (!seen.Add(c.Id)) return true;
        return false;
    }
}
