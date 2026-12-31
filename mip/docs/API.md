# API

Base path `/api/v1`, JSON. [openapi.json](openapi.json) has every route with its schemas; a running backend also serves it at
`/openapi/v1.json` on its internal port. This page says what the document cannot.

## Basics

- Sign in with `POST /auth/login` (`{"userName", "password"}`). The session is a cookie.
- Every request other than `GET` needs the header `X-MIP-Request` (any value).
- Values without content are left out. Enumerations are kebab-case (`"accepted-by-twin"`). Times are UTC, ISO 8601.
- Errors are [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) problem documents. Validation problems carry
  `issues: [{ "path", "message" }]`.

| Status | Meaning |
|---|---|
| 401, 403 | Not signed in; not allowed for this role |
| 409 | Someone else saved a newer version, or the component is busy with another request |
| 422 | The values are not valid, or the firmware is not compatible (the reasons are in `issues`) |
| 502 | The twin backend refused the request. Nothing was sent to a device |
| 503 | The twin backend is unavailable. If it was lost during the request, the operation says that the outcome is unknown |

```bash
curl -k -c jar -H 'X-MIP-Request: 1' -H 'Content-Type: application/json' \
  -d "{\"userName\":\"engineer\",\"password\":\"$(cat secrets/users/engineer)\"}" https://localhost:8443/api/v1/auth/login
curl -k -b jar https://localhost:8443/api/v1/machines/filling-line-01/capabilities
```

## Changing a device

`PUT /machines/{m}/components/{c}/configuration` and `POST /machines/{m}/components/{c}/firmware-updates` answer
**202 with an operation, not with a result**. Follow the operation in the event stream or through `GET /operations`:

| `status` | Meaning |
|---|---|
| `requested` | Checked and recorded |
| `accepted-by-twin` | The twin stored the desired state. The device has not confirmed anything |
| `acknowledged` | The device received it |
| `executing` | The device works on it; see `phase` and `progress` |
| `succeeded`, `failed` | What the device reported (or it could not be sent) |
| `timed-out` | No answer from the device, or from the twin backend. The outcome is unknown, and may still arrive |

A request that has begun is completed even when the client disconnects.

## What if

`POST /machines/{m}/what-if` calculates and changes nothing, so every signed-in user may ask. Everything you do not name stays as it is now:

```json
{ "fails": ["sensor-pressure"], "works": [], "firmware": { "drive-filler": "2.2.0" }, "configuration": { "drive-filler": { "maxSpeedRpm": 3000 } } }
```

The answer has the capabilities and the stopped components `now` and `then`, and the `obstacles` to the assumed firmware.
`GET /machines/{m}/criticality` lists for every component which machine capabilities are `lost` or `reduced` and which other
components stop when it fails.

## Maintenance

| Request | Gives |
|---|---|
| `GET /maintenance` | The jobs of all machines, the earliest first |
| `GET /machines/{m}/maintenance` | Jobs with their reason and consequences, suggested stops, and work done with its effect |
| `GET /machines/{m}/components/{c}/condition` | History and forecast per signal, and the state of each task |
| `POST /machines/{m}/components/{c}/maintenance` | Records work: `{"taskId": "clean-cooling", "note": "…"}`, or `{"work": "…", "signals": ["temperature"]}` |

In a forecast, `warning` and `error` have the `expected` date with `earliest` and, when it can be told, `latest`. They are missing when no date
can be given. `trend` says why: `steady`, `falling` or `not-enough-data`. Recording changes no device.

## Files

`POST /machines/{m}/files?fileName=…&comment=…` takes the file itself as the request body (not a form), up to 200 MB;
`componentId`, `title` and `hardwareRevision` are optional. `POST …/files/{id}/versions` adds a version.

```bash
curl -k -b jar -H 'X-MIP-Request: 1' --data-binary @bracket.step \
  'https://localhost:8443/api/v1/machines/filling-line-01/files?fileName=bracket.step&componentId=drive-filler&comment=First'
```

A KiCad project starts with `"preview": "pending"`. When it is `ready`, `…/versions/{v}/preview/result.json` names the
pictures, the 3D model and the results.

## State that may be old

Every machine and component has `freshness`. With `"stale": true`, all values are the last known ones, and `reason` says why:
`twin-backend-unavailable`, `agent-offline`, `never-reported` or `no-recent-report`.

## Event stream

`GET /stream` sends server-sent events:

| Event | Content |
|---|---|
| `component` | New `status`, `telemetry` and `freshness` of one component. `structural: true`: warnings or capabilities may have changed too, so fetch the machine again |
| `operation` | The complete operation after each step |
| `machine` | The machine's definition or availability changed: fetch it again |
| `files` | The files of a machine changed |
| `link` | The connection to the twin backend changed |
| `heartbeat` | Every 10 seconds. Without one for 25 seconds, reconnect |

There is no replay: after a reconnect, fetch what you show again.
