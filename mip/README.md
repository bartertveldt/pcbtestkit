# Machine Intelligence Platform (MIP)

An industrial digital-twin and machine-management prototype. It shows a machine as the hierarchy of its components,
follows their state live, derives what the machine can currently do, and sends configuration changes and (simulated)
firmware updates that count as done only when the device itself reports them. CAD models and KiCad projects belong to the
machine too: a failed component is red in the 3D assembly, and one click further the circuit board shows where to measure
and which part is the suspect.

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

Finding faults on circuit boards uses [PCB TestKit](../README.md), the project this folder lives in.

## Start it

You need Docker with Compose 2.17 or newer, about 5 GB of free memory and 10 GB of disk, plus `openssl` (on Windows, run the
script in Git Bash). The first start downloads KiCad with its 3D part library (1.5 GB). `KICAD_IMAGE=kicad/kicad:10.0` in
`.env` halves that; boards are then shown without the parts from that library.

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
| `operator` | also see CAD models and files, record measurements on boards, run simulation scenarios |
| `engineer` | also add files and production tests, read and change definitions, change configuration, update firmware, confirm replacements, read the audit log |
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

## CAD, KiCad and finding faults

![The board of a failed sensor, with the suspect part in red](docs/images/fault.png)

Try it as `engineer`:

1. **Simulation**: run *Fault* on *Manifold pressure sensor*.
2. **CAD & files**, *Machine assembly*: the sensor is red in the STEP model. Click it, then *Find a fault on its circuit
   board*.
3. The board turns to its test points, numbered in the order the power takes, each with the expected voltage and what
   *this very unit* had in its production test. Type what you measure, or press *Fill in example readings of a broken
   board*: the part between the last good and the first bad voltage turns red, with the weak points PCB TestKit found
   there in the design.
4. Save the readings. They stay with the unit's serial number, next to its production test.
5. **Simulation**, *Replace component*: the new serial number has no production test on file, and the diagnostics say so.

What you can add in *CAD & files*, for a machine or a component:

| Files | Shown as |
|---|---|
| STEP, IGES, BREP, STL, OBJ, 3MF, GLB | 3D model. Parts named like a component are linked to it; an engineer links the others by hand |
| KiCad project (a zip of its folder), board or schematic; up to KiCad 10 | Board, schematic, 3D, parts list, KiCad's own rule checks, test points |
| PDF, PNG, JPEG, WebP, SVG | Document or picture |
| Anything else: SolidWorks, Inventor, Fusion, Altium, DXF, Gerber | Kept with all versions, for download. Export STEP as well to see a model |

Files can have up to 200 MB. Every version stays, with its SHA-256. A file made for another hardware revision than the
installed one says so.

**Bring real production tests along**: PCB TestKit's runner writes one result file per board. On the tester, run

```bash
python3 mip/scripts/send-test-results.py --watch --url https://SERVER:8443 --user engineer --ca ca.crt runner/results
```

or add the files by hand on the *Find a fault* page. The board's serial number at the tester has to be the one the device
reports later. The included record comes from the real runner in its simulation mode and is marked as simulated.

What the fault finder does not do: it judges supply voltages by fixed rules, so it points to a part to check, not to a
proven cause. It covers the nets PCB TestKit can reach with a probe, and expected values it derived from a net's name are
only as good as that name.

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
cd frontend && npm ci && npm test                   # live updates, state rules, topology, fault finding
cd frontend && npx playwright install chromium && npm run e2e   # in a browser, against the running deployment
cd frontend && npm run dev                          # development server that uses the running deployment's API
```

The end-to-end tests change the simulated machine: they update firmware, save definitions and record measurements.
`scripts/make-example-model.py` generates the example assembly (needs CadQuery).

## Documentation

- [Architecture](docs/ARCHITECTURE.md): diagram, the three kinds of state, decisions
- [Connecting real controllers](docs/INTEGRATION.md): adapters, the MQTT contract, gateway hardware
- [Security](docs/SECURITY.md): what is implemented, what is not, what is prepared
- [API](docs/API.md) and its [OpenAPI document](docs/openapi.json)

Third-party software of note: the STEP and IGES reader is [occt-import-js](https://github.com/kovacsv/occt-import-js)
(LGPL-2.1, Open CASCADE), delivered unmodified as separate files; 3D views use three.js (MIT); KiCad (GPL-3.0) runs as a program in
its own container.
