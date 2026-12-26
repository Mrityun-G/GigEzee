"""
Split backend/.env into what Cloud Run needs (deploy/gcp/deploy.sh runs this).

    python3 deploy/gcp/split_env.py backend/.env OUTDIR

Writes, under OUTDIR:
  env.yaml          plain settings, for `gcloud run deploy --env-vars-file`
  secrets/KEY       one file per secret value, for Secret Manager
  backup/KEY        settings only the backup job gets (never the API)

Empty values are skipped, so a setting left blank falls back to the app's
default exactly as it does today. GIGEZEE_ENV is always "production".
Values are never printed.
"""

import json
import os
import sys
from pathlib import Path

# Anything that would let someone read data, move money or sign requests.
SECRETS = {
    "DATABASE_URL",
    "SUPABASE_SERVICE_ROLE_KEY",
    "RAZORPAY_KEY_SECRET",
    "RAZORPAY_WEBHOOK_SECRET",
    "AZURE_SPEECH_KEY",
    "SARVAM_API_KEY",
    "GNANI_API_KEY",
    "COHERE_API_KEY",
    "ANTHROPIC_API_KEY",
    "TWILIO_AUTH_TOKEN",
    "SMTP_PASSWORD",
    "GIGEZEE_SECRET_KEY",
    "FIREBASE_SERVICE_ACCOUNT",
}

# backend/.env.example: the backup key is set ONLY where backups are taken,
# never on the API server.
BACKUP_ONLY = {"GIGEZEE_BACKUP_KEY", "GIGEZEE_BACKUP_DIR", "GIGEZEE_BACKUP_KEEP"}

# Kept in the file by switch_env.py so the move to Cloud SQL can be undone.
# It holds the Supabase password, so it never leaves the file.
KEPT_BACK = {"SUPABASE_DATABASE_URL"}

# Cloud Run sets PORT itself and refuses it as a variable.
RESERVED = {"PORT", "K_SERVICE", "K_REVISION", "K_CONFIGURATION"}


def parse(path):
    values = {}

    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()

        if not line or line.startswith("#") or "=" not in line:
            continue

        if line.startswith("export "):
            line = line[len("export "):]

        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()

        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]

        if value:
            values[key] = value

    return values


def main(env_file, out_dir):
    values = parse(env_file)
    out = Path(out_dir)
    (out / "secrets").mkdir(parents=True, exist_ok=True)
    (out / "backup").mkdir(parents=True, exist_ok=True)

    # FIREBASE_SERVICE_ACCOUNT may be a path to the key file; Cloud Run gets
    # the file's JSON instead, since the path won't exist in the container.
    account = values.get("FIREBASE_SERVICE_ACCOUNT", "")

    if account and not account.lstrip().startswith("{"):
        key_file = (Path(env_file).parent / account).expanduser()

        if not key_file.is_file():
            sys.exit(f"FIREBASE_SERVICE_ACCOUNT points at {account}, which doesn't exist")

        values["FIREBASE_SERVICE_ACCOUNT"] = key_file.read_text(encoding="utf-8")

    plain = {"GIGEZEE_ENV": "production"}

    for key, value in values.items():
        if key in RESERVED | KEPT_BACK or key == "GIGEZEE_ENV":
            continue

        if key in BACKUP_ONLY:
            target = out / "backup" / key
        elif key in SECRETS:
            target = out / "secrets" / key
        else:
            plain[key] = value
            continue

        target.write_text(value, encoding="utf-8")
        os.chmod(target, 0o600)

    # JSON is valid YAML, and json.dumps quotes every value safely
    (out / "env.yaml").write_text(
        "\n".join(f"{json.dumps(k)}: {json.dumps(v)}" for k, v in sorted(plain.items())) + "\n",
        encoding="utf-8",
    )

    missing = [k for k in ("DATABASE_URL",) if k not in values]

    if missing:
        sys.exit(f"{env_file} has no value for: {', '.join(missing)}")

    print(f"{len(plain)} plain settings, "
          f"{len(list((out / 'secrets').iterdir()))} secrets, "
          f"{len(list((out / 'backup').iterdir()))} backup-only")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)

    main(sys.argv[1], sys.argv[2])
