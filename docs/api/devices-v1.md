# Devices, claims and installations API v1

Implemented in Stage 3. Base path `/api/v1/`; trailing slashes and Bearer authentication are required. All users must be active and phone-verified. Lists use the standard bounded pagination envelope. Errors use the shared JSON error envelope.

## Permission matrix

| Operation | Administrator | Operator | Customer | Technician |
| --- | --- | --- | --- | --- |
| Provision device, issue code, rotate credential | Yes | No | No | No |
| Submit claim | No | No | Yes, for self | No |
| Claims/installations/meters read | All prototype records | All prototype records | Own records only | No |
| Approve/reject claim, utility map, device events | Yes | Yes | No | No |
| Suspend/reactivate binding | Yes | Yes | No | No |
| Retire/supervised reassignment | Yes | No | No | No |

Technician installation/contact access arrives through assigned work orders in a later stage. Prior ownership never authorizes access to a replacement owner's claim, installation or current meter detail. Unrelated customer objects return 404; forbidden operation classes return 403. Anonymous/invalid authentication returns 401.

## Provisioning and secret handling

`POST devices/provision/` → 201:

```json
{"meter_id":"CW-0001","serial_number":"ESP-LAB-01","hardware_model":"ESP prototype","reason":"Provision supervised test hardware."}
```

Meter IDs match `CW-` plus 4–12 digits. Serial numbers normalize to uppercase and must contain 1–64 ASCII letters/digits/dots/underscores/hyphens, beginning with a letter/digit. Both identifiers are unique. Hardware model is required, maximum 100 characters; reasons are required, maximum 500.

Response:

```json
{
  "meter_id":"CW-0001",
  "device_credential":"CW-0001.<random-secret>",
  "claim_code":"<random-single-use-secret>",
  "claim_code_expires_at":"2026-12-14T12:00:00Z",
  "qr_payload":{
    "version":1,"meter_id":"CW-0001","claim_code":"<random-single-use-secret>",
    "expires_at":"2026-12-14T12:00:00Z"
  }
}
```

The device credential consists of a public meter-ID locator plus 32 random bytes encoded as URL-safe text. The full credential is hashed in storage and is returned only on provisioning or explicit rotation/handover. The locator supports the implemented [Stage 4 device authentication and telemetry](telemetry-v1.md).

Claim codes contain 24 random bytes encoded as URL-safe text, are stored as hashes, and expire after 24 hours. The frontend renders the JSON `qr_payload` as a QR code; the backend does not create a QR image. Scanning it supplies meter ID and code to the same claim request described below. Never log codes/credentials or put the device credential in the customer QR.

Duplicate ID/normalized serial returns 409 and does not overwrite credentials. A lost successful provisioning response cannot be replayed to retrieve its secrets. An administrator can replace the code or rotate the credential using the following endpoints:

- `POST devices/{meter_id}/claim-code/` with `{"reason":"Replace lost or expired code."}` → 200, claim-code/QR fields above without a device credential. Only an unassigned `provisioned` meter is eligible. Replacing a code revokes its predecessor.
- `POST devices/{meter_id}/credential/rotate/` with `{"reason":"Replace lost device credential."}` → 200 with `meter_id` and a new `device_credential`. Retired devices are ineligible. Rotation does not alter ownership, claim codes or supply authorization.

Raw credentials/codes and their hashes never appear in meter, claim, installation, map or event reads.

## Customer claim

`POST devices/claim/` → 201:

```json
{
  "meter_id":"CW-0001","claim_code":"<code-from-provisioning-or-QR>",
  "address":"Prototype laboratory","district":"Demo District","sector":"Demo Sector",
  "cell":"Demo Cell","village":"Demo Village",
  "latitude":"-1.944100","longitude":"30.061900","accuracy_m":null,
  "location_source":"manual","location_consent":true,"pin_confirmed":true
}
```

The authenticated customer is the claimant; caller-selected customer, ownership, approval and activation fields are rejected.

Location rules:

- Address and district/sector/cell/village are required. Address has a 255-character maximum, locality fields 100. Staff verify their accuracy before approval; there is no authoritative administrative-address lookup in this stage.
- Latitude/longitude have six decimal places and geographic bounds ±90/±180. API outputs decimal coordinates as strings. These are installation coordinates, not a leak position or continuous phone location.
- Both installation-location consent and pin confirmation must be true. These record permission to store the installation pin, separately from permission to read phone GPS.
- `location_source` is `gps` or `manual`. `accuracy_m` is optional/null when unavailable, otherwise nonnegative with two decimal places. Manual pins require null accuracy.
- If phone GPS permission is denied, submit a manually selected/confirmed pin with source `manual`. Location storage still requires consent.

A successful request consumes the code **at submission**, creates a pending immutable claim snapshot, and changes activation to `pending`. The customer has no active meter binding until approval. A code that expires after valid submission does not invalidate the queued claim. Invalid/expired/revoked/used codes, unavailable meters and occupied devices return generic 400; unsuccessful validation does not consume the code. Competing submissions permit only one pending claim.

