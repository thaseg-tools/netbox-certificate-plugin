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

The NetBox version this plugin is tested against is pinned in the shared
[netbox-plugins-ci](https://github.com/thaseg-tools/netbox-plugins-ci/blob/main/versions.sh) repo.

## Installation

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
| [`ci/scripts/`](ci/scripts/) | Smoke test and demo data seeding, run by the shared CI pipeline. |
| [`versions.sh`](versions.sh) | The plugin's release version. |
| [`pyproject.toml`](pyproject.toml) | Package metadata, plus `ruff` lint/format configuration. |

Run the test suite and linters the same way CI does:

```bash
ruff check netbox_pki/
ruff format --check netbox_pki/
python manage.py test netbox_pki
```

### CI/CD

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on every push to any branch. It only calls the shared
pipeline in [netbox-plugins-ci](https://github.com/thaseg-tools/netbox-plugins-ci), which tests this plugin on the
same NetBox as, and installed alongside, the organization's other plugins:

1. **lint** — checks that `pyproject.toml` and `versions.sh` have the same version, then runs `ruff` and `shellcheck`.
2. **test** — builds the image, starts NetBox on an empty database, then runs the system check, the missing-migrations
   check, the Django test suite, [`smoke-test.sh`](ci/scripts/smoke-test.sh) and
   [`test-deployment.py`](ci/scripts/test-deployment.py) (demo data from
   [`test-deployment.json`](ci/scripts/test-deployment.json)).
3. **release** (`main` only) — tags `v<NETBOX_PKI_PLUGIN_VERSION>`, if that tag doesn't already exist.

On `main` the instance stays up afterwards as a live showcase, and its database is wiped on every run. On other branches
it is removed after the run. The required secrets and variables are listed in the
[netbox-plugins-ci README](https://github.com/thaseg-tools/netbox-plugins-ci#readme).

Because the instance is never upgraded in place, the plugin's own migration
([`netbox_pki/migrations/0001_initial.py`](netbox_pki/migrations/0001_initial.py)) is hand-edited for schema changes
rather than accumulating incremental migration files.

## License

[MIT](LICENSE)
