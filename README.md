# netbox-certificate-plugin (PKI)

A [NetBox](https://github.com/netbox-community/netbox) plugin that lets you manage Certificate Authorities and
Certificates directly in NetBox: track who requested what, which CA issued it, how it's enrolled (ACME/SCEP), and
where its material actually lives (a Vault URL, not the key itself), alongside the rest of your infrastructure data.

The plugin's Django app label is `netbox_pki`.

## Screenshots

### Certificates
![Certificates](docs/images/certificates.png)

### Certificate Authorities
![Certificate Authorities](docs/images/cert-authorities.png)

### Protocols
![Protocols](docs/images/protocols.png)

### Requestors
![Certificate Requestors](docs/images/requestors.png)

### Reports
![Certificate Reports](docs/images/report.png)

## Data model

| Model | Description |
| --- | --- |
| **Certificate** | An issued certificate: CN, issuing CA, status (including Revoked), optional NetBox Tenant, lifecycle dates, alternative names, and a reference to where its material lives (`private_key` is a Vault URL, never the key itself). |
| **CertificateAuthority** | A CA's own metadata: status, enrollment protocol, an optional parent CA (for intermediate/sub-CAs — a CSR can only be set when a parent is chosen, and a child's expiration can't outlive its parent's), a default certificate expiration for certs it issues, and optional CRL Distribution Points (one or more comma-separated URLs). |
| **CI Assignment** | Links a Certificate or Certificate Authority to the configuration items (CIs) it's deployed on — see [Assigned CIs](#assigned-cis). |
| **Requestor** | The team/entity that requested a Certificate or CA, optionally linked to NetBox Contacts and/or Contact Groups. |
| **Protocol** | Enrollment protocol configuration — ACME or SCEP — with fields required conditionally on the chosen type (e.g. DNS-01 challenge settings only when `acme_challenge_type` is `dns-01`; SCEP's endpoint/fingerprint/algorithm fields only when `type` is `scep`). |

All four models support NetBox's standard object features: tags, comments (Markdown), custom fields, and change
logging.

Validation rules enforced identically by the web UI and the REST API (see each model's `clean()` in
[`netbox_pki/models.py`](netbox_pki/models.py)):
- A CSR can only be set on a Certificate Authority if a parent CA is chosen.
- A CA cannot be its own parent.
- A child CA's expiration date cannot be later than its parent CA's expiration date.
- Protocol fields required for ACME (directory URL, challenge type, account key reference — plus DNS
  provider/credential when the challenge type is `dns-01`, and EAB key ID/HMAC reference when External Account
  Binding is required) or for SCEP (endpoint URL, CA fingerprint, challenge secret, encryption/digest algorithm,
  renewal mode) are enforced only for the selected protocol type.
- A Certificate's `certificate` and `private_key` (Vault URL) are required depending on its status, so the
  automation can fill them in later:

  | Status | Certificate | Private key |
  | --- | --- | --- |
  | Automatic - Requested, Automatic - Renew, Automatic - Error | optional | optional |
  | Automatic - CSR (the key already exists) | optional | **required** |
  | Automatic - Created, Manual, Revoked | **required** | **required** |
- A Certificate Authority's `crl_distribution_points` is optional: a single URL, or several separated by commas
  (e.g. `http://crl1.example.com/ca.crl, http://crl2.example.com/ca.crl`). Empty entries and URLs containing spaces
  are rejected; the value is stored as `url1, url2`.
- CNs don't have to be unique, so a renewed certificate or CA can coexist with its predecessor.
- `created_date`/`expiration_date` on Certificates and CAs default to today and `created_date + expiration`
  respectively when left blank; a Certificate's "Automatic" expiration inherits its issuing CA's expiration
  duration.

## Compatibility

| Plugin Version | NetBox Version | Python Version |
| --- | --- | --- |
| 1.0.x | 4.6.x | \>= 3.10 |

The pinned combination actually built and deployed by this repo's CI/CD pipeline is tracked in
[`versions.sh`](versions.sh) (currently NetBox `v4.6.8`).

## Installation

### Option A: existing NetBox installation

Install the plugin into NetBox's virtual environment:

```bash
source /opt/netbox/venv/bin/activate
pip install git+https://github.com/ThaseG/netbox-certificate-plugin.git
```

Enable it in `/opt/netbox/netbox/netbox/configuration.py` (or `plugins.py` if you split your config that way):

```python
PLUGINS = [
    "netbox_pki",
]
```

Then run migrations and collect static files as usual:

```bash
python manage.py migrate
python manage.py collectstatic --no-input
```

Restart NetBox (`systemctl restart netbox netbox-rq` or equivalent).

### Option B: Docker (bundled demo/CI stack)

This repo includes a Docker Compose deployment under [`ci/docker/`](ci/docker/) that builds NetBox with this plugin
baked in via [`ci/docker/Dockerfile-Plugins`](ci/docker/Dockerfile-Plugins). The only other plugin it bundles is
[netbox-docker-plugin](https://github.com/SaaShup/netbox-docker-plugin) (pinned in
[`ci/docker/plugin_requirements.txt`](ci/docker/plugin_requirements.txt)), so CI also covers assigning Docker
containers as CIs. It's what
[`.github/workflows/ci-cd.yml`](.github/workflows/ci-cd.yml) deploys automatically on every push. NetBox is served over
plain HTTP on host port `8081` (override with `NETBOX_HOST_PORT`). To run it yourself:

```bash
source versions.sh
cp ci/docker/.env.example ci/docker/.env   # fill in real values, see comments in the file
docker compose --env-file ci/docker/.env -f ci/docker/docker-compose.yml up -d --build
# then open http://localhost:8081/
```

## Usage

### Web UI

Once enabled, a **PKI** entry appears in NetBox's plugins navigation menu, listing Certificates, Certificate
Authorities, Requestors and Protocols. Each model gets the standard NetBox list/detail/add/edit/delete views; a
Certificate Authority's detail page also shows its child CAs and the certificates it has issued.

### Renewal buttons

A Certificate's or Certificate Authority's detail page has three extra buttons next to Clone / Edit / Delete. Each
acts immediately:

| Button | What it does | Needs permission |
| --- | --- | --- |
| **Renew & Replace** | Sets the status to *Automatic - Renew*. | change |
| **Create New with new Private Key** | Creates a copy with status *Automatic - Requested*, without the certificate, private key and CSR, and opens it. | add |
| **Create New with same Private Key** | Creates a copy with status *Automatic - Requested*, without the certificate (private key and CSR kept), and opens it. | add |

A copy keeps everything else (CA, CN, alternative names, requestor, tenant, description, comments, tags, custom
fields and assigned CIs). It gets fresh dates: created today, expiring after its expiration duration. The original
is left unchanged.

### Assigned CIs

Every Certificate and Certificate Authority has an **Assigned CIs** section in its edit form, with one multi-select
per CI type:

- Devices
- Virtual Machines
- Virtual Clusters
- Virtual Device Contexts
- Docker Containers — only when [netbox-docker-plugin](https://github.com/SaaShup/netbox-docker-plugin) is
  installed. Without it the field doesn't appear, and this plugin doesn't depend on it.

The assigned CIs are listed on the object's detail page and in an **Assigned CIs** column of the Certificate and CA
lists (and therefore the Certificate Report). Deleting a CI removes it from any certificates and CAs it was assigned
to.

In the REST API, `assigned_cis` is a list of `{"ci_type": "<app_label>.<model>", "ci_id": <id>}` (responses add the
CI's `display` name and `display_url`). Writing it replaces the whole list:

```bash
curl -X PATCH https://<netbox-host>/api/plugins/pki/certificates/<id>/ \
  -H "Authorization: Bearer nbt_<key>.<secret>" -H "Content-Type: application/json" \
  -d '{"assigned_cis": [{"ci_type": "dcim.device", "ci_id": 12}, {"ci_type": "virtualization.virtualmachine", "ci_id": 34}]}'
```

`ci_type` is one of `dcim.device`, `virtualization.virtualmachine`, `virtualization.cluster`,
`dcim.virtualdevicecontext` or `netbox_docker_plugin.container`.

### Certificate Report

**PKI → Reports → Certificate Report** gives an expiry overview of all certificates:

- Five counters on top: **Valid**, **Expired**, **Revoked**, **Expiration in 30 days** and **Expiration in 10
  days**. Revoked certificates (status *Revoked*) only count as Revoked, whatever their dates; the two
  "Expiration in" counters are subsets of Valid. Certificates without an expiration date aren't counted, and a note
  says how many there are.
- Below them, a table of every matching certificate, sorted by expiration date (soonest first) with a colour-coded
  **Days Left** column and the **Assigned CIs** each certificate affects. You can re-sort it by any column and export it to CSV.
- Filter both the counters and the table by **Certificate Authority** and/or **Tenant**. Click a counter to show only
  those certificates in the table, and click it again to show all of them.

The same expiry states are available as the `expiry_state` filter on the Certificates list and in the REST API
(`/api/plugins/pki/certificates/?expiry_state=expiring-30`).

### REST API

All models are exposed under `/api/plugins/pki/`, following NetBox's usual REST conventions (list/detail views,
filtering, `?brief=true`, bulk operations):

- `/api/plugins/pki/certificates/`
- `/api/plugins/pki/cas/`
- `/api/plugins/pki/requestors/`
- `/api/plugins/pki/protocols/`

Example — create a `Requestor`, then read it back:

```bash
curl -X POST https://<netbox-host>/api/plugins/pki/requestors/ \
  -H "Authorization: Bearer nbt_<key>.<secret>" \
  -H "Content-Type: application/json" \
  -d '{"name": "Firewall Team"}'

curl https://<netbox-host>/api/plugins/pki/requestors/ \
  -H "Authorization: Bearer nbt_<key>.<secret>"
```

(Use `Authorization: Token <value>` instead if you're using a legacy v1 API token.)

### Permissions

Access is controlled by NetBox's standard per-model permissions, e.g. `netbox_pki.view_certificate`,
`netbox_pki.add_certificate`, `netbox_pki.change_certificate`, `netbox_pki.delete_certificate` (and equivalently
for `certificateauthority`, `requestor` and `protocol`).

## Development

| Path | Purpose |
| --- | --- |
| [`netbox_pki/`](netbox_pki/) | The plugin itself — models, REST API, UI views, migrations, tests. |
| [`ci/docker/`](ci/docker/) | Docker Compose stack + Dockerfile used both for local runs and the CI/CD deploy. |
| [`ci/scripts/`](ci/scripts/) | Scripts used by the CI/CD pipeline (pre-cleanup, smoke tests, demo data seeding). |
| [`versions.sh`](versions.sh) | Single source of truth for the pinned NetBox version and the plugin's own release version. |
| [`pyproject.toml`](pyproject.toml) | Package metadata, plus `ruff` lint/format configuration. |

Run the test suite and linters the same way CI does:

```bash
ruff check netbox_pki/
ruff format --check netbox_pki/
python manage.py test netbox_pki
```

### CI/CD

[`.github/workflows/ci-cd.yml`](.github/workflows/ci-cd.yml) runs on every push, as seven staged jobs:

1. **Pre-Clean** — tears down this repo's own previously running stack *and wipes its named volumes*
   ([`ci/scripts/pre-cleanup.sh`](ci/scripts/pre-cleanup.sh)), so every deploy starts NetBox from a completely
   empty database. Never touches a sibling plugin's own stack.
2. **Code-Review** — `ruff`, `shellcheck`, `yamllint`, JSON validation of the seed data, and a check that
   `pyproject.toml`'s version matches `versions.sh`.
3. **Build** — builds the NetBox + plugin Docker image per `versions.sh`.
4. **CVE Scan** — scans the built image with [Trivy](https://trivy.dev/) for HIGH/CRITICAL vulnerabilities.
   Report-only: findings appear in the job log but don't block the deploy. Trivy's database cache (the
   `trivy-cache` Docker volume) is removed after the scan.
5. **Test** — deploys the stack, then runs `manage.py check`, a migration drift check, the Django test suite, and a live HTTP smoke test
   against the published port (session login + a full API POST/GET/PATCH/DELETE round trip).
6. **Test Deployment** — seeds the now-verified instance with demo data (tenants, a site with devices, VDCs, clusters and VMs to assign certificates to, contacts, contact groups, and one of
   every netbox_pki object type — Protocols, Requestors, Certificate Authorities including a parent/child pair,
   and Certificates) via the REST API ([`ci/scripts/test-deployment.py`](ci/scripts/test-deployment.py) +
   [`test-deployment.json`](ci/scripts/test-deployment.json)), so the showcase instance has real, linked objects to
   look at.
7. **Deploy** — tags the repo `v<NETBOX_PKI_PLUGIN_VERSION>` (from `versions.sh`), if that tag doesn't already
   exist.

The instance left running after a successful **Test** stage doubles as a live showcase — but since every deploy
wipes the database, it starts empty each time and never carries data over from a previous deploy. This is also why
the plugin's own migration ([`netbox_pki/migrations/0001_initial.py`](netbox_pki/migrations/0001_initial.py)) is
hand-edited in place for schema changes rather than accumulating incremental migration files: there's never an
already-migrated instance whose existing data a later migration would need to preserve.

## License

[MIT](LICENSE)
