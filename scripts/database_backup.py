"""Back up PostgreSQL including private photo bytes; restore/reset only named demo databases."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import environ
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

ROOT = Path(__file__).resolve().parents[1]


def main():
    sys.path.insert(0, str(ROOT / "backend"))
    from common.demo import demo_name

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["backup", "restore-demo", "reset-demo"])
    parser.add_argument("--file", type=Path)
    parser.add_argument("--database")
    parser.add_argument("--confirm")
    parser.add_argument("--bin", default="C:/Program Files/PostgreSQL/18/bin")
    args = parser.parse_args()
    env = environ.Env()
    environ.Env.read_env(ROOT / ".env", overwrite=False)
    info = conninfo_to_dict(env("DATABASE_URL"))
    current = info["dbname"]
    child_env = dict(os.environ)
    for key in ["host", "port", "user", "password", "sslmode"]:
        if key in info:
            child_env["PG" + key.upper()] = str(info[key])

    # Avoid ever passing a URL/password on a subprocess command line.
    def run(name, *arguments):
        suffix = ".exe" if os.name == "nt" else ""
        candidate = Path(args.bin) / (name + suffix)
        executable = str(candidate) if candidate.exists() else shutil.which(name)
        if not executable:
            raise ValueError("PostgreSQL command-line tools are required.")
        subprocess.run(
            [executable, *arguments],
            env=child_env,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )

    if args.action == "backup":
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        target = (args.file or ROOT / ".local" / "backups" / f"cashwater-{stamp}.dump").resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        # Reserve atomically; pg_dump writes only our newly created file.
        with target.open("xb"):
            pass
        try:
            run(
                "pg_dump",
                "--dbname",
                current,
                "--format=custom",
                "--no-owner",
                "--no-acl",
                "--file",
                str(target),
            )
            with target.open("rb") as source:
                digest = hashlib.file_digest(source, "sha256").hexdigest()
            target.with_suffix(target.suffix + ".json").write_text(
                json.dumps(
                    {
                        "created_at": datetime.now(UTC).isoformat(),
                        "sha256": digest,
                        "format": "postgresql-custom",
                        "includes": "database and private photo bytes",
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        print(f"Backup created: {target}")
        return
    target_name = demo_name(args.database or "", current)
    if args.confirm != target_name:
        raise ValueError("Repeat the explicit target name in --confirm.")
    if args.action == "restore-demo":
        if not args.file:
            raise ValueError("A backup --file is required.")
        dump = args.file.resolve(strict=True)
        manifest = json.loads(dump.with_suffix(dump.suffix + ".json").read_text(encoding="utf-8"))
        with dump.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != manifest["sha256"]:
                raise ValueError("Backup checksum mismatch.")
    admin_info = dict(info, dbname="postgres")
    with psycopg.connect(**admin_info, autocommit=True) as connection:
        exists = connection.execute(
            "SELECT 1 FROM pg_database WHERE datname=%s", [target_name]
        ).fetchone()
        if exists and args.action != "reset-demo":
            raise ValueError("Restore target already exists; choose a new demo name.")
        if exists:
            if connection.execute(
                "SELECT 1 FROM pg_stat_activity WHERE datname=%s", [target_name]
            ).fetchone():
                raise ValueError("Stop every connection to the demo database before reset.")
            connection.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(target_name)))
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target_name)))
    if args.action == "restore-demo":
        run(
            "pg_restore",
            "--dbname",
            target_name,
            "--no-owner",
            "--no-acl",
            "--single-transaction",
            str(dump),
        )
        print("Restored into the explicitly named new demo database.")
    else:
        print("Reset only the named demo database. Apply migrations and seed_demo next.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, psycopg.Error, subprocess.CalledProcessError, KeyError):
        raise SystemExit(
            "Database operation failed. Check arguments, target state and tools. "
            "No secrets printed."
        ) from None
