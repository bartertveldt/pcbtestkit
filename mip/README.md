# Machine Intelligence Platform (MIP)

An industrial digital-twin and machine-management prototype. It shows a machine as the hierarchy of its components,
follows their state live, derives what the machine can currently do, and sends configuration changes and (simulated)
firmware updates that count as done only when the device itself reports them. CAD models and KiCad projects belong to the
machine too, and the 3D model shows everything the platform knows, down to "what if this part fails?". From the history of
the twins it forecasts which part needs maintenance, by when, and what stops if nobody does it.

![Topology of the example filling line](docs/images/topology.png)

| | |
|---|---|
| Frontend | React, TypeScript, Vite, Tailwind CSS, React Flow |
| Backend | ASP.NET Core (.NET 10), REST and server-sent events |
| Digital twin | Eclipse Ditto 3.9.12 on MongoDB 7, behind the backend |
| Machine side | A small agent speaking MQTT over TLS; the devices behind it are simulated |

**Every machine, component and firmware image in this repository is simulated**, and the interface says so. Nothing here
flashes firmware or controls hardware. This is a prototype, not a certified product: see
[docs/SECURITY.md](docs/SECURITY.md) for what is and is not implemented.

This folder is self-contained and unrelated to the rest of the repository it lives in.

## Start it

You need Docker with Compose v2, about 5 GB of free memory and 10 GB of disk, plus `openssl` (on Windows, run the script in
Git Bash). The first start downloads KiCad with its 3D part library (1.5 GB). `KICAD_IMAGE=kicad/kicad:10.0` in `.env` halves
that; boards are then shown without the parts from that library.

```bash
cd mip
sh scripts/init.sh              # creates secrets, certificates and passwords, and prints the sign-in details
docker compose up -d --build
```

Open <https://localhost:8443>. The certificate comes from a private CA made by `init.sh`, so the browser warns; continue,
or trust `secrets/tls/ca.crt`. Starting takes a minute or two after the images are built. Until Ditto is up, the
interface says that the twin backend is unavailable, and then fills by itself.

| User | May |
|---|---|
| `viewer` | see machines, state, capabilities and firmware |
| `operator` | also see CAD models and files, record maintenance work, run simulation scenarios |
| `engineer` | also add files, read and change definitions, change configuration, update firmware, confirm replacements, read the audit log |
| `admin` | also manage users |

Their passwords are in `secrets/users/`. Change them in *Users* before anyone else can reach the server.

## Try it

1. **Topology**: select *Filler rotor drive*. The inspector shows hardware, live values, configuration, capabilities,
   dependencies and diagnostics.
2. **Simulation**: disconnect *Product temperature sensor*. The overview marks it offline without a reload, and
   *Closed-loop filling* is no longer available.
3. **Components**, *Conveyor drive*, *Configure*: change the speed setpoint. The trail runs from *Requested* through
   *Stored in twin* and *Received by device* to *Confirmed by device*; the reported value changes only at the end.
4. **Firmware**: update a component. Then start *Corrupt next firmware image* on another one and update it: the device
   finds the wrong checksum and keeps its firmware.
5. **Simulation**, *Replace component*: the new serial number raises a warning until an engineer confirms it.
6. `docker compose stop ditto-gateway`: the last known values stay visible, marked as such, and changes are refused.
   `docker compose start ditto-gateway` brings everything back.

![Overview during a sensor failure and a temperature warning](docs/images/overview.png)

## Predictive maintenance

![The filler drive is getting warmer: when it reaches its limits, what that costs, and what to do before](docs/images/maintenance.png)

The filler drive in the example still runs well within its limits, so no alarm is raised. Its temperature has been climbing
for three weeks though. The *Maintenance* page says when it will reach the warning limit and when it will trip, what the
line loses each time, which work prevents it, and which other jobs fit in the same stop.

Try it as `operator`:

1. **All machines** shows the next maintenance of each machine. Click it for *Filling Line 1*.
   The overview lists it too, while every light is still green:

   ![Overview: all components within their limits, three jobs coming up](docs/images/maintenance-overview.png)

2. *See it on the machine* opens **Explore**, *Look ahead*: drag the date and watch which parts slow down, trip and stop others.

   ![Three weeks ahead: the filler drive has tripped and the line stands still](docs/images/ahead.png)

3. *Record work done…*. The forecast starts again. After about a minute of running the page compares before and after, and says
   whether the work helped. Clear the box in the window to see work that did not help.

   ![After the work: 69 degrees became 47](docs/images/maintenance-done.png)

4. **Simulation**, *Wear over weeks* on another component builds up wear for you.

**How it forecasts**: statistics on hourly averages of the time a component ran, with no language model or trained model. It
gives a date only when the climb is statistically clear, and always with a range. It compares only days with the same settings and
firmware, so a changed speed is not taken for wear. Each forecast shows what the same calculation would have said a week ago.
Work without a measurable sign, like greasing, is planned by running hours.

**What it cannot do**:

- The weeks before the first start are **simulated**, and marked so. A real machine starts empty and gets its first
  forecasts after 3 days of data at the earliest, better ones after two weeks.
