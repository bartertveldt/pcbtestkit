using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading.Channels;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using Mip.Application.Audit;
using Mip.Application.Machines;
using Mip.Application.Twins;
using Mip.Domain;

namespace Mip.Application.Operations;

/// <summary>Requests changes on devices. Every request is validated, audited, and tracked until the device reports the outcome.</summary>
public sealed class OperationService(DefinitionService definitions, MachineQueries queries, OperationRegistry registry, IOperationStore store,
    ITwinRepository twins, TwinStore state, FirmwareCatalog catalog, AuditLog audit, TimeProvider time)
{
    public Task<IReadOnlyList<Operation>> QueryAsync(OperationQuery query, CancellationToken ct) => store.QueryAsync(query, ct);

    public async Task<Operation> ChangeConfigurationAsync(string machineId, string componentId, IReadOnlyDictionary<string, JsonNode?> values, string reason, Actor actor, CancellationToken ct)
    {
        var (_, component) = definitions.GetComponent(machineId, componentId);
        RequireReason(reason);
        var issues = ConfigurationValidator.Validate(component, values);
        if (issues.Count > 0)
        {
            await audit.WriteAsync(actor, "configuration.change", AuditOutcome.Rejected, $"Rejected an invalid configuration for {component.Name}.", machineId, componentId,
                new JsonObject { ["problems"] = new JsonArray([.. issues.Select(i => (JsonNode)$"{i.Path}: {i.Message}")]) }, ct);
            throw new ValidationProblem(issues);
        }
        var reported = queries.GetComponent(machineId, componentId).Configuration.ToDictionary(p => p.Definition.Key, p => p.Reported);
        var before = new JsonObject(values.Keys.Select(k => KeyValuePair.Create(k, reported[k]?.DeepClone())));
        var requested = new JsonObject(values.Select(v => KeyValuePair.Create(v.Key, v.Value?.DeepClone())));
        var operation = New(OperationKind.ConfigurationChange, machineId, componentId, reason, actor) with { Before = before, Requested = requested };
        return await StartAsync(operation, "configuration.change", $"Requested a configuration change of {component.Name}.",
            new JsonObject { ["before"] = before.DeepClone(), ["requested"] = requested.DeepClone(), ["reason"] = reason },
            TwinFeatures.Configuration, new JsonObject { ["values"] = requested.DeepClone(), ["operationId"] = operation.Id }, actor, ct);
    }

    public async Task<Operation> UpdateFirmwareAsync(string machineId, string componentId, string version, string reason, Actor actor, CancellationToken ct)
    {
        var (machine, component) = definitions.GetComponent(machineId, componentId);
        RequireReason(reason);
        var view = queries.GetComponent(machineId, componentId);
        var current = view.Firmware.ReportedVersion ?? throw new ConflictProblem("The component has not reported its firmware version yet.");
        var release = catalog.Releases.FirstOrDefault(r => r.Manufacturer == component.Manufacturer && r.Model == component.Model && r.Version == version)
            ?? throw new NotFoundProblem($"Firmware {version} for {component.Manufacturer} {component.Model}");
        var reasons = FirmwareCompatibility.Check(release, machine.Definition, component, view.Identity?.HardwareRevision ?? component.HardwareRevision, current,
            other => queries.RunningVersion(machineId, other)).ToList();
        if (version == current) reasons.Add($"The component already runs {version}.");
        if (view.Status.Connectivity != Connectivity.Online || view.Freshness.Stale) reasons.Add("The component is not connected.");
        if (view.IdentityMismatch) reasons.Add("The component's identity is not confirmed (see the replacement warning).");
        if (reasons.Count > 0)
        {
            await audit.WriteAsync(actor, "firmware.update", AuditOutcome.Rejected, $"Refused firmware {version} for {component.Name}.", machineId, componentId,
                new JsonObject { ["reasons"] = new JsonArray([.. reasons.Select(r => (JsonNode)r)]) }, ct);
            throw new ValidationProblem([.. reasons.Select(r => new ValidationIssue("version", r))]);
        }
        var sha256 = FirmwareCompatibility.Sha256(FirmwareCompatibility.SimulatedImage(release.Manufacturer, release.Model, release.Version));
        var operation = New(OperationKind.FirmwareUpdate, machineId, componentId, reason, actor) with { FromVersion = current, ToVersion = version };
        return await StartAsync(operation, "firmware.update", $"Requested firmware {version} for {component.Name} (simulated update).",
            new JsonObject { ["from"] = current, ["to"] = version, ["sha256"] = sha256, ["reason"] = reason, ["simulated"] = true }, TwinFeatures.Firmware,
            JsonSerializer.SerializeToNode(new DesiredFirmware { Version = version, OperationId = operation.Id, Sha256 = sha256 }, MipJson.Options)!.AsObject(), actor, ct);
    }

    /// <summary>
    /// Accepts the hardware a component reports as the registered one, by saving a new version of the definition. The engineer
    /// names the serial number, so that only the part they looked at is accepted.
    /// </summary>
    public async Task<DefinitionVersion> ConfirmReplacementAsync(string machineId, string componentId, string serialNumber, string reason, Actor actor, CancellationToken ct)
    {
        var (machine, component) = definitions.GetComponent(machineId, componentId);
        RequireReason(reason);
        var view = queries.GetComponent(machineId, componentId);
        if (!view.IdentityMismatch || view.Identity is null) throw new ConflictProblem("The component reports the registered hardware; there is nothing to confirm.");
        if (view.Identity.SerialNumber != serialNumber)
            throw new ConflictProblem($"The component now reports serial number {view.Identity.SerialNumber}, not {serialNumber}.");
        if (view.Identity.Manufacturer != component.Manufacturer || view.Identity.Model != component.Model)
            throw new ConflictProblem($"The device is a {view.Identity.Manufacturer} {view.Identity.Model}. Change the machine definition instead.");
        await audit.WriteAsync(actor, "component.replace", AuditOutcome.Succeeded, $"Confirmed the replacement of {component.Name}: {component.SerialNumber} by {serialNumber}.",
            machineId, componentId, new JsonObject
            {
                ["before"] = new JsonObject { ["serialNumber"] = component.SerialNumber, ["hardwareRevision"] = component.HardwareRevision },
                ["after"] = new JsonObject { ["serialNumber"] = serialNumber, ["hardwareRevision"] = view.Identity.HardwareRevision }, ["reason"] = reason,
            }, ct);
        var changed = machine.Definition with
        {
            Components = [.. machine.Definition.Components.Select(c => c.Id != componentId ? c
                : c with { SerialNumber = serialNumber, HardwareRevision = view.Identity.HardwareRevision })],
        };
        return await definitions.SaveAsync(changed, machine.Version, $"Replacement of {component.Name}: {reason}", actor, ct);
    }

    private static void RequireReason(string reason)
    {
        if (string.IsNullOrWhiteSpace(reason) || reason.Length > 500) throw new ValidationProblem("reason", "Give a reason of at most 500 characters.");
    }

    private Operation New(OperationKind kind, string machineId, string componentId, string reason, Actor actor)
    {
        var now = time.GetUtcNow();
        return new Operation
        {
            Id = Guid.CreateVersion7().ToString("N"), Kind = kind, MachineId = machineId, ComponentId = componentId, RequestedBy = actor.Name, RequestedAt = now,
            Reason = reason, Status = OperationStatus.Requested, UpdatedAt = now,
            Steps = [new OperationStep(OperationStatus.Requested, now, actor.Name, "Requested.")],
        };
    }

    private async Task<Operation> StartAsync(Operation operation, string action, string summary, JsonObject details, string feature, JsonObject desired, Actor actor, CancellationToken ct)
    {
        if (state.Link.State != TwinLinkState.Connected)
        {
            await audit.WriteAsync(actor, action, AuditOutcome.Rejected, "Refused: the twin backend is unavailable.", operation.MachineId, operation.ComponentId, details, ct);
            throw new TwinUnavailableException("The twin backend is unavailable. Nothing was sent to the device.");
        }
        details["operationId"] = operation.Id;
        if (!registry.TryStart(operation)) throw new ConflictProblem("Another request to this component is still in progress.");
        var sending = false;
        try
        {
            await audit.WriteAsync(actor, action, AuditOutcome.Succeeded, summary, operation.MachineId, operation.ComponentId, details, ct);
            await store.SaveAsync(operation, ct);
            sending = true;
            await twins.MergeDesiredAsync(DeviceId.For(operation.MachineId, operation.ComponentId), feature, desired, ct);
        }
        catch (Exception e)
        {
            // Without an answer the twin may have stored the request all the same. Only a refusal is certain.
            var unknown = sending && e is not TwinRejectedException;
            var problem = e is TwinUnavailableException or TwinRejectedException ? e.Message : "An internal error occurred.";
            var ended = registry.Update(operation.Id, o => o.Status != OperationStatus.Requested ? null
                : unknown ? Step(o, OperationStatus.TimedOut, "system", $"The twin backend did not confirm the request, so it may still reach the device. {problem}")
                : Step(o, OperationStatus.Failed, "system", $"Not sent: {problem}"));
            if (ended is not null)
            {
                await store.SaveAsync(ended, CancellationToken.None);
                await audit.WriteAsync(actor, operation.Kind == OperationKind.FirmwareUpdate ? "firmware.result" : "configuration.result", AuditOutcome.Failed,
                    ended.Steps[^1].Message, operation.MachineId, operation.ComponentId, new JsonObject { ["operationId"] = operation.Id }, CancellationToken.None);
            }
            throw;
        }
        // The device may already have answered by now; then its report counts.
        var accepted = registry.Update(operation.Id, o => o.Status != OperationStatus.Requested ? null
            : Step(o, OperationStatus.AcceptedByTwin, "twin", "The desired state is stored in the digital twin. The device has not confirmed yet."));
        if (accepted is not null) await store.SaveAsync(accepted, CancellationToken.None);
        return accepted ?? registry.Find(operation.Id) ?? operation;
    }

    private Operation Step(Operation o, OperationStatus status, string source, string message)
    {
        var now = time.GetUtcNow();
        return o with { Status = status, UpdatedAt = now, Steps = [.. o.Steps, new OperationStep(status, now, source, message)] };
    }
}

