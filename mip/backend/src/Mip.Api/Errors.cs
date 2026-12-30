using Microsoft.AspNetCore.Diagnostics;
using Mip.Application;
using Mip.Application.Twins;
using Mip.Domain;

namespace Mip.Api;

/// <summary>Turns expected failures into RFC 9457 problem responses. Unexpected ones stay a bare 500: details go to the log.</summary>
public sealed class ErrorHandler(IProblemDetailsService problems) : IExceptionHandler
{
    public async ValueTask<bool> TryHandleAsync(HttpContext context, Exception exception, CancellationToken ct)
    {
        var (status, title) = exception switch
        {
            NotFoundProblem => (404, "Not found"),
            ConflictProblem => (409, "Conflict"),
            ValidationProblem => (422, "Not valid"),
            BadHttpRequestException e => (e.StatusCode, "Malformed request"),
            TwinUnavailableException => (503, "Digital twin unavailable"),
            TwinRejectedException => (502, "Digital twin refused the request"),
            _ => (500, "Internal error"),
        };
        context.Response.StatusCode = status;
        IReadOnlyList<ValidationIssue>? issues = (exception as ValidationProblem)?.Issues;
        return await problems.TryWriteAsync(new ProblemDetailsContext
        {
            HttpContext = context,
            ProblemDetails =
            {
                Status = status, Title = title, Detail = status == 500 ? "The request could not be completed." : exception is BadHttpRequestException { InnerException: { } inner } ? inner.Message.Split(" Path:")[0] : exception.Message,
                Extensions = { ["issues"] = issues },
            },
        });
    }
}
