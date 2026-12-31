using System.Text.Json.Nodes;
using Mip.Application.Maintenance;
using Mip.Application.Operations;
using Mip.Application.Twins;
using Mip.Domain;

namespace Mip.Application.Machines;

/// <summary>Combines definitions, twins, the firmware catalogue and operations into what clients see. Only reads.</summary>
public sealed class MachineQueries(DefinitionService definitions, TwinStore store, ITwinRepository twins, FirmwareCatalog catalog, OperationRegistry operations, ConditionHistory conditions, TimeProvider time)
{
    public static readonly TimeSpan ReportTimeout = TimeSpan.FromSeconds(30);

    public async Task<IReadOnlyList<MachineSummary>> ListAsync(string? search, CancellationToken ct)
    {
        var all = definitions.All;
        if (!string.IsNullOrWhiteSpace(search))
        {
            HashSet<string> hits;
            try { hits = (await twins.SearchMachinesAsync(search.Trim(), ct)).ToHashSet(); }
            catch (TwinUnavailableException)
            {
                // The search still has to work while the twin backend is down.
                hits = all.Select(v => v.Definition).Where(m => new[] { m.Id, m.Name, m.Model, m.SerialNumber, m.Location ?? "" }
                    .Any(t => t.Contains(search.Trim(), StringComparison.OrdinalIgnoreCase))).Select(m => m.Id).ToHashSet();
            }
            all = all.Where(v => hits.Contains(v.Definition.Id)).ToList();
        }
        return all.Select(v => GetMachine(v.Definition.Id).Summary).ToList();
    }

    public MachineView GetMachine(string machineId)
    {
        var version = definitions.Get(machineId);
        var m = version.Definition;
        var components = m.Components.Select(c => View(m, c)).ToList();
        var agent = store.Find(m.Id);
        var freshness = MachineFreshness(agent);
        var online = components.Count(c => c.Status.Connectivity == Connectivity.Online);
        var controller = components.Single(c => c.Type == ComponentType.MainController);
        var health = components.Max(c => c.Status.Connectivity == Connectivity.Offline ? HealthState.Error : c.Status.Health);

        return new MachineView
        {
            Components = components,
            Warnings = Warnings(components, freshness),
            Summary = new MachineSummary
            {
                Id = m.Id, Name = m.Name, Manufacturer = m.Manufacturer, Model = m.Model, SerialNumber = m.SerialNumber, Location = m.Location,
                Description = m.Description, Simulated = m.Simulated, DefinitionVersion = version.Version,
                SoftwareVersion = controller.Firmware.ReportedVersion,
                Connectivity = freshness.Reason switch
                {
                    StaleReason.TwinBackendUnavailable or StaleReason.NeverReported => MachineConnectivity.Unknown,
                    StaleReason.AgentOffline => MachineConnectivity.Offline,
                    _ => online == components.Count ? MachineConnectivity.Online : online == 0 ? MachineConnectivity.Offline : MachineConnectivity.Partial,
                },
                Operational = components.Any(c => c.Status.Operational == OperationalState.Fault) ? OperationalState.Fault : controller.Status.Operational,
                Health = health, ComponentCount = components.Count, ComponentsOnline = online,
                ComponentsWithWarnings = components.Count(c => c.Status.Health == HealthState.Warning),
                ComponentsWithErrors = components.Count(c => c.Status.Health == HealthState.Error || c.Status.Connectivity == Connectivity.Offline),
                UpdatesAvailable = components.Count(c => c.Firmware.Assessment.Status == CompatibilityStatus.Compatible),
                Freshness = freshness,
            },
        };
    }

    public ComponentView GetComponent(string machineId, string componentId)
    {
        var (machine, component) = definitions.GetComponent(machineId, componentId);
        return View(machine.Definition, component);
    }

    public ComponentLive Live(string machineId, DeviceTwin twin)
    {
        var (_, componentId) = DeviceId.Split(twin.DeviceId);
        return new ComponentLive(machineId, componentId!, twin.Status ?? new DeviceStatus(), twin.Telemetry, ComponentFreshness(machineId, twin));
    }