/// <summary>Follows what devices report about operations, and marks the ones that got no answer.</summary>
public sealed partial class OperationTracker(TwinStore twins, OperationRegistry registry, IOperationStore store, AuditLog audit, TimeProvider time, ILogger<OperationTracker> logger) : BackgroundService
{
    /// <summary>How long an online device may stay silent about an operation.</summary>
    public static readonly TimeSpan Timeout = TimeSpan.FromSeconds(60);

    private readonly Channel<Operation> _changed = Channel.CreateUnbounded<Operation>(new UnboundedChannelOptions { SingleReader = true });

    public override async Task StartAsync(CancellationToken cancellationToken)
    {
        foreach (var o in await store.LoadOpenAsync(cancellationToken)) registry.Restore(o);
        twins.Changed += OnTwinChanged;
        foreach (var id in twins.DeviceIds) if (twins.Find(id) is { } twin) Follow(twin);
        await base.StartAsync(cancellationToken);
    }

    public override Task StopAsync(CancellationToken cancellationToken)
    {
        twins.Changed -= OnTwinChanged;
        return base.StopAsync(cancellationToken);
    }

    private void OnTwinChanged(TwinChange change)
    {
        if (change.Features.Count == 0 || change.Features.Contains(TwinFeatures.Execution)) Follow(change.Twin);
    }

