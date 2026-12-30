using System.Text.Json.Nodes;
using Mip.Domain;

namespace Mip.Devices;

/// <summary>
/// One physical (or simulated) device, seen the same way whatever protocol it speaks. Everything here only reads.
/// Changing a device is a separate, narrow interface that an adapter has to opt in to; there is no generic "write".
/// </summary>
public interface IDeviceAdapter : IAsyncDisposable
{
    ComponentDefinition Definition { get; }
    Task<DeviceIdentity> GetDeviceInformationAsync(CancellationToken ct);
    Task<IReadOnlyList<CapabilityDefinition>> GetCapabilitiesAsync(CancellationToken ct);
    /// <summary>Connectivity, operational state, health and active errors.</summary>
    Task<DeviceStatus> GetOperationalStateAsync(CancellationToken ct);
    Task<string> GetFirmwareVersionAsync(CancellationToken ct);
    Task<DeviceTelemetry> GetTelemetryAsync(CancellationToken ct);
    Task<ConfigurationState> GetConfigurationAsync(CancellationToken ct);
    Task<IReadOnlyList<DeviceError>> GetDiagnosticsAsync(CancellationToken ct);
}

/// <summary>A device whose declared configuration parameters can be changed (never arbitrary registers or tags).</summary>
public interface IConfigurableDevice
{
    Task ApplyConfigurationAsync(IReadOnlyDictionary<string, JsonValue> values, string operationId, IProgress<ExecutionReport> progress, CancellationToken ct);
}

/// <summary>A device that can receive a firmware image. The device verifies the image itself before installing it.</summary>
public interface IFirmwareUpdatableDevice
{
    Task UpdateFirmwareAsync(DesiredFirmware target, IProgress<ExecutionReport> progress, CancellationToken ct);
}

/// <summary>Creates adapters for one protocol. Real integrations add one of these per protocol.</summary>
public interface IDeviceAdapterFactory
{
    bool Supports(ComponentDefinition component);
    IDeviceAdapter Create(MachineDefinition machine, ComponentDefinition component);
}

public sealed class DeviceAdapterRegistry(IEnumerable<IDeviceAdapterFactory> factories)
{
    /// <summary>
    /// The first factory that supports the component. A component without one is an error: silently leaving a device out
    /// would make the twin look healthier than the machine is.
    /// </summary>
    public IDeviceAdapter Create(MachineDefinition machine, ComponentDefinition component) =>
        (factories.FirstOrDefault(f => f.Supports(component))
         ?? throw new NotSupportedException($"There is no device adapter for '{component.Id}' ({component.Communication.Protocol}, " +
            $"{(component.Simulated ? "simulated" : "physical")}). Register an IDeviceAdapterFactory for this protocol."))
        .Create(machine, component);
}
