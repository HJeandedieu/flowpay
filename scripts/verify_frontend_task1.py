"""Run Task 1 browser acceptance against isolated local services; no Git required."""

import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(os.environ.get("FLOWPAY_TEST_OUTPUT", str(ROOT / "implementation")))
OUT.mkdir(parents=True, exist_ok=True)
(ROOT / ".local").mkdir(exist_ok=True)
RUN = Path(tempfile.mkdtemp(prefix="task1-runtime-", dir=ROOT / ".local"))
(RUN / ".local").mkdir()
(RUN / "temp").mkdir()
PG = Path(os.environ.get("FLOWPAY_POSTGRES_BIN", "C:/Program Files/PostgreSQL/18/bin"))
PY = sys.executable
sys.dont_write_bytecode = True
os.chdir(ROOT)
processes = []
api_process = None
started = False
trace = []


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def run(command, env=None, cwd=ROOT):
    return subprocess.run(
        command,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def write(name, value):
    (OUT / name).write_text(json.dumps(value, indent=2, default=str), encoding="utf-8")


try:
    pg_port, api_port, front_port, control_port = port(), port(), port(), port()
    password, provider_secret = secrets.token_urlsafe(28), secrets.token_urlsafe(48)
    database_name = "flowpay_task1_" + uuid4().hex[:10]
    result = run(
        [
            str(PG / "initdb.exe"),
            "-D",
            str(RUN / "postgres"),
            "-U",
            "flowpay_test",
            "--auth=trust",
            "--encoding=UTF8",
            "--no-locale",
        ]
    )
    if result.returncode:
        raise RuntimeError("Isolated initdb failed; check installed PostgreSQL tools.")
    with (RUN / "pg-control.log").open("a") as log:
        result = subprocess.run(
            [
                str(PG / "pg_ctl.exe"),
                "-D",
                str(RUN / "postgres"),
                "-l",
                str(RUN / "postgres.log"),
                "-o",
                f"-h 127.0.0.1 -p {pg_port} -c shared_buffers=32MB -c max_connections=30",
                "-w",
                "start",
            ],
            stdout=log,
            stderr=log,
            timeout=45,
        )
    if result.returncode:
        raise RuntimeError("Isolated PostgreSQL failed to start.")
    started = True
    import psycopg

    with psycopg.connect(
        host="127.0.0.1", port=pg_port, user="flowpay_test", dbname="postgres", autocommit=True
    ) as connection:
        connection.execute("CREATE DATABASE " + database_name)
    frontend_url = f"http://127.0.0.1:{front_port}"
    api_url = f"http://127.0.0.1:{api_port}/api/v1/"
    child = dict(
        os.environ,
        DATABASE_URL=f"postgresql://flowpay_test@127.0.0.1:{pg_port}/{database_name}",
        DJANGO_SECRET_KEY=secrets.token_urlsafe(60),
        DJANGO_DEBUG="True",
        DB_SSL_REQUIRE="False",
        LAN_HTTPS_MODE="False",
        MOCK_PAYMENT_SECRET=provider_secret,
        MOCK_PAYMENTS_ENABLED="True",
        SIMULATED_OTP_ENABLED="True",
        CLIENT_ORIGINS=frontend_url,
        DJANGO_ALLOWED_HOSTS="localhost,127.0.0.1,testserver",
        DJANGO_SETTINGS_MODULE="task1_settings",
        PYTHONPATH=str(RUN),
        PYTHONDONTWRITEBYTECODE="1",
        TEMP=str(RUN / "temp"),
        TMP=str(RUN / "temp"),
        PYTHONUTF8="1",
    )
    (RUN / "task1_settings.py").write_text(
        'from config.settings import *\nBASE_DIR = __import__("pathlib").Path(__file__).parent\n'
        'MEDIA_ROOT = BASE_DIR / "media"\n',
        encoding="utf-8",
    )
    result = run([PY, "backend/manage.py", "migrate", "--noinput"], child)
    if result.returncode:
        raise RuntimeError("Isolated migrations failed.")
    os.environ.update(child)
    sys.path[:0] = [str(ROOT / "backend"), str(RUN)]
    import django

    django.setup()
    from apps.accounts.models import OTPChallenge, User
    from apps.accounts.services import simulated_code
    from apps.billing.models import CreditGrant, LedgerEntry, Payment
    from simulators.device import HTTPTransport, Simulator
    from simulators.payments import MockProviderClient, load_event

    roles = {}
    for i, role in enumerate(["administrator", "operator", "technician", "customer"]):
        user = User.objects.create_user(
            phone=f"+25078970010{i + 2}",
            password=password,
            display_name="Test " + role,
            role=role,
            is_phone_verified=True,
        )
        roles[role] = {"id": str(user.pk), "phone": user.phone}

    def start_api():
        log = (RUN / "api.log").open("a")
        process = subprocess.Popen(
            [PY, "-m", "waitress", f"--listen=127.0.0.1:{api_port}", "config.wsgi:application"],
            cwd=ROOT / "backend",
            env=child,
            stdout=log,
            stderr=log,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        processes.append(process)
        return process

    def request(path, data=None, token=None, headers=None, method=None):
        hdr = {"Content-Type": "application/json", **(headers or {})}
        if token:
            hdr["Authorization"] = "Bearer " + token
        req = Request(
            api_url + path,
            data=json.dumps(data).encode() if data is not None else None,
            headers=hdr,
            method=method,
        )
        begin = time.perf_counter()
        try:
            with urlopen(req, timeout=15) as response:
                status, body = response.status, json.load(response)
        except HTTPError as exc:
            raise RuntimeError(f"{req.get_method()} {path} returned HTTP {exc.code}") from None
        trace.append(
            {
                "method": req.get_method(),
                "path": path.split("?")[0],
                "status": status,
                "ms": round((time.perf_counter() - begin) * 1000),
            }
        )
        return body

    def wait_api():
        for _ in range(60):
            try:
                request("health/")
                return
            except OSError:
                time.sleep(0.25)
        raise RuntimeError("Isolated API did not become ready.")

    api_process = start_api()
    wait_api()
    admin = request(
        "auth/login/", {"phone": roles["administrator"]["phone"], "password": password}
    )["access"]
    request(
        "tariffs/", {"price_rwf_per_liter": 100, "reason": "Isolated Task 1 test tariff."}, admin
    )
    device = request(
        "devices/provision/",
        {
            "meter_id": "CW-9001",
            "serial_number": "TASK1-SYNTHETIC",
            "hardware_model": "Software simulator only",
            "reason": "Isolated frontend acceptance fixture.",
        },
        admin,
    )
    simulator = Simulator(RUN / "meter.json", "CW-9001")
    transport = HTTPTransport(api_url, device["device_credential"], True)

    if os.environ.get("FLOWPAY_INVESTIGATE_SIMULATOR") == "1":
        import ctypes
        from ctypes import wintypes

        probe = Simulator(RUN / "persistence-probe.json", "CW-9999")
        saves = 0
        natural_error = None
        try:
            for _ in range(250):
                probe.save()
                saves += 1
        except OSError as exc:
            natural_error = {"type": type(exc).__name__, "winerror": exc.winerror}
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.CreateFileW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
        ]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.CreateFileW(str(probe.path), 0x80000000, 3, None, 3, 0, None)
        locked_error = None
        try:
            if handle == wintypes.HANDLE(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                probe.save()
            except OSError as exc:
                locked_error = {"type": type(exc).__name__, "winerror": exc.winerror}
        finally:
            if handle != wintypes.HANDLE(-1).value:
                kernel.CloseHandle(handle)
        post_close = "PASS"
        try:
            probe.save()
            Simulator(probe.path, "CW-9999")
        except OSError as exc:
            post_close = {"type": type(exc).__name__, "winerror": exc.winerror}
        regression = run([
            PY, "backend/manage.py", "test",
            "tests.test_operations.OperationsTests.test_simulator_lost_ack_reboot_offline_cutoff_and_recovery",
            "--noinput", "--verbosity", "1",
        ], child)
        write("simulator-investigation.json", {
            "isolated_cluster": True, "unmodified_simulator": True,
            "normal_saves": saves, "natural_error": natural_error,
            "controlled_destination_handle_without_delete_sharing": locked_error,
            "save_and_checksum_reload_after_handle_close": post_close,
            "original_regression_exit": regression.returncode,
            "original_regression_output": (regression.stdout + regression.stderr)[-5000:],
            "historical_lock_owner": (
                "UNKNOWN; controlled reproduction is not proof of its identity"
            ),
        })

    def action(name, data):
        global api_process, simulator
        from django.db import close_old_connections

        close_old_connections()
        if name == "setup":
            return {
                "roles": roles,
                "meter_id": "CW-9001",
                "claim_code": device["claim_code"],
                "api_url": api_url,
            }
        if name == "otp":
            challenge = OTPChallenge.objects.filter(user__phone="+250789700101").latest(
                "created_at"
            )
            return {"code": simulated_code(challenge.id)}
        if name == "sync":
            simulator.record(0)
            simulator.sync(transport)
            simulator.record(0, observed=simulator.eligible())
            simulator.sync(transport)
            return {"credit_ml": simulator.state["credit_ml"], "eligible": simulator.eligible()}
        if name == "callback":
            payment = Payment.objects.get(pk=data["payment"])
            status = data.get("status", "successful")
            event = load_event(
                RUN / (str(payment.pk) + status + ".json"),
                payment.provider_ref,
                status,
                payment.amount_rwf,
            )
            provider = MockProviderClient(api_url, provider_secret, True)
            first, replay = provider.send(event), provider.send(event)
            return {
                "received": first,
                "replay": replay,
                "grants": CreditGrant.objects.filter(payment=payment).count(),
                "ledger": LedgerEntry.objects.filter(payment=payment).count(),
            }
        if name == "sample":
            reading = simulator.record(int(data.get("consume_ml", 0)), observed=True)
            simulator.sync(transport)
            return {
                "credit_ml": simulator.state["credit_ml"],
                "total_ml": simulator.state["total_ml"],
                "flow_lpm": reading["flow_lpm"],
            }
        if name == "leak-samples":
            for _ in range(3):
                simulator.record(100, interval=1, observed=True)
                simulator.sync(transport)
                time.sleep(1.1)
            return {"credit_ml": simulator.state["credit_ml"]}
        if name == "queue-offline":
            simulator.record(500, observed=True)
            return {"durable_credit_ml": simulator.state["credit_ml"]}
        if name == "reboot-recover":
            simulator = Simulator(RUN / "meter.json", "CW-9001")
            simulator.sync(transport)
            simulator.record(0)
            simulator.sync(transport)
            return {"credit_ml": simulator.state["credit_ml"]}
        if name == "counts":
            return {"payments": Payment.objects.count(), "grants": CreditGrant.objects.count()}
        if name == "stop-api":
            api_process.terminate()
            api_process.wait(timeout=15)
            return {"stopped": "only audit-owned API"}
        if name == "start-api":
            api_process = start_api()
            wait_api()
            return {"running": True}
        raise ValueError("Unsupported local test control")

    class Control(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            try:
                data = json.loads(
                    self.rfile.read(int(self.headers.get("Content-Length", 0))) or "{}"
                )
                body = json.dumps(action(self.path.strip("/"), data), default=str).encode()
                self.send_response(200)
            except Exception as exc:
                body = json.dumps({"error": str(exc), "type": type(exc).__name__}).encode()
                self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

    control = ThreadingHTTPServer(("127.0.0.1", control_port), Control)
    threading.Thread(target=control.serve_forever, daemon=True).start()
    log = (RUN / "frontend.log").open("w")
    frontend = subprocess.Popen(
        ["node", "frontend/server.mjs"],
        cwd=ROOT,
        env=dict(child, PORT=str(front_port), FLOWPAY_API_URL=api_url, FLOWPAY_ENABLE_FIXTURES="0"),
        stdout=log,
        stderr=log,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    processes.append(frontend)
    result = run(
        ["node", os.environ.get("FLOWPAY_BROWSER_TEST", "frontend/tests/task1.cjs")],
        dict(
            child,
            TASK1_FRONTEND=frontend_url,
            TASK_OUTPUT=str(OUT),
            TASK1_API=api_url,
            TASK1_CONTROL=f"http://127.0.0.1:{control_port}",
            TASK1_PASSWORD=password,
        ),
    )
    write(
        "task1-browser-run.json",
        {
            "exit": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "scope": (
                "Fresh separate PostgreSQL cluster; actual API; no Git dependency; "
                "backend/simulator unchanged."
            ),
        },
    )
    write("task1-api-trace.json", trace)
    print("Task 1 browser acceptance exit:", result.returncode, flush=True)
    if result.returncode:
        print(result.stderr[-1800:], flush=True)
    exit_code = result.returncode
except Exception as exc:
    write("task1-startup-blocker.json", {"error": str(exc), "type": type(exc).__name__})
    print("Task 1 isolated startup blocked:", type(exc).__name__, str(exc), flush=True)
    exit_code = 1
finally:
    for process in reversed(processes):
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=15)
    if started:
        with (RUN / "pg-control.log").open("a") as log:
            subprocess.run(
                [str(PG / "pg_ctl.exe"), "-D", str(RUN / "postgres"), "-m", "fast", "-w", "stop"],
                stdout=log,
                stderr=log,
                timeout=45,
            )
    write(
        "task1-isolation.json",
        {
            "runtime_directory": str(RUN),
            "isolated_cluster": True,
            "main_database_touched": False,
            "shared_services_stopped": False,
            "test_services_stopped": True,
            "runtime_not_for_sharing": True,
        },
    )
sys.exit(exit_code)
