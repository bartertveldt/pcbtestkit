using System.Text.Json.Nodes;
using Mip.Application.Audit;
using Mip.Application.Twins;
using Mip.Domain;

namespace Mip.Application.Machines;

public sealed record ScenarioInfo(string Id, string Name, string Description);

/// <summary>Triggers scenarios on simulated components. Refuses components that are not simulated: this is not a way to control machines.</summary>
public sealed class SimulationService(DefinitionService definitions, ITwinRepository twins, AuditLog audit)
{
    public const string MessageSubject = "simulate";

    public static readonly IReadOnlyList<ScenarioInfo> Scenarios =
    [
        new("disconnect", "Disconnect", "The device stops answering. Requests wait until it returns."),
        new("reconnect", "Reconnect", "The device answers again; faults stay."),
        new("temperature-warning", "Temperature warning", "The temperature rises above the warning limit and performance is derated."),
        new("fault", "Device failure", "The device reports an internal fault; what depends on it stops."),
        new("recover", "Recover", "Clears faults and overheating, and reconnects the device."),
        new("replace-component", "Replace component", "Another unit with a new serial number and default settings takes its place."),
        new("local-configuration-change", "Change configuration locally", "Someone changes a parameter at the device itself, so it drifts from the requested one."),
        new("corrupt-next-firmware", "Corrupt next firmware image", "The next update fails its checksum and is not installed."),
    ];

    public async Task RunAsync(string machineId, string componentId, string scenario, Actor actor, CancellationToken ct)
    {
        var (_, component) = definitions.GetComponent(machineId, componentId);
        if (Scenarios.All(s => s.Id != scenario)) throw new ValidationProblem("scenario", $"Expected one of: {string.Join(", ", Scenarios.Select(s => s.Id))}.");
        if (!component.Simulated) throw new ConflictProblem("The component is not simulated.");
        await audit.WriteAsync(actor, "simulation.run", AuditOutcome.Succeeded, $"Started the scenario '{scenario}' on {component.Name}.", machineId, componentId, ct: ct);
        await twins.SendMessageAsync(DeviceId.For(machineId, componentId), MessageSubject, new JsonObject { ["scenario"] = scenario }, ct);
    }
}
