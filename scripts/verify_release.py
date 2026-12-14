"""Isolated Stage 10 loopback acceptance; never represents physical/client acceptance."""

import io
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import environ
import psycopg
from PIL import Image
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

root = Path(__file__).resolve().parents[1]
os.chdir(root)
python = sys.executable
env = environ.Env()
environ.Env.read_env(root / ".env", overwrite=False)
database_url = env("DATABASE_URL")
nonce = uuid4().hex[:12]
name = "cashwater_stage10_smoke_" + nonce
info = conninfo_to_dict(database_url)
info["dbname"] = "postgres"
parsed = urlsplit(database_url)
child_env = dict(
    os.environ,
    DATABASE_URL=urlunsplit(parsed._replace(path="/" + name)),
    DJANGO_DEBUG="True",
    LAN_HTTPS_MODE="False",
    CLIENT_ORIGINS="",
    DJANGO_ALLOWED_HOSTS="localhost,127.0.0.1",
    SIMULATED_OTP_ENABLED="True",
    MOCK_PAYMENTS_ENABLED="True",
    MOCK_PAYMENT_SECRET=env("MOCK_PAYMENT_SECRET"),
)
with socket.socket() as probe:
    probe.bind(("127.0.0.1", 0))
    server_port = probe.getsockname()[1]
base = f"http://127.0.0.1:{server_port}/api/v1/"
directory = root / ".local" / ("stage10-smoke-" + nonce)
directory.mkdir()
created, api = False, None


def request(path, data=None, token=None, expected=200, key=None, device=False, photo=False):
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = ("Device " if device else "Bearer ") + token
    if key:
        headers["Idempotency-Key"] = str(key)
    body = json.dumps(data).encode() if data is not None else None
    if photo:
        boundary = uuid4().hex
        parts = []
        for field, value in data.items():
            parts.append(
                (
                    f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"'
                    f"\r\n\r\n{value}\r\n"
                ).encode()
            )
        png = io.BytesIO()
        Image.new("RGB", (2, 2), "blue").save(png, format="PNG")
        parts.append(
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; '
                'filename="report.png"\r\nContent-Type: image/png\r\n\r\n'
            ).encode()
            + png.getvalue()
            + f"\r\n--{boundary}--\r\n".encode()
        )
        body = b"".join(parts)
        headers["Content-Type"] = "multipart/form-data; boundary=" + boundary
    req = urllib.request.Request(
        base + (path if "?" in path else path.rstrip("/") + "/"),
        data=body,
        headers=headers,
    )
    try:
        response = urllib.request.urlopen(req, timeout=15)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        assert response.status == expected, (path, response.status)
        assert response.headers.get("X-Request-ID")
        raw = response.read()
        return json.loads(raw) if raw else None


def provider(payment, status, event_name, repeat=1, currency="RWF", secret=None, expected=0):
    environment = dict(child_env)
    if secret:
        environment["MOCK_PAYMENT_SECRET"] = secret
    result = subprocess.run(
        [
            python,
            "backend/simulators/payments.py",
            "--provider-ref",
            payment["provider_ref"],
            "--amount-rwf",
            str(payment["amount_rwf"]),
            "--status",
            status,
            "--event-file",
            str(directory / (event_name + ".json")),
            "--repeat",
            str(repeat),
            "--currency",
            currency,
            "--base-url",
            base,
            "--allow-http-loopback",
            "--delay",
            "0.05",
        ],
        env=environment,
        capture_output=True,
        text=True,
    )
    assert result.returncode == expected, ("provider_exit", result.returncode)
    return [json.loads(line) for line in result.stdout.splitlines()] if expected == 0 else []


