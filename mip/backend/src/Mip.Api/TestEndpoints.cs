using System.ComponentModel;
using System.Text.Json.Nodes;
using Mip.Application.Files;
using Mip.Application.Security;

namespace Mip.Api;

public sealed record MeasurementRequest([property: Description("Measured voltage by net name")] Dictionary<string, double> Voltages, string? Note);

public static class TestEndpoints
{
    public static void Map(RouteGroupBuilder g)
    {
        g.MapPost("/test-records", async (JsonObject result, int? utcOffsetMinutes, TestRecords tests, HttpContext c, CancellationToken ct) =>
                TypedResults.Ok(await tests.ImportAsync(result, TimeSpan.FromMinutes(Math.Clamp(utcOffsetMinutes ?? 0, -10_000, 10_000)), c.Actor(), ct)))
            .RequireAuthorization(Permissions.WriteFiles).WithMetadata(new Endpoints.RequestSize(4 * 1024 * 1024))
            .WithSummary("Add the result of a production test").WithDescription("The body is a result file of PCB TestKit's test runner, unchanged. Its time is local: utcOffsetMinutes says where. Sending the same file again changes nothing.");
        g.MapGet("/machines/{machineId}/components/{componentId}/test-records", (string machineId, string componentId, TestRecords tests) => TypedResults.Ok(tests.Of(machineId, componentId)))
            .RequireAuthorization(Permissions.ReadFiles).WithSummary("Everything measured on the unit that is installed now, newest first").WithDescription("Found through the serial number the device reports.");
        g.MapPost("/machines/{machineId}/files/{fileId}/versions/{version:int}/measurements", async (string machineId, string fileId, int version, MeasurementRequest r, TestRecords tests, HttpContext c, CancellationToken ct) =>
                TypedResults.Ok(await tests.MeasureAsync(machineId, fileId, version, r.Voltages, r.Note, c.Actor(), ct)))
            .RequireAuthorization(Permissions.MeasureBoards).WithSummary("Record voltages measured at the test points of an installed board");
    }
}
