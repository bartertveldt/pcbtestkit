using Mip.Domain;

namespace Mip.Application;

/// <summary>Expected failures that the API turns into problem responses.</summary>
public abstract class ApplicationProblem(string message) : Exception(message);

public sealed class NotFoundProblem(string what) : ApplicationProblem($"{what} was not found.");
public sealed class ConflictProblem(string message) : ApplicationProblem(message);
public sealed class ValidationProblem(IReadOnlyList<ValidationIssue> issues) : ApplicationProblem("The request is not valid.")
{
    public IReadOnlyList<ValidationIssue> Issues { get; } = issues;
    public ValidationProblem(string path, string message) : this([new ValidationIssue(path, message)]) { }
}