    public CapabilityReport GetCapabilities(string machineId)
    {
        var m = definitions.Get(machineId).Definition;
        return CapabilityEngine.Evaluate(m, Conditions(m));
    }

    /// <summary>What the capability rules need to know about every component, as reported now.</summary>
    public IReadOnlyDictionary<string, ComponentCondition> Conditions(MachineDefinition m) =>
        m.Components.ToDictionary(c => c.Id, c =>
        {
            var twin = store.Find(DeviceId.For(m.Id, c.Id));
            return new ComponentCondition
            {
                FirmwareVersion = twin?.FirmwareVersion, Configuration = twin?.Configuration?.Values ?? new Dictionary<string, JsonValue>(),
                Status = twin?.Status, IsCurrent = !ComponentFreshness(m.Id, twin).Stale,
            };
        });

    public string HardwareRevision(string machineId, ComponentDefinition c) => store.Find(DeviceId.For(machineId, c.Id))?.Identity?.HardwareRevision ?? c.HardwareRevision;

    public string? RunningVersion(string machineId, string componentId) => store.Find(DeviceId.For(machineId, componentId))?.FirmwareVersion;

    private ComponentView View(MachineDefinition m, ComponentDefinition c)
    {
        var deviceId = DeviceId.For(m.Id, c.Id);
        var twin = store.Find(deviceId);
        var running = twin?.FirmwareVersion ?? c.FirmwareVersion;
        return new ComponentView
        {
            DeviceId = deviceId, Id = c.Id, MachineId = m.Id, ParentId = c.ParentId, Name = c.Name, Type = c.Type, Simulated = c.Simulated,
            Manufacturer = c.Manufacturer, Model = c.Model, RegisteredSerialNumber = c.SerialNumber, RegisteredHardwareRevision = c.HardwareRevision,
            Identity = twin?.Identity,
            IdentityMismatch = twin?.Identity is { } identity && (identity.SerialNumber != c.SerialNumber || identity.HardwareRevision != c.HardwareRevision),
            Communication = c.Communication, Dependencies = c.Dependencies, Documentation = c.Documentation,
            Status = twin?.Status ?? new DeviceStatus(), Freshness = ComponentFreshness(m.Id, twin), Signals = c.Telemetry, Telemetry = twin?.Telemetry,
            Configuration = c.Configuration.Select(p =>
            {
                var reported = twin?.Configuration?.Values.GetValueOrDefault(p.Key);
                var desired = twin?.DesiredConfiguration?.Values.GetValueOrDefault(p.Key);
                return new ParameterView(p, reported, desired, desired is null || SameValue(reported, desired));
            }).ToList(),
            Firmware = new FirmwareView
            {
                CommissionedVersion = c.FirmwareVersion, ReportedVersion = twin?.FirmwareVersion, DesiredVersion = twin?.DesiredFirmware?.Version,
                Assessment = FirmwareCompatibility.Assess(catalog.Releases, m, c, twin?.Identity?.HardwareRevision ?? c.HardwareRevision, running,
                    other => RunningVersion(m.Id, other)),
            },
            Execution = twin?.Execution, ActiveOperations = operations.Active(m.Id, c.Id),
        };
    }

    private static bool SameValue(JsonValue? a, JsonValue? b) =>
        a is null ? b is null : b is not null && (ConfigurationValidator.AsNumber(a) is { } x && ConfigurationValidator.AsNumber(b) is { } y ? x == y : JsonNode.DeepEquals(a, b));

    private Freshness MachineFreshness(DeviceTwin? agent)
    {
        var last = agent?.LastReportAt;
        if (store.Link.State != TwinLinkState.Connected) return new Freshness(true, StaleReason.TwinBackendUnavailable, last);
        if (agent?.Agent is null) return new Freshness(true, StaleReason.NeverReported, last);
        return agent.Agent.Connected ? new Freshness(false, null, last) : new Freshness(true, StaleReason.AgentOffline, last);
    }