The response contains `id`, `meter_id`, `customer` UUID, `status`, submission/decision timestamps, deciding staff UUID/reason, and the location snapshot. It never echoes the claim code. Claims are throttled to 10 attempts/minute per authenticated user in the development cache; 429 includes `Retry-After`. Database locks and constraints enforce single use independently of that cache limit.

## Queue and approval

- `GET claims/?status=pending` lists the approval queue for staff, or the customer's own claims. Allowed status filters: `pending`, `approved`, `rejected`, `cancelled`.
- `GET claims/{claim_id}/` returns one authorized claim, including its decision reason.
- `POST claims/{claim_id}/decision/`:

```json
{"decision":"approve","reason":"Customer identity, address and confirmed installation pin reviewed."}
```

`decision` is `approve` or `reject`; reason is required. Approval rechecks account eligibility, atomically creates one current installation and marks the claim approved/device active. Rejection records its reason and returns the device to provisioned; the used code stays consumed. A new claim then requires a newly issued code.

200 returns the updated claim. Repeated/competing terminal decisions return 409; the frontend can reload the claim to read the committed decision after a lost response. Approval cannot overwrite a binding. Location corrections require rejection/new claim rather than editing a submitted snapshot. No PATCH/DELETE workflow exists for claims or installations.

## Meter details, map and history

- `GET meters/`, `GET meters/{meter_id}/`: staff see the prototype registry; customers see only meters with a current installation assigned to them, including suspended meters.
- `GET installations/`, `GET installations/{installation_id}/`: staff see installation history; customers retain access to their own current and ended snapshots.
- `GET fleet/map/?district=Demo%20District&activation=active`: staff-only current installation pins. District matching is case-insensitive. Activation accepts the device states below. Archived installations remain in history rather than on the current map.
- `GET meters/{meter_id}/events/`: staff-only, newest-first audit events containing actor, action, reason, time and safe details. There is no public event-write endpoint.

Meter detail includes meter ID, serial/model, activation, creation time and `current_installation` (or null). The installation includes customer/claim/approver UUIDs, immutable location, `valid_from`, `valid_to`, and end reason. A customer can own multiple meters; one device has at most one current installation.

Stage 4 now supplies authenticated contact, snapshot, freshness and reported feedback fields; see [the telemetry contract](telemetry-v1.md). Without device evidence, connectivity/physical supply remain unknown. Approval/reactivation establishes account eligibility and never authorizes supply from reported credit alone. Credit/supply enforcement arrives later.

## Lifecycle and supervised reassignment

**Stage 6 update:** authoritative reconciliation now permits reassignment only with fresh verified zero credit, no pending/exception grants or unsettled payments, no unresolved integrity cases, active holds, pending commands or local safety faults. See [control-v1.md](control-v1.md).

`POST devices/{meter_id}/lifecycle/` with `action` and required reason:

| Action | Valid source | Result |
| --- | --- | --- |
| `suspend` | active | suspended; preserve installation |
| `reactivate` | suspended with eligible customer | active; preserve installation |
| `retire` | any state except retired | retired; end installation, cancel pending claim, revoke codes and make credential unusable |
| `reassign` | suspended with current installation and proof below | provisioned; end prior binding, rotate credential and issue fresh claim code |

Retirement is terminal. A lifecycle response has `meter_id` and `activation`; reassignment additionally returns fresh provisioning secrets/QR. All changes have an audit reason. Lifecycle actions currently change backend records; they are not acknowledged physical pump commands. Stage 6 supplies separate acknowledged control commands; offline changes cannot prove physical cutoff.

Prototype handover request:

```json
{
  "action":"reassign","reason":"Approved supervised laboratory handover.",
  "verified_remaining_ml":0,"verified_pending_grants":0,"supervised_reset_confirmed":true,
  "evidence":"Supervised ESP reset and inspection confirmed zero remaining credit and no outstanding grants."
}
```

Both counts must be integer zero. The existing request proof/evidence fields remain accepted; the backend also checks authoritative telemetry, grant, payment and control records. It never clears or transfers credit to permit handover. Lifetime volume, boot counters and grant sequences must persist; do not factory-reset accounting state.

The recipient then makes a fresh claim and receives a fresh approval. The former customer keeps their own historic snapshot but cannot inspect the new owner's location, claim or current meter state. Firmware identity must be updated during supervised handover while preserving counters; the backend does not claim to have remotely reset the hardware.

## Stage 9 branch scope

Administrator-only provisioning accepts optional `branch_id` (default: actor branch).
Administrators may choose any existing branch; operators may read/approve/manage only
their own branch through their permitted actions. The seeded branch is `prototype`.
A meter's branch is immutable after provision.
Current/historical customer ownership and technician assignment remain separate access
rules. Existing fleet/map routes enforce the same scope as the new
[portal routes](portal-v1.md).
