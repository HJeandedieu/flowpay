"""Bootstrap/start an isolated loopback PostgreSQL cluster. Never touches system clusters."""

import argparse
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "start", "stop"])
    parser.add_argument("--bin", default="C:/Program Files/PostgreSQL/18/bin")
    args = parser.parse_args()
    suffix = ".exe" if sys.platform == "win32" else ""

    def executable(name):
        candidate = Path(args.bin) / (name + suffix)
        return str(candidate) if candidate.exists() else (shutil.which(name) or name)

    cluster = LOCAL / "postgres"
    if args.action == "init":
        if (ROOT / ".env").exists() or cluster.exists():
            parser.error("Existing .env or cluster found; refusing to replace it. See README.")
        LOCAL.mkdir(exist_ok=True)
        password = secrets.token_hex(24)
        password_file = LOCAL / "pg-password"
        password_file.write_text(password, encoding="utf-8")
        try:
            subprocess.run(
                [
                    executable("initdb"),
                    "-D",
                    str(cluster),
                    "-U",
                    "cashwater",
                    "--auth=scram-sha-256",
                    "--encoding=UTF8",
                    f"--pwfile={password_file}",
                ],
                check=True,
            )
        finally:
            password_file.unlink(missing_ok=True)
        (ROOT / ".env").write_text(
            "DJANGO_DEBUG=True\nSIMULATED_OTP_ENABLED=True\nDJANGO_SECRET_KEY="
            + secrets.token_urlsafe(60)
            + "\nMOCK_PAYMENTS_ENABLED=True\nMOCK_PAYMENT_SECRET="
            + secrets.token_urlsafe(48)
            + "\nDJANGO_ALLOWED_HOSTS=localhost,127.0.0.1\nDATABASE_URL=postgresql://cashwater:"
            + password
            + "@127.0.0.1:55432/cashwater\nDB_SSL_REQUIRE=False\n",
            encoding="utf-8",
        )
        print("Initialized. Run start next, then create the database using the README command.")
        return
    if args.action == "stop":
        subprocess.run(
            [executable("pg_ctl"), "-D", str(cluster), "-m", "fast", "-w", "stop"], check=True
        )
        return
    if not (cluster / "PG_VERSION").exists():
        parser.error("Project cluster is not initialized. Run init first.")
    probe = subprocess.run(
        [executable("pg_ctl"), "-D", str(cluster), "status"], capture_output=True
    )
    if probe.returncode == 0:
        print("Project PostgreSQL cluster is already running.")
        return
    # Spawn the server without a visible terminal; redirect all handles so it survives this helper.
    with (LOCAL / "postgres.log").open("ab") as log:
        subprocess.Popen(
            [
                executable("postgres"),
                "-D",
                str(cluster),
                "-h",
                "127.0.0.1",
                "-p",
                "55432",
                "-c",
                "shared_buffers=32MB",
                "-c",
                "max_connections=30",
            ],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            start_new_session=os.name != "nt",
        )
    for _ in range(30):
        result = subprocess.run(
            [executable("pg_isready"), "-h", "127.0.0.1", "-p", "55432"],
            capture_output=True,
        )
        if result.returncode == 0:
            print("PostgreSQL is ready on 127.0.0.1:55432.")
            return
        time.sleep(0.5)
    raise SystemExit("Database did not become ready; inspect .local/postgres.log.")


if __name__ == "__main__":
    main()
