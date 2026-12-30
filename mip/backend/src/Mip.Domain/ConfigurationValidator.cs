using System.Globalization;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Mip.Domain;

public static class ConfigurationValidator
{
    /// <summary>The problem with one value, or null when it is valid.</summary>
    public static string? Check(ConfigurationParameter parameter, JsonNode? value)
    {
        if (value is not JsonValue v) return "A single value is required.";
        switch (parameter.Type)
        {
            case ParameterType.Number:
                if (AsNumber(v) is not { } number) return "Expected a number.";
                if (number < parameter.Min) return $"At least {Format(parameter.Min.Value)} {parameter.Unit}".TrimEnd() + ".";
                if (number > parameter.Max) return $"At most {Format(parameter.Max.Value)} {parameter.Unit}".TrimEnd() + ".";
                return null;
            case ParameterType.Boolean:
                return v.GetValueKind() is JsonValueKind.True or JsonValueKind.False ? null : "Expected true or false.";
            default:
                return v.GetValueKind() == JsonValueKind.String && parameter.Options?.Contains(v.GetValue<string>()) == true
                    ? null : $"Expected one of: {string.Join(", ", parameter.Options ?? [])}.";
        }
    }

    /// <summary>Checks a set of changes against the component's parameters and its hardware limits.</summary>
    public static IReadOnlyList<ValidationIssue> Validate(ComponentDefinition component, IReadOnlyDictionary<string, JsonNode?> changes)
    {
        var issues = new List<ValidationIssue>();
        if (changes.Count == 0) issues.Add(new ValidationIssue("values", "There is nothing to change."));
        foreach (var (key, value) in changes)
        {
            var parameter = component.Configuration.FirstOrDefault(p => p.Key == key);
            var problem = parameter switch
            {
                null => "This component has no such parameter.",
                { ReadOnly: true } => "This parameter is read-only.",
                _ => Check(parameter, value),
            };
            if (problem is null && component.Capabilities.FirstOrDefault(c => c.ConfigurationKey == key && c.Kind == CapabilityKind.Range)
                    is { HardwareMax: { } max } capability && AsNumber((JsonValue)value!) > max)
                problem = $"The hardware limit of '{capability.Name}' is {Format(max)} {capability.Unit}".TrimEnd() + ".";
            if (problem is not null) issues.Add(new ValidationIssue($"values.{key}", problem));
        }
        return issues;
    }

    public static double? AsNumber(JsonValue value)
    {
        if (value.GetValueKind() != JsonValueKind.Number) return null;
        if (value.TryGetValue<double>(out var d)) return d;
        // Values built in code keep their CLR type; go through JSON for all others.
        return double.Parse(value.ToJsonString(), CultureInfo.InvariantCulture);
    }

    private static string Format(double value) => value.ToString("0.###", CultureInfo.InvariantCulture);
}
