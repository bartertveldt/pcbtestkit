# Connecting real controllers

The backend, Ditto and the interface stay as they are. What changes is the machine side: the agent gets adapters for real
protocols, or an existing gateway speaks the MQTT contract below itself.

## 1. Describe the machine

Write `definitions/machines/<id>.json`, with `"simulated": false` for physical components. IDs are lower-case letters, digits
and hyphens. *Check* in the interface, or `POST /api/v1/machines/definition/validate`, lists every mistake with its path.
Run `sh scripts/init.sh` again for the machine's MQTT account.

For maintenance forecasts, give signals a `warnAbove` or `errorAbove`, and components their tasks:

```json
"maintenance": [
  { "id": "clean-cooling", "name": "Clean the heat sink and replace the fan", "signals": ["temperature"], "durationMinutes": 40 },
  { "id": "grease-head", "name": "Grease the capping head", "signals": [], "everyRunningHours": 1300, "durationMinutes": 15 }
]
```

`signals` are the ones whose rise calls for the work. Running hours count from the first data, not from the machine's own counter.

## 2. Write an adapter

An adapter makes one device readable, whatever it speaks (`backend/src/Mip.Devices/DeviceAdapter.cs`):

```csharp
public sealed class ModbusTcpAdapterFactory : IDeviceAdapterFactory
{
    public bool Supports(ComponentDefinition c) => !c.Simulated && c.Communication.Protocol == CommunicationProtocol.ModbusTcp;
    public IDeviceAdapter Create(MachineDefinition machine, ComponentDefinition component) => new ModbusTcpDrive(component);
}
```

Register it next to the simulated one in `backend/src/Mip.Simulator/Program.cs`. A component that no factory supports stops
the agent with an error, so that no device is left out silently.

- `IDeviceAdapter` only reads: identity, status, firmware version, telemetry, configuration, diagnostics.
- `IConfigurableDevice` and `IFirmwareUpdatableDevice` are separate. Implement them only for devices that may be changed.
  They take declared parameters or a declared release. There is deliberately no "write register" operation.
- Check values again in the adapter, and report success only after reading the value back from the device.
- An unreachable device is `Connectivity.Offline`, not an exception and not old values.

| Protocol | Points to decide |
|---|---|
| Modbus TCP | Register map, scaling and byte order per model; no authentication, so keep it on the machine network |
| OPC UA | Node IDs, security policy and certificates; subscriptions instead of polling |
| CAN, CANopen | Object dictionary, node IDs, bus load |
| Serial | Framing, timeouts, one owner per port |
| MQTT, HTTP devices | Topic or route map, credentials per device |

Safety functions stay in the safety controller. This platform may show their state and must never be part of the safety chain.

## 3. The MQTT contract

For a gateway in another language. The broker accepts MQTT 5 over TLS; the user name is the machine ID.

| | |
|---|---|
| Publish to | `mip/up/<machine>` and `mip/up/<machine>/<component>` |
| Subscribe to | `mip/down/<machine>/#`, with QoS 1 and a persistent session |

The broker allows an account only its own machine's topics, and Ditto accepts a message only for the Thing its topic names.

Reported state is a Ditto Protocol merge:

```json
{
  "topic": "mip.assets/filling-line-01.drive-filler/things/twin/commands/merge",
  "headers": { "content-type": "application/merge-patch+json", "response-required": false },
  "path": "/features",
  "value": {
    "status": { "properties": { "connectivity": "online", "operational": "running", "health": "ok", "errors": [] } },
    "telemetry": { "properties": { "timestamp": "2026-01-01T12:00:00Z", "values": { "rpm": 1350 } } }
  }
}
```

A request arrives as an event on `/features/configuration/desiredProperties` (`values`, `operationId`) or
`/features/firmware/desiredProperties` (`version`, `operationId`, `sha256`). Answer it through the `execution` feature:

```json
{ "operationId": "<the same>", "phase": "succeeded", "progress": 100, "checksum": "matched",
  "message": "The device runs 2.2.0.", "timestamp": "2026-01-01T12:00:10Z" }
```

Phases: `received`, `downloading`, `verifying`, `installing`, `restarting`, `applying`, `succeeded`, `failed`. Also:

- Report `agent` (`{"connected": true, "version": "..."}`) on the machine's own Thing, and set the same with `false` as the
  MQTT last will.
- Handle a repeated `operationId` once: QoS 1 can deliver twice.
- Report everything again after a reconnect, and only changes after that.

`backend/src/Mip.Simulator/MachineAgent.cs` and `TwinProtocol.cs` are the reference implementation.

## 4. Before it touches a real machine

- The broker is not reachable from outside Docker. Publish port 8883 in a Compose override, issue a broker certificate for
  its real host name, and allow the port only from the machine networks.
- Run one agent per machine, on the gateway or controller. It needs its definition, its password and the CA certificate.
  Publish it for the target with `dotnet publish -r linux-x64 --self-contained`, and measure it there.
- Set `MIP_ENABLE_SIMULATION=false`.
- Firmware updates need real images, signatures checked **by the device**, a rollback, and an interlock on the machine's
  state. None of this exists yet; see [SECURITY.md](SECURITY.md).