subprocess.run([python, "scripts/local_database.py", "start"], check=True)
try:
    with psycopg.connect(**info, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        created = True
    subprocess.run(
        [python, "backend/manage.py", "migrate", "--noinput"],
        check=True,
        env=child_env,
        stdout=subprocess.PIPE,
    )
    password = secrets.token_urlsafe(24)
    seed = {
        "password": password,
        "users": [
            {"phone": "+250781234560", "role": "administrator"},
            {"phone": "+250781234561", "role": "operator"},
            {"phone": "+250781234562", "role": "customer"},
            {"phone": "+250781234563", "role": "customer"},
            {"phone": "+250781234564", "role": "technician", "display_name": "Technician One"},
            {"phone": "+250781234565", "role": "technician", "display_name": "Technician Two"},
            {"phone": "+250781234566", "role": "operator", "branch_id": "east"},
        ],
    }
    bootstrap = (
        "from apps.portal.models import Branch; "
        'Branch.objects.get_or_create(code="east",defaults={"name":"East branch"}); '
        "import json,sys; from apps.accounts.models import User; data=json.load(sys.stdin); "
        '[User.objects.create_user(password=data["password"], is_phone_verified=True, **u) '
        'for u in data["users"]]'
    )
    subprocess.run(
        [python, "backend/manage.py", "shell", "-c", bootstrap],
        input=json.dumps(seed),
        text=True,
        capture_output=True,
        env=child_env,
        check=True,
    )
    with (root / ".local/release-http.log").open("w") as log:
        api = subprocess.Popen(
            [
                python,
                "-m",
                "waitress",
                f"--listen=127.0.0.1:{server_port}",
                "config.wsgi:application",
            ],
            env=child_env,
            cwd=root / "backend",
            stdout=log,
            stderr=log,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        for _ in range(60):
            if api.poll() is not None:
                raise RuntimeError("API process exited; inspect .local/release-http.log.")
            try:
                request("health")
                break
            except OSError:
                time.sleep(0.5)
        else:
            raise RuntimeError("API startup timed out")
        admin, operator, customer, other, technician, second_tech, east_operator = [
            request("auth/login", {"phone": u["phone"], "password": password})["access"]
            for u in seed["users"]
        ]
        tariff = request(
            "tariffs", {"price_rwf_per_liter": 100, "reason": "Live demo price."}, admin, 201
        )
        device = request(
            "devices/provision",
            {
                "meter_id": "CW-0001",
                "serial_number": "live-billing-1",
                "hardware_model": "ESP prototype",
                "reason": "Isolated Stage 10 verification.",
            },
            admin,
            201,
        )
        claim = request(
            "devices/claim",
            {
                "meter_id": "CW-0001",
                "claim_code": device["claim_code"],
                "address": "Supervised lab",
                "district": "Demo District",
                "sector": "Demo Sector",
                "cell": "Demo Cell",
                "village": "Demo Village",
                "latitude": "-1.944100",
                "longitude": "30.061900",
                "accuracy_m": None,
                "location_source": "manual",
                "location_consent": True,
                "pin_confirmed": True,
            },
            customer,
            201,
        )
        request(
            "claims/" + claim["id"] + "/decision",
            {"decision": "approve", "reason": "Verified lab installation."},
            operator,
        )
        import csv

        sys.path.insert(0, str(root / "backend"))
        from simulators.device import HTTPTransport, RetryableError, Simulator

        branch = request(
            "portal/branches",
            {
                "code": "north",
                "name": "North branch",
                "reason": "Administrator creates an explicit utility branch.",
            },
            admin,
            201,
        )
        request(
            "portal/branches",
            {
                "code": "forbidden",
                "name": "Forbidden",
                "reason": "Operator cannot create global utility scope.",
            },
            operator,
            403,
        )
        east_device = request(
            "devices/provision",
            {
                "meter_id": "CW-0002",
                "serial_number": "PORTAL-EAST",
                "hardware_model": "ESP",
                "reason": "Create a second branch device for live isolation checks.",
                "branch_id": "east",
            },
            admin,
            201,
        )
        east_claim = request(
            "devices/claim",
            {
                "meter_id": "CW-0002",
                "claim_code": east_device["claim_code"],
                "address": "East supervised lab",
                "district": "East district",
                "sector": "Demo Sector",
                "cell": "Demo Cell",
                "village": "Demo Village",
                "latitude": "-1.944100",
                "longitude": "30.061900",
                "accuracy_m": None,
                "location_source": "manual",
                "location_consent": True,
                "pin_confirmed": True,
            },
            other,
            201,
        )
        request(
            "claims/" + east_claim["id"] + "/decision",
            {"decision": "approve", "reason": "Cross branch approval must not be allowed."},
            operator,
            404,
        )
        request(
            "claims/" + east_claim["id"] + "/decision",
            {
                "decision": "approve",
                "reason": "Administrator verifies the east branch installation.",
            },
            admin,
        )
        assert request("portal/meters", token=operator)["count"] == 1
        assert request("portal/meters", token=east_operator)["results"][0]["meter_id"] == "CW-0002"
        assert request("portal/meters", token=admin)["count"] == 2
        assert request("portal/map", token=operator)["count"] == 1
        assert request("fleet/map", token=operator)["count"] == 1
        request("portal/meters/CW-0002", token=operator, expected=404)
        request("meters/CW-0002/control", token=operator, expected=404)
        request(
            "devices/CW-0002/lifecycle",
            {"action": "suspend", "reason": "Cross branch lifecycle change must be rejected."},
            operator,
            404,
        )
        transport = HTTPTransport(base, device["device_credential"], True)
        state_path = directory / "meter.json"
        sim = Simulator(state_path, "CW-0001")
        sim.record(0)
        sim.sync(transport)
        payment = request(
            "payments/mock", {"meter_id": "CW-0001", "amount_rwf": 500}, customer, 201, key=uuid4()
        )
        provider(payment, "successful", "primary", repeat=3)
        sim.sync(transport)
        sim.record(1000)
        sim.sync(transport)
        east_payment = request(
            "payments/mock", {"meter_id": "CW-0002", "amount_rwf": 500}, other, 201, key=uuid4()
        )
        provider(east_payment, "successful", "east")
        local = request("portal/metrics", token=operator)
        remote = request("portal/metrics", token=east_operator)
        combined = request("portal/metrics", token=admin)
        assert local["fleet"]["total"] == 1 and local["finance"]["money_received_rwf"] == 500
        assert (
            local["finance"]["pending_credit_ml"] == 0
            and local["finance"]["applied_grant_count"] == 1
        )
        assert (
            remote["finance"]["pending_credit_ml"] == 5000
            and combined["finance"]["money_received_rwf"] == 1000
        )
        assert request("payments", token=operator)["count"] == 1
        assert request("billing/ledger", token=operator)["count"] == 1
        assert (
            request("portal/grants/?status=issued", token=east_operator)["results"][0]["meter_id"]
            == "CW-0002"
        )
        request(
            "tariffs",
            {
                "price_rwf_per_liter": 200,
                "reason": "New effective tariff must retain historical frozen quotes.",
            },
            admin,
            201,
        )
        receipt = request("payments/" + payment["id"] + "/receipt", token=customer)
        assert receipt["volume_ml"] == 5000 and receipt["tariff_rwf_per_liter"] == 100
        config_body = {
            "reason": "Recorded device calibration and protection settings for live verification.",
            "pulses_per_liter": 500,
            "no_flow_timeout_seconds": 2,
            "coast_down_seconds": 1,
        }
        request("portal/meters/CW-0001/configuration", config_body, operator, 403)
        config = request("portal/meters/CW-0001/configuration", config_body, admin, 201)
        work = transport.poll()
        sim.process_work(work)
        assert (
            request("portal/meters/CW-0001/configuration", token=operator)[0]["state"] == "pending"
        )
        original_ack = transport.ack

        def lose_response(payload):
            original_ack(payload)
            raise RetryableError()

        transport.ack = lose_response
        try:
            sim.flush_acks(transport)
            raise AssertionError("Expected lost response")
        except RetryableError:
            pass
        transport.ack = original_ack
        sim = Simulator(state_path, "CW-0001")
        sim.flush_acks(transport)
        assert sim.state["device_settings"]["pulses_per_liter"] == 500
        assert (
            request("portal/meters/CW-0001/configuration", token=operator)[0]["state"] == "applied"
        )
        sim.record(1000)
        sim.sync(transport)
        assert sim.state["total_pulses"] == 950
        sim.record(0, interval=2, observed=True)
        sim.sync(transport)
        assert sim.state["safety_locked"] and sim.state["fault"] == "no_flow"
        report = request(
            "incidents/reports",
            {
                "meter_id": "CW-0001",
                "category": "leak",
                "description": '=HYPERLINK("https://example.invalid","formula")',
                "idempotency_key": str(uuid4()),
            },
            customer,
            201,
            photo=True,
        )
        queue = request("portal/incidents", token=operator)
        fault = next(row for row in queue["results"] if row["category"] == "no_flow")

        def key():
            return str(uuid4())

        request(
            "incidents/" + fault["id"] + "/actions",
            {
                "action": "triage",
                "reason": "Operator triaged the local safety fault.",
                "idempotency_key": key(),
            },
            operator,
        )
        tech_id = request("auth/me", token=technician)["id"]
        request(
            "incidents/" + fault["id"] + "/actions",
            {
                "action": "assign",
                "reason": "Assign an eligible technician in this branch.",
                "technician_id": tech_id,
                "idempotency_key": key(),
            },
            operator,
        )
        assert request("portal/incidents", token=technician)["count"] == 1
        assert request("portal/incidents", token=east_operator)["count"] == 0

        def csv_export(resource, token):
            req = urllib.request.Request(
                base + "portal/exports/" + resource + "/",
                headers={"Authorization": "Bearer " + token},
            )
            with urllib.request.urlopen(req, timeout=15) as response:
                assert response.headers["Cache-Control"] == "private, no-store"
                return list(csv.reader(io.StringIO(response.read().decode())))

        exported = csv_export("incidents", operator)
        assert any(row[-1].startswith("'=") for row in exported[1:])
        assert len(csv_export("incidents", technician)) == 2
        assert all("CW-0002" not in row for row in csv_export("registry", operator)[1:])
        request("portal/audit", token=technician, expected=403)
        request("portal/metrics", token=customer, expected=403)
        audit = request("portal/audit", token=operator)
        assert audit["count"] > 0 and all(row["branch"] == "prototype" for row in audit["results"])
        all_audit = request("portal/audit/?page_size=100", token=admin)
        encoded_audit = json.dumps(all_audit)
        assert (
            device["device_credential"] not in encoded_audit
            and device["claim_code"] not in encoded_audit
        )
        op_id = request("auth/me", token=operator)["id"]
        req = urllib.request.Request(
            base + "portal/staff/" + op_id + "/",
            data=json.dumps(
                {
                    "branch_id": "east",
                    "reason": "Administrator moves this operator to the east branch.",
                }
            ).encode(),
            method="PATCH",
            headers={"Authorization": "Bearer " + admin, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15) as response:
            assert response.status == 200
        request("portal/meters", token=operator, expected=401)
        new_operator = request(
            "auth/login", {"phone": seed["users"][1]["phone"], "password": password}
        )["access"]
        assert request("portal/meters", token=new_operator)["results"][0]["meter_id"] == "CW-0002"
        assert "paths" in request("schema", token=admin)
        # API observation timing, not rendered UI latency or physical actuation.
        customer = request(
            "auth/login", {"phone": seed["users"][2]["phone"], "password": password}
        )["access"]
        admin = request("auth/login", {"phone": seed["users"][0]["phone"], "password": password})[
            "access"
        ]
        # Use the independent east meter: the first deliberately retains its no-flow safety lock.
        timing_transport = HTTPTransport(base, east_device["device_credential"], True)
        timing_sim = Simulator(directory / "timing-meter.json", "CW-0002")
        timing_sim.record(0)
        timing_sim.sync(timing_transport)
        other = request("auth/login", {"phone": seed["users"][3]["phone"], "password": password})[
            "access"
        ]
        telemetry_times, topup_times = [], []
        for trial in range(20):
            trial_started = time.monotonic()
            if trial == 10:
                other = request(
                    "auth/login", {"phone": seed["users"][3]["phone"], "password": password}
                )["access"]
            started = time.monotonic()
            reading = timing_sim.record(10, observed=True)
            timing_sim.sync(timing_transport)
            shown = request("meters/CW-0002/summary", token=other)
            assert shown["measurement_at"] == reading["recorded_at"]
            assert shown["reported_credit_ml"] == timing_sim.state["credit_ml"]
            telemetry_times.append(round(time.monotonic() - started, 6))
            purchase = request(
                "payments/mock", {"meter_id": "CW-0002", "amount_rwf": 20}, other, 201, key=uuid4()
            )
            before_credit = timing_sim.state["credit_ml"]
            started = time.monotonic()
            provider(purchase, "successful", "timing-" + str(trial))
            timing_sim.sync(timing_transport)
            # Supply is confirmed from a fresh post-ACK observation, not the receipt alone.
            timing_sim.record(0, interval=0.1, observed=True)
            timing_sim.sync(timing_transport)
            shown = request("meters/CW-0002/summary", token=other)
            assert timing_sim.state["credit_ml"] == before_credit + 100
            assert shown["reported_credit_ml"] == timing_sim.state["credit_ml"]
            assert shown["pending_credit_ml"] == 0 and shown["supply_authorized"]
            topup_times.append(round(time.monotonic() - started, 6))
            time.sleep(max(0, 5 - (time.monotonic() - trial_started)))
        evidence = {
            "recorded_at": datetime.now(UTC).isoformat(),
            "mode": "loopback HTTP / Waitress / normal password hashing / simulator",
            "physical_results": "pending: hardware unavailable",
            "client_display_results": "pending: mobile and portal unavailable",
            "target_seconds": 10,
            "required_successes": 19,
            "minimum_trial_cadence_seconds": 5,
            "device_verification_cache": "60s, current DB stamp checked on every request",
            "backup_restore_verified": False,
            "private_photo_bytes_restored": False,
            "demo_reset_seed_verified": False,
            "telemetry_api_seconds": telemetry_times,
            "topup_api_seconds": topup_times,
        }
        evidence["telemetry_successes"] = sum(value <= 10 for value in telemetry_times)
        evidence["topup_successes"] = sum(value <= 10 for value in topup_times)
        evidence_path = root / "docs/acceptance/evidence/stage10-simulator.json"
        evidence_path.parent.mkdir(parents=True, exist_ok=True)
        evidence_path.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
        assert evidence["telemetry_successes"] >= 19 and evidence["topup_successes"] >= 19
        print("Recorded 20 telemetry and 20 applied-top-up API observation trials.", flush=True)
        # Prove dump/restore preserves table counts and private photo bytes in the same database.
        backup = directory / "acceptance.dump"
        subprocess.run(
            [python, "scripts/database_backup.py", "backup", "--file", str(backup)],
            env=child_env,
            check=True,
        )
        restored_name = "cashwater_demo_restore_" + nonce
        subprocess.run(
            [
                python,
                "scripts/database_backup.py",
                "restore-demo",
                "--file",
                str(backup),
                "--database",
                restored_name,
                "--confirm",
                restored_name,
            ],
            env=child_env,
            check=True,
        )
        try:
            tables = [
                "accounts_user",
                "devices_device",
                "billing_payment",
                "billing_creditgrant",
                "billing_ledgerentry",
                "portal_auditentry",
                "incidents_incident",
                "incidents_attachment",
            ]
            source_info = dict(info, dbname=name)
            restored_info = dict(info, dbname=restored_name)
            with (
                psycopg.connect(**source_info) as source,
                psycopg.connect(**restored_info) as restored,
            ):
                for table in tables:
                    query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
                    assert source.execute(query).fetchone() == restored.execute(query).fetchone()
                photo_query = "SELECT sha256, content FROM incidents_attachment ORDER BY id"
                original_photos = source.execute(photo_query).fetchall()
                assert (
                    original_photos and original_photos == restored.execute(photo_query).fetchall()
                )
            print("PostgreSQL backup/restore table-count verification passed.", flush=True)
            subprocess.run(
                [
                    python,
                    "scripts/database_backup.py",
                    "reset-demo",
                    "--database",
                    restored_name,
                    "--confirm",
                    restored_name,
                ],
                env=child_env,
                check=True,
            )
            seed_env = dict(
                child_env,
                DATABASE_URL=urlunsplit(parsed._replace(path="/" + restored_name)),
                DEMO_PASSWORD=password,
            )
            subprocess.run(
                [python, "backend/manage.py", "migrate", "--noinput"],
                env=seed_env,
                stdout=subprocess.PIPE,
                check=True,
            )
            subprocess.run([python, "backend/manage.py", "seed_demo"], env=seed_env, check=True)
            with psycopg.connect(**restored_info) as seeded:
                assert seeded.execute("SELECT count(*) FROM accounts_user").fetchone()[0] == 4
            refused = subprocess.run(
                [python, "backend/manage.py", "seed_demo"], env=seed_env, capture_output=True
            )
            assert refused.returncode != 0
            print("Explicit demo reset and guarded seed verification passed.", flush=True)
            evidence.update(
                backup_restore_verified=True,
                private_photo_bytes_restored=True,
                demo_reset_seed_verified=True,
            )
            evidence_path.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
        finally:
            assert restored_name.startswith("cashwater_demo_restore_")
            with psycopg.connect(**info, autocommit=True) as connection:
                connection.execute(
                    sql.SQL("DROP DATABASE {}").format(sql.Identifier(restored_name))
                )
        print(
            "LIVE STAGE 10 BACKEND PASSED: branch scope, financial totals, frozen tariffs, "
            "audit, safe CSV, technician permissions, configuration/reboot recovery, "
            "session revocation, latency samples and backup/restore.",
            flush=True,
        )
finally:
    if api:
        api.terminate()
        api.wait(timeout=15)
    if created:
        assert name.startswith("cashwater_stage10_smoke_") and len(name) == 36
        with psycopg.connect(**info, autocommit=True) as connection:
            connection.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
        print("Removed only the temporary payment smoke database.", flush=True)
    assert directory.resolve().is_relative_to((root / ".local").resolve())
    for path in directory.iterdir():
        assert path.is_file() and path.resolve().is_relative_to(directory.resolve())
        path.unlink()
    directory.rmdir()
    subprocess.run([python, "scripts/local_database.py", "stop"], check=True)