    private void Follow(DeviceTwin twin)
    {
        if (twin.Execution is not { } report) return;
        var updated = registry.Update(report.OperationId, o =>
        {
            // Only the component an operation is meant for can report on it.
            if (DeviceId.For(o.MachineId, o.ComponentId) != twin.DeviceId) return null;
            if (o.Phase == report.Phase && o.Progress == report.Progress && o.Status != OperationStatus.TimedOut) return null;
            var status = report.Phase switch
            {
                ExecutionPhase.Received => OperationStatus.Acknowledged,
                ExecutionPhase.Succeeded => OperationStatus.Succeeded,
                ExecutionPhase.Failed => OperationStatus.Failed,
                _ => OperationStatus.Executing,
            };
            var now = time.GetUtcNow();
            var newStep = o.Phase != report.Phase || o.Status != status;
            return o with
            {
                Status = status, Phase = report.Phase, Progress = report.Progress, UpdatedAt = now,
                Checksum = report.Checksum == ChecksumResult.NotChecked ? o.Checksum : report.Checksum,
                Steps = newStep ? [.. o.Steps, new OperationStep(status, now, $"device:{twin.DeviceId}", report.Message ?? report.Phase.ToString())] : o.Steps,
            };
        });
        if (updated is not null) _changed.Writer.TryWrite(updated);
    }

