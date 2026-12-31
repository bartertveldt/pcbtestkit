using Mip.Application.Maintenance;
using Mip.Application.Security;

namespace Mip.Api;

public static class MaintenanceEndpoints
{
    public static void Map(RouteGroupBuilder g)
    {
        g.MapGet("/maintenance", (MaintenanceService m) => TypedResults.Ok(m.AllJobs())).RequireAuthorization(Permissions.ReadMachines)
            .WithSummary("Work that is coming up on all machines, most urgent first");
        g.MapGet("/machines/{machineId}/maintenance", (string machineId, MaintenanceService m) => TypedResults.Ok(m.Plan(machineId))).RequireAuthorization(Permissions.ReadMachines)
            .WithSummary("Work that is coming up on a machine, and work that was done")
            .WithDescription("Forecasts are statistics on hourly averages: they say when a limit is reached if a trend goes on, not that it will.");
        g.MapGet("/machines/{machineId}/components/{componentId}/condition", (string machineId, string componentId, MaintenanceService m) => TypedResults.Ok(m.Condition(machineId, componentId)))
            .RequireAuthorization(Permissions.ReadMachines).WithSummary("A component's condition over the last 60 days, with a forecast per signal");
        g.MapPost("/machines/{machineId}/components/{componentId}/maintenance", async (string machineId, string componentId, WorkDone work, MaintenanceService m, HttpContext c, CancellationToken ct) =>
                TypedResults.Created($"/api/v1/machines/{machineId}/maintenance", await m.RecordAsync(machineId, componentId, work, c.Actor(), ct)))
            .RequireAuthorization(Permissions.RecordMaintenance).WithSummary("Record work that was done")
            .WithDescription("Name one of the component's tasks, or describe other work and the signals it should have improved. Their trend starts again. Nothing is sent to the machine.");
    }
}
