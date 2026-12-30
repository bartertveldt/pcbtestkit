# Machine Intelligence Platform (MIP)

An industrial digital-twin and machine-management prototype. It shows a machine as the hierarchy of its components,
follows their state live, derives what the machine can currently do, and sends configuration changes and (simulated)
firmware updates that count as done only when the device itself reports them.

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

You need Docker with Compose v2 and about 4 GB of free memory, plus `openssl` (on Windows, run the script in Git Bash).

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
| `operator` | also run simulation scenarios |
| `engineer` | also read and change definitions, change configuration, update firmware, confirm replacements, read the audit log |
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

The end-to-end tests change the simulated machine: they update firmware and save definitions.

## Documentation

- [Architecture](docs/ARCHITECTURE.md): diagram, the three kinds of state, decisions
- [Connecting real controllers](docs/INTEGRATION.md): adapters, the MQTT contract, gateway hardware
- [Security](docs/SECURITY.md): what is implemented, what is not, what is prepared
- [API](docs/API.md) and its [OpenAPI document](docs/openapi.json)