    private Freshness ComponentFreshness(string machineId, DeviceTwin? twin)
    {
        var last = twin?.LastReportAt;
        if (twin?.Status is null) return new Freshness(true, StaleReason.NeverReported, last);
        if (MachineFreshness(store.Find(machineId)) is { Stale: true } machine) return new Freshness(true, machine.Reason, last);
        // The agent watches the device's connection, so "offline" is current knowledge and needs no further reports.
        return twin.Status.Connectivity == Connectivity.Online && time.GetUtcNow() - last > ReportTimeout
            ? new Freshness(true, StaleReason.NoRecentReport, last) : new Freshness(false, null, last);
    }

    private static List<MachineWarning> Warnings(List<ComponentView> components, Freshness machine)
    {
        var warnings = new List<MachineWarning>();
        if (machine.Reason == StaleReason.AgentOffline)
            warnings.Add(new MachineWarning(null, null, "AGENT_OFFLINE", Severity.Error, "The machine's agent is offline: every value is the last known one.", machine.LastReportAt));
        foreach (var c in components)
        {
            void Add(string code, Severity severity, string message, DateTimeOffset? since = null) =>
                warnings.Add(new MachineWarning(c.Id, c.Name, code, severity, message, since));
            if (c.Status.Connectivity == Connectivity.Offline) Add("OFFLINE", Severity.Error, "The component is disconnected.", c.Freshness.LastReportAt);
            foreach (var e in c.Status.Errors) Add(e.Code, e.Severity, e.Message, e.Since);
            if (c.IdentityMismatch)
                Add("IDENTITY_MISMATCH", Severity.Warning, $"Reports serial number {c.Identity!.SerialNumber} (revision {c.Identity.HardwareRevision}); registered is " +
                    $"{c.RegisteredSerialNumber} (revision {c.RegisteredHardwareRevision}). Confirm the replacement if it was planned.");
            if (c.Configuration.Any(p => !p.InSync) && c.ActiveOperations.Count == 0)
                Add("CONFIGURATION_DRIFT", Severity.Warning, "The device's configuration differs from the requested one: " +
                    string.Join(", ", c.Configuration.Where(p => !p.InSync).Select(p => p.Definition.Name)) + ".");
            if (c.Freshness.Reason == StaleReason.NoRecentReport) Add("NO_RECENT_REPORT", Severity.Warning, "The component stopped reporting.", c.Freshness.LastReportAt);
            if (c.Freshness.Reason == StaleReason.NeverReported) Add("NEVER_REPORTED", Severity.Warning, "The component is defined but has never reported.");
        }
        return [.. warnings.OrderByDescending(w => w.Severity)];
    }

