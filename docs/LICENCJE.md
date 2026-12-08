# Licencjonowanie Runtime

Runtime can verify an offline Ed25519 license. Business Studio stores only the issuer's
public key; the private signing key must stay in a separate issuer tool and must never be
committed to this repository.

## Signed document

The document has this shape:

```json
{
  "payload": {
    "license_id": "lic-001",
    "customer_id": "customer-001",
    "installation_id": "installation-001",
    "activated_at": "2026-01-01T00:00:00Z",
    "expires_at": "2027-01-01T00:00:00Z"
  },
  "signature": "BASE64_ED25519_SIGNATURE"
}
```

The issuer signs the UTF-8 bytes of the payload serialized as JSON with sorted keys,
compact separators, and unescaped Unicode. The public key is the raw 32-byte Ed25519 key
or its Base64 form. Dates must include a timezone. A license is rejected when its
signature, claims, or installation ID do not match.

## Runtime integration

Create a `LicenseManager(public_key, installation_id, storage_path=...)` and pass it in
`RuntimeConfig.license_manager`. `storage_path` is a private file containing the current
signed license and a sanitized change history. The history contains license IDs, expiry
dates, timestamps, and document hashes; it does not expose signatures.

The API exposes:

- `GET /api/runtime/license` for status and expiry information.
- `GET /api/runtime/license/history` for administrators.
- `POST /api/runtime/license` for an authenticated Runtime administrator to install a
  replacement license, including during read-only mode.

The state is `active` until expiry, `reminder` for the following 14 days, then
`read_only`. During the reminder period, writes continue and the UI receives a renewal
message. In read-only mode the backend rejects mutating Runtime API calls with HTTP 423;
GET, HEAD, and OPTIONS remain available. No license transition deletes data.

When a `LicenseManager` is configured but has no valid license, Runtime fails closed and
allows reads only. If no manager is configured, the API reports `not_configured`; the
deployment must wire a manager before relying on license enforcement.
