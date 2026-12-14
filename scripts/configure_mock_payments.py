"""Opt a local DEBUG installation into mock payments without printing its signing secret."""

import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
path = ROOT / ".env"
if not path.exists():
    raise SystemExit("Create the local .env first; see README.")
lines = path.read_text(encoding="utf-8").splitlines()
values = {}
for line in lines:
    if "=" in line and not line.lstrip().startswith("#"):
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("\"'")
if values.get("DJANGO_DEBUG", "").lower() not in {"true", "1", "yes"}:
    raise SystemExit("Mock payment setup is restricted to local DEBUG configuration.")
secret = values.get("MOCK_PAYMENT_SECRET", "")
if len(secret) < 32 or secret.startswith("replace-") or secret == values.get("DJANGO_SECRET_KEY"):
    secret = secrets.token_urlsafe(48)
replacements = {"MOCK_PAYMENTS_ENABLED": "True", "MOCK_PAYMENT_SECRET": secret}
result = []
for line in lines:
    key = line.split("=", 1)[0].strip()
    if key in replacements:
        result.append(key + "=" + replacements.pop(key))
    else:
        result.append(line)
result.extend(key + "=" + value for key, value in replacements.items())
path.write_text("\n".join(result) + "\n", encoding="utf-8")
print("Local mock payments configured; signing secret was not printed.")