    public DiagnosticReport Diagnose(string machineId, string componentId)
    {
        var machine = definitions.Get(machineId).Definition;
        var c = GetComponent(machineId, componentId);
        var checks = new List<DiagnosticCheck>();
        void Add(string id, string name, CheckResult result, string detail) => checks.Add(new DiagnosticCheck(id, name, result, detail));

        Add("freshness", "State is current", c.Freshness.Stale ? CheckResult.Attention : CheckResult.Passed, c.Freshness.Reason switch
        {
            null => "The state is live.",
            StaleReason.TwinBackendUnavailable => "The twin backend is unavailable: this is the last known state.",
            StaleReason.AgentOffline => "The machine's agent is offline: this is the last known state.",
            StaleReason.NeverReported => "The device has never reported.",
            _ => "The device stopped reporting.",
        });
        Add("connection", "Device connection", c.Status.Connectivity switch
        {
            Connectivity.Online => CheckResult.Passed, Connectivity.Offline => CheckResult.Failed, _ => CheckResult.Unknown,
        }, $"{c.Communication.Address ?? "Device"} is {c.Status.Connectivity.ToString().ToLowerInvariant()}.");
        Add("identity", "Registered hardware", c.Identity is null ? CheckResult.Unknown : c.IdentityMismatch ? CheckResult.Attention : CheckResult.Passed,
            c.Identity is null ? "The device has not reported its identity."
            : $"Reports {c.Identity.SerialNumber}, revision {c.Identity.HardwareRevision}" + (c.IdentityMismatch ? $"; registered is {c.RegisteredSerialNumber}, revision {c.RegisteredHardwareRevision}." : "."));
        var drift = c.Configuration.Where(p => !p.InSync).Select(p => p.Definition.Name).ToList();
        Add("configuration", "Configuration as requested", drift.Count > 0 ? CheckResult.Attention : CheckResult.Passed,
            drift.Count > 0 ? $"Differs: {string.Join(", ", drift)}." : c.Configuration.Count == 0 ? "The component has no parameters." : "The device reports what was requested.");
        foreach (var s in c.Signals)
        {
            if (c.Telemetry?.Values.TryGetValue(s.Key, out var value) != true) { Add($"signal-{s.Key}", s.Name, CheckResult.Unknown, "No value was reported."); continue; }
            Add($"signal-{s.Key}", s.Name, value > s.ErrorAbove ? CheckResult.Failed : value > s.WarnAbove ? CheckResult.Attention : CheckResult.Passed,
                FormattableString.Invariant($"{value} {s.Unit}") + (s.WarnAbove is null ? "." : FormattableString.Invariant($" (warning above {s.WarnAbove}, error above {s.ErrorAbove}).")));
            if ((s.WarnAbove ?? s.ErrorAbove) is null) continue;
            var forecast = conditions.Forecast(c.DeviceId, s);
            if (forecast.Trend == Trend.NotEnoughData) continue;
            var next = forecast.Warning is { } w && forecast.Level < w.Limit ? w : forecast.Error;
            Add($"trend-{s.Key}", $"{s.Name}, trend", next is null ? CheckResult.Passed : CheckResult.Attention, next is null
                ? FormattableString.Invariant($"{(forecast.Trend == Trend.Rising ? "Rises slowly, but reaches no limit soon" : forecast.Trend == Trend.Falling ? "Falls" : "Steady")} ({forecast.Days:0} days).")
                : FormattableString.Invariant($"Rises {forecast.Line!.PerDay:0.##} {s.Unit} a day and reaches the {(next == forecast.Warning ? "warning" : "error")} limit in about {(next.Expected - time.GetUtcNow()).TotalDays:0} days."));
        }
        foreach (var d in c.Dependencies)
        {
            var other = GetComponent(machineId, d.ComponentId);
            var ok = other.Status.Connectivity == Connectivity.Online && other.Status.Operational is not (OperationalState.Fault or OperationalState.Updating);
            Add($"dependency-{d.ComponentId}", $"Depends on {machine.FindComponent(d.ComponentId)!.Name}",
                ok ? CheckResult.Passed : other.Status.Connectivity == Connectivity.Unknown ? CheckResult.Unknown : d.Required ? CheckResult.Failed : CheckResult.Attention,
                $"{(d.Required ? "Required" : "Optional")} {d.Kind.ToString().ToLowerInvariant()} dependency: {other.Status.Connectivity.ToString().ToLowerInvariant()}, {other.Status.Operational.ToString().ToLowerInvariant()}.");
        }
        Add("firmware", "Firmware", c.Firmware.Assessment.Status switch
        {
            CompatibilityStatus.UpToDate or CompatibilityStatus.NoRelease => CheckResult.Passed, _ => CheckResult.Attention,
        }, c.Firmware.Assessment.Status switch
        {
            CompatibilityStatus.Compatible => $"Runs {c.Firmware.ReportedVersion}; {c.Firmware.Assessment.Release!.Version} can be installed.",
            CompatibilityStatus.Incompatible => $"Runs {c.Firmware.ReportedVersion}; {c.Firmware.Assessment.Release?.Version} cannot be installed: {string.Join(" ", c.Firmware.Assessment.Reasons)}",
            CompatibilityStatus.NoRelease => $"Runs {c.Firmware.ReportedVersion}; the catalogue has no releases for this model.",
            _ => $"Runs {c.Firmware.ReportedVersion}, the newest release.",
        });
        return new DiagnosticReport(machineId, componentId, time.GetUtcNow(), c.Freshness, checks, c.Status.Errors);
    }
}
