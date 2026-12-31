# Architecture

```mermaid
flowchart LR
  subgraph site["Machine (simulated here)"]
    devices["Devices<br/>PLC, drives, sensors, actuators"]
    agent["Agent<br/>device adapters"]
    devices --- agent
  end
  subgraph server["Server"]
    broker["Mosquitto<br/>MQTT broker"]
    subgraph twin["Digital twin backend"]
      ditto["Eclipse Ditto<br/>gateway, policies, things, search, connectivity"]
      proxy["Ditto proxy<br/>TLS, authentication"]
    end
    mongo[("MongoDB")]
    api["Application backend<br/>ASP.NET Core"]
    web["Web server<br/>nginx"]
    kicad["KiCad<br/>no network, no credentials"]
    files[("Engineering files")]
  end
  browser["Browser<br/>React"]

  agent <-->|"MQTT over TLS<br/>one account per machine"| broker
  broker <-->|"MQTT over TLS"| ditto
  proxy --> ditto
  ditto --- mongo
  api -->|"HTTPS, 3 limited accounts<br/>REST and SSE"| proxy
  api ---|"users, audit, definitions,<br/>operations, last known state"| mongo
  api -->|"project in,<br/>pictures out"| kicad
  api --- files
  web --> api
  browser <-->|"HTTPS<br/>REST and SSE"| web
```

Only the web server publishes a port. Ditto, MongoDB and the broker are on internal Docker networks. The browser knows only
the application's API; no Ditto address, credential or concept reaches it.

## Parts of the backend

| Project | Holds | Knows about |
|---|---|---|
| `Mip.Domain` | Machine definition and its validation, capability engine, firmware compatibility, device state | nothing else |
| `Mip.Devices` | `IDeviceAdapter`, the opt-in interfaces for changes, the simulated device | Domain |
| `Mip.Application` | Read model of all twins, operations, definitions, audit, users; the ports `ITwinRepository`, `ITwinEventSource` and the stores | Domain |
| `Mip.Infrastructure` | `DittoService`, MongoDB stores | Application |
| `Mip.Api` | HTTP, sessions, permissions, event stream | all of the above |
| `Mip.Simulator` | The machine-side agent | Domain, Devices |

**Replacing Ditto** means implementing two interfaces (`backend/src/Mip.Application/Twins/Ports.cs`). The tests run the
complete API on an in-memory implementation of them (`InMemoryTwins`). On the machine side, only `TwinProtocol` knows
Ditto's message format.

## The model

A machine is a Thing (`mip.assets:filling-line-01`) and every component is a Thing of its own
(`mip.assets:filling-line-01.drive-filler`). One policy per machine covers them. The hierarchy (`parentId`) and the
dependencies are explicit in the machine definition, which the application owns, versions and validates. The Things carry a
copy of the registry data as attributes, for search.

| Feature | Reported by the device | Desired by the application |
|---|---|---|
| `identity`, `status`, `telemetry`, `agent` | yes | |
| `configuration`, `firmware` | yes | yes |
| `execution` | yes: progress and outcome of an operation | |

## Desired, reported, executed

These are three separate things, everywhere:

1. **Desired** is what someone asked for. Storing it in Ditto says nothing about the device.
2. **Execution** is what the device says about carrying it out, tied to the operation's ID.
3. **Reported** is the state the device has now.

```mermaid
sequenceDiagram
  actor E as Engineer
  participant A as Application backend
  participant D as Ditto
  participant G as Agent
  participant V as Device
  E->>A: change configuration, with a reason
  A->>A: check permission, limits and other requests, then audit
  A->>D: merge desired state
  D-->>A: stored
  Note over A: accepted by twin, not done
  D->>G: event with desired state (MQTT)
  G->>V: apply through the adapter
  V-->>G: result
  G->>D: execution, then new reported state
  D-->>A: change events (SSE)
  A-->>E: confirmed by device
```

The policy enforces it: the application's account cannot write reported state, and the device account cannot write anything
but reported state. A device that is offline keeps the request open. A device that is online but silent for 60 seconds makes
the operation *timed out*, which means that the outcome is unknown; a late report still counts. A device works on one
operation at a time.

## Live updates and outages

- The backend opens Ditto's SSE stream, loads all Things, then applies the events. Revisions must be consecutive; a gap
  reloads the Thing. Nothing polls.
- The browser gets changes from the backend's own event stream. Measurements travel in the event; what the server derives
  (warnings, capabilities) is fetched again only when something structural changed.
- When Ditto is unreachable, the backend reconnects with growing pauses of up to about 10 seconds. The last known state
  stays visible and is marked as stale. It is saved in MongoDB, so this also holds after a restart of the backend.