    protected override Task ExecuteAsync(CancellationToken stoppingToken) => Task.WhenAll(PersistAsync(stoppingToken), SweepAsync(stoppingToken));

    private async Task PersistAsync(CancellationToken ct)
    {
        try
        {
            await foreach (var o in _changed.Reader.ReadAllAsync(ct))
            {
                try
                {
                    await store.SaveAsync(o, ct);
                    if (o.IsFinished || o.Status == OperationStatus.TimedOut)
                        await audit.WriteAsync(new Actor(o.Steps[^1].Source, null), o.Kind == OperationKind.FirmwareUpdate ? "firmware.result" : "configuration.result",
                            o.Status == OperationStatus.Succeeded ? AuditOutcome.Succeeded : AuditOutcome.Failed, o.Steps[^1].Message, o.MachineId, o.ComponentId,
                            new JsonObject { ["operationId"] = o.Id, ["checksum"] = JsonSerializer.SerializeToNode(o.Checksum, MipJson.Options) }, ct);
                }
                catch (Exception e) when (e is not OperationCanceledException) { LogSaveFailed(e, o.Id); }
            }
        }
        catch (OperationCanceledException) { }
    }

    private async Task SweepAsync(CancellationToken ct)
    {
        while (!ct.IsCancellationRequested)
        {
            Sweep();
            await Task.Delay(TimeSpan.FromSeconds(5), time, ct).ConfigureAwait(ConfigureAwaitOptions.SuppressThrowing);
        }
    }

    /// <summary>An operation on a disconnected device waits; only a device that is online and silent has timed out.</summary>
    public void Sweep()
    {
        if (twins.Link.State != TwinLinkState.Connected) return;
        foreach (var open in registry.Open.Where(o => o.IsActive))
        {
            if (twins.Find(DeviceId.For(open.MachineId, open.ComponentId))?.Status?.Connectivity != Connectivity.Online) continue;
            if (twins.Find(open.MachineId)?.Agent?.Connected != true) continue;
            var updated = registry.Update(open.Id, o =>
            {
                var now = time.GetUtcNow();
                if (!o.IsActive || now - o.UpdatedAt < Timeout) return null;
                return o with
                {
                    Status = OperationStatus.TimedOut, UpdatedAt = now,
                    Steps = [.. o.Steps, new OperationStep(OperationStatus.TimedOut, now, "system", "The device is online but did not report the outcome in time. The outcome is unknown.")],
                };
            });
            if (updated is not null) _changed.Writer.TryWrite(updated);
        }
    }

    [LoggerMessage(LogLevel.Error, "Could not store the progress of operation {OperationId}")]
    private partial void LogSaveFailed(Exception e, string operationId);
}
