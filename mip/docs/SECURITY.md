# Security

What this prototype does, what it does not do, and what is prepared. It has had no independent security review or
penetration test, and **it makes no claim of conformity** with the Cyber Resilience Act, IEC 62443 or any other rule or
standard.

## Implemented

| Area | How |
|---|---|
| Sign-in | Passwords of at least 12 characters (PBKDF2 hashes), five attempts and then a five-minute lock, a rate limit per address |
| Sessions | `HttpOnly`, `Secure`, `SameSite=Strict` cookie; disabling a user or changing their role or password ends their sessions at once |
| Permissions | Checked by the server on every request; reading and writing are separate; the interface only hides what would be refused |
| Cross-site requests | `SameSite` cookie, plus a request header that other origins cannot send |
| Browser | Content Security Policy without inline or external scripts, no framing. Only the worker that reads STEP and IGES may generate code; it has its own policy, no access to the page, and can only load from this server |
| Uploaded files | Names never become paths; everything is sent with `nosniff`, and pictures with a policy that allows no script. Reading needs a permission that viewers do not have; uploads, changes, downloads and deletions are audited |
| KiCad and PCB TestKit | Read untrusted projects in a container of their own: no network beyond the backend, no credentials, read-only, no privileges, limited memory, time and size; archives with links or paths outside their folder are refused |
| Ditto | Never exposed. Three accounts: one reads, one writes desired values and sends messages, one provisions. The devops password is only in the one-shot bootstrap container |
| Devices | One MQTT account per machine, limited to its own topics; Ditto checks that the topic and the Thing match; devices write reported state only |
| Transport | TLS from browser to web server, backend to Ditto proxy, agents to broker and Ditto to broker, with the private CA verified |
| Input | Definitions and values are validated on the server; the simulated device checks values again; request sizes are limited |
| Audit | Sign-ins, definition changes and exports, configuration, firmware, replacements, scenarios and user changes, with refused attempts. The application's database account can add and read entries but not change or delete them |
| Secrets | Generated per installation, mounted as files, excluded from Git; none has a default value |

## Not implemented

- **Inside the server's Docker networks, some connections are not encrypted**: web server to backend, backend and Ditto to
  MongoDB, Ditto's proxy to its gateway, and Ditto's cluster. Anyone with control of the Docker host can read them.
- **Firmware is not signed.** The SHA-256 check shows that the image arrived intact, not who made it. Images are simulated.
- **Devices are not authenticated cryptographically.** The agent has a password; the serial number a device reports is taken
  as it is. The replacement warning helps against mistakes, not against an attacker.
- The audit log is not tamper-evident: a database administrator can change it. Export it to a separate system if that matters.
- **Uploaded files are not scanned for malware.** The original is handed out as it came in.
- **Production test records are not signed.** Whoever may add them can add wrong ones; the audit log says who did.
- No multi-factor sign-in, single sign-on, password reset by mail, or permissions per machine.
- No automatic renewal of certificates or passwords. Certificates are valid for 825 days.
- Images are pinned by version and not by digest. There is no SBOM and no vulnerability scan in a pipeline.

## Prepared, and what each step needs

| Step | Where it goes |
|---|---|
| Mutual TLS and device certificates | Mosquitto `require_certificate` and `use_identity_as_username`: the topic rules already use the user name, so a certificate with the machine ID as its name replaces the password. Needs a CA process for issuing and revoking |
| Device identity from hardware (TPM, secure element) | The `identity` feature and the replacement workflow; needs an attested identity instead of a reported serial number |
| Signed firmware | `FirmwareRelease` and `DesiredFirmware` get a signature; the device verifies it. Needs key management for signing |
| Secure boot, measured boot | A property of the device; its result can become a reported feature and a diagnostic check |
| SBOM | `dotnet` and `npm` lock and restore data are the source; a release pipeline would publish CycloneDX files per image |
| Single sign-on | OpenID Connect only has to issue the same claims (`backend/src/Mip.Api/Sessions.cs`) |

## Before others use it

1. Change the four generated passwords, or set `MIP_SEED_DEMO_USERS=false` before the first start.
2. Use a certificate that browsers trust for the web server (`secrets/tls/web.crt`, `web.key`).
3. Set `MIP_ENABLE_SIMULATION=false` once real machines are connected.
4. Back up the MongoDB volume, the `api-files` volume and `secrets/`, and restrict who can reach the Docker host.

Report a problem privately to the repository's owner, not in a public issue.