- When a machine disappears, the broker publishes its last will, and all its values become *last known*.
- An agent that reconnects reports its complete state again. The broker keeps requests for it for 14 days. Measurements
  taken while the agent was offline are **not** stored and sent later.

The live charts use the last few minutes in the backend's memory. For maintenance the backend keeps hourly averages for 180
days (below). Finer long-term history needs a time-series store, which this prototype does not have.

## Capability engine

`CapabilityEngine` is a pure function of the definition and the reported state: fixed rules and no language model. Each
layer starts from the one before and can only take away:

hardware → firmware (limits per version range) → configuration (the parameter that caps it) → operation (offline, fault,
derating, or a missing required dependency, followed through the chain).

Machine capabilities combine component capabilities: `min` with a conversion factor per input (the slowest station decides)
or `all` (every input has to be available). Every reduction carries its reason, which the interface shows.

## Engineering files

- **Files** are stored on a volume, one folder per file with every version, behind `IEngineeringFileStore`. A PLM system
  would implement that interface.
- **3D models are read in the browser**, in a worker: STEP and IGES with Open CASCADE compiled to WebAssembly. The server
  never opens them.
- **A part is identified by its path in the assembly**, so links survive a new version of the model. Equal names link
  by themselves.
- **KiCad projects are converted once per version** by the `kicad` service, with KiCad's own command line.

## What if, and critical parts

Both use the capability engine that also says what the machine can do now. `WhatIfService` takes the reported state, puts
the assumptions over it and evaluates the rules a second time; the difference is the answer. It has no way to write to a twin.
Assumed settings pass the same validation as real ones, and an assumed update names what would make it impossible.

Critical parts are found by letting every component fail in turn. That starts from a machine without problems, with its
current firmware and configuration, so the ranking does not change with what happens to be broken today. It is as good as the
dependencies in the machine definition; it does not know how likely a failure is.

The *Explore* page is a set of pure functions (`frontend/src/explore/lenses.ts`) that give every component a colour and a
few words, for the 3D model and the cards alike. A new lens is one more function.

## Predictive maintenance

```mermaid
flowchart LR
  T[Twin events] --> H[ConditionHistory<br/>hourly averages while running]
  H --> P[Prognosis<br/>trend, date, range]
  D[Definition<br/>limits, tasks] --> M[MaintenanceService]
  P --> M
  M --> W[WhatIfService<br/>what the machine loses]
  M --> UI[Maintenance, Explore, Overview]
  R[Recorded work, new serial number] --> H
```

- **History** (`ConditionHistory`) averages each signal per hour, only while the component runs, and notes the settings and
  firmware it ran with. It is kept for 180 days behind `IConditionStore`; the prototype writes one file per component on the
  `api-files` volume. A time-series store would implement that interface. A crash loses at most the running hour.
- **The forecast** (`Prognosis`) is a pure function: the Theil-Sen slope with its 90 % range over at most 56 days, and a
  Mann-Kendall test that allows for days that resemble each other. Without a significant climb there is no date. It looks for the
  day the climb began, so that healthy weeks do not hide its pace. Every setting has a level of its own, so changing one is
  neither taken for wear nor hides it.
- **What it costs** comes from the capability engine: the plan asks *What if* with the component in warning, then failed.
- **Recorded work and replaced units** start the affected signals again. The levels before and after show whether it helped.
- **It plans and records, and never acts on a machine.**
- `definitions/simulated-past.json` holds the wear of the example machines. It is read once per component, only for simulated
  ones without history, and those points stay marked as simulated.

## Load on the machine side

Ditto, MongoDB and the backend run on a server and never on the machine controller. The agent holds one outbound MQTT
connection, opens no port and needs no database. It sends only changes: a measurement when it moved by more than 0.5 %, or
every 10 seconds. The simulator, which runs both example machines and their devices, used about 50 MB of memory and under
1 % of a CPU core on the development server; it has not been measured on an Intel N6210, J6412 or x6413E. The five Ditto
services used about 1.6 GB.

## Decisions worth knowing

- **Pre-authentication at a proxy** is how Ditto expects a trusted reverse proxy to identify callers. The proxy always
  overwrites the identity header, and it forwards only things, policies and search.
- **`DISCOVERY_METHOD=docker-swarm-dns`**: with Ditto's default DNS discovery, a service that starts before the others can
  cache an incomplete answer, and the cluster never forms.
- **One backend instance.** Open operations and the read model live in its memory. Running several needs a shared
  coordination of operations first.
- **Definitions belong to the application, live state to the twin.** So a definition change is versioned and audited, and
  never overwrites what devices reported.