- It continues a trend. A sudden failure, or wear that no signal shows, is not foreseen. It has not been validated on real
  machines. In a test with made-up wear and noise the true date was within the range in about 9 of 10 cases.
- It watches signals that rise towards an upper limit, not ones that fall.

The tasks of a component are in its definition (`maintenance`). An installation from before this feature keeps its
definitions; it gets forecasts, but says *Inspect* until you add tasks in the interface.

## Explore: everything on the machine itself

![What a repair of the failed sensor brings back, calculated and shown on the 3D model](docs/images/explore.png)

The *Explore* page shows one machine through six lenses. Parts that say nothing in a lens turn to glass, and a click goes
through them.

| Lens | Shows | Comes from |
|---|---|---|
| State | What needs attention. Click a part for its data, configuration, update and replacement | Components, warnings |
| Load | How close every part is to its own warning limit, now or at any moment of the last five minutes | Monitoring |
| Firmware | Where an update is available and what blocks it | Firmware catalogue |
| Critical parts | What stops when a part fails, the worst first: the list for your spare parts | Dependencies, capabilities |
| Look ahead | What wears out, trips and stops by a date you choose, if nobody does anything | Maintenance forecasts |
| What if | What the machine can still do when parts fail, are repaired, or get other firmware or settings | Capability rules |

*What if* only calculates; nothing is sent to the machine. When you like the outcome, *Request these settings…* opens the
normal, checked and audited request with your values filled in.

Try it as `engineer`:

1. **Simulation**: run *Fault* on *Manifold pressure sensor*. The line stops, because the filling valve needs that pressure.
2. **Explore**: the sensor is red. Click it, then *What does a repair bring back?*: 216 bottles per minute.
3. **Critical parts**, *Play it through* on any part: see what it takes along.
4. **What if**: give both drives firmware 2.2.0 and switch *Energy recovery* on: a new function appears.

A machine without a 3D model shows the same on cards. So does the `viewer` role, which cannot see files.

## CAD and KiCad

What you can add in *CAD & files*, for a machine or a component:

| Files | Shown as |
|---|---|
| STEP, IGES, BREP, STL, OBJ, 3MF, GLB | 3D model. Parts named like a component are linked to it; an engineer links the others by hand |
| KiCad project (a zip of its folder), board or schematic; up to KiCad 10 | Board, schematic, 3D, parts list and KiCad's own rule checks |
| PDF, PNG, JPEG, WebP, SVG | Document or picture |
| Anything else: SolidWorks, Inventor, Fusion, Altium, DXF, Gerber | Kept with all versions, for download. Export STEP as well to see a model |

*Explore* uses the newest 3D model that belongs to the whole machine. Files can have up to 200 MB. Every version stays, with
its SHA-256. A file made for another hardware revision than the installed one says so.

## Operate it

| Task | Command |
|---|---|
| Stop, keeping all data | `docker compose down` |
| Delete all data | `docker compose down -v` |
| Follow the logs | `docker compose logs -f api simulator` |
| Another port | set `MIP_HTTPS_PORT` in `.env` |
| Another host name | `MIP_HOSTNAME=mip.example.local sh scripts/init.sh` before the first start |

**Add a machine**: put its definition in `definitions/machines/<id>.json` (the examples show the format), run
`sh scripts/init.sh` again for its MQTT account, then `docker compose restart mosquitto api simulator`. A definition added
in the interface gets its twins at once, but stays without data until an agent with an MQTT account reports for it.

If something does not start:

- `docker compose ps` shows which service is unhealthy. Ditto needs the most memory: at least 4 GB for Docker.
- *Twin backend unavailable* for more than three minutes: see `docker compose logs ditto-gateway ditto-bootstrap`.
- A KiCad project stays at *KiCad is preparing the views*: `docker compose logs kicad`. The service needs up to 3 GB for large
  boards, and runs in emulation on ARM computers.
- `run scripts/init.sh first`: the `.env` file is missing.
- Database sign-in fails after deleting `.env` or `secrets/`: the old volume still has the old passwords. Use
  `docker compose down -v` to start over (this deletes all data).

## Develop and test

Needs the .NET 10 SDK and Node.js 22.

```bash
cd backend  && dotnet test                          # domain, twin mapping, simulator, and the API with in-memory stores
cd frontend && npm ci && npm test                   # live updates, state rules, topology
cd frontend && npx playwright install chromium && npm run e2e   # in a browser, against the running deployment
cd frontend && npm run dev                          # development server that uses the running deployment's API
```

The end-to-end tests change the simulated machine: they update firmware, save definitions and record maintenance, so run them on a
fresh installation.

## Documentation

- [Architecture](docs/ARCHITECTURE.md): diagram, the three kinds of state, decisions
- [Connecting real controllers](docs/INTEGRATION.md): adapters, the MQTT contract, gateway hardware
- [Security](docs/SECURITY.md): what is implemented, what is not, what is prepared
- [API](docs/API.md) and its [OpenAPI document](docs/openapi.json)

Third-party software of note: the STEP and IGES reader is [occt-import-js](https://github.com/kovacsv/occt-import-js)
(LGPL-2.1, Open CASCADE), delivered unmodified as separate files; 3D views use three.js (MIT); KiCad (GPL-3.0) runs as a program in
its own container.
