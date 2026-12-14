"""Persistent, named local demonstration database; real API, software devices only."""

import argparse
import ctypes
import json
import os
import secrets
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local" / "presentation-demo"
CONFIG = LOCAL / "private.json"
API = "http://127.0.0.1:8010/api/v1/"
WEB = "http://127.0.0.1:2830"
DB = "cashwater_demo_presentation"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
os.chdir(ROOT)
sys.dont_write_bytecode = True


def read():
    value = json.loads(CONFIG.read_text(encoding="utf-8"))
    if value["database"] != DB or not value["environment"]["DATABASE_URL"].endswith("/" + DB):
        raise RuntimeError("Demo target guard failed; refusing to use another database.")
    return value


def write(value):
    temporary = LOCAL / ("private-" + str(uuid4()) + ".tmp")
    temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
    for attempt in range(10):
        try:
            os.replace(temporary, CONFIG)
            return
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.05)


def environment(value):
    return dict(os.environ, **value["environment"])


def manage(value, *args):
    result = subprocess.run(
        [sys.executable, "backend/manage.py", *args],
        env=environment(value),
        capture_output=True,
        text=True,
        encoding="utf-8",
        creationflags=HIDDEN,
    )
    if result.returncode:
        raise RuntimeError(result.stderr[-1500:])
    return result.stdout.strip()


def request(path, data=None, token=None, key=None, method=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if key:
        headers["Idempotency-Key"] = key
    req = Request(
        API + path,
        data=json.dumps(data).encode() if data is not None else None,
        headers=headers,
        method=method,
    )
    try:
        with urlopen(req, timeout=30) as response:
            return json.load(response)
    except HTTPError as error:
        detail = json.loads(error.read()).get("error", {})
        raise RuntimeError(f"HTTP {error.code}: {detail.get('details')}") from None


def login(value, role="administrator", phone=None):
    phone = phone or value["roles"][role]["phone"]
    return request("auth/login/", {"phone": phone, "password": value["password"]})


def identity(pid):
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        exit_code = wintypes.DWORD()
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(exit_code)) or exit_code.value != 259:
            return None
        created, exited, kernel_time, user = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(
            handle,
            ctypes.byref(created),
            ctypes.byref(exited),
            ctypes.byref(kernel_time),
            ctypes.byref(user),
        ):
            return None
        return created.dwLowDateTime + (created.dwHighDateTime << 32)
    finally:
        kernel.CloseHandle(handle)


def launch(value, name, args, extra=None, cwd=ROOT):
    old = value.get("processes", {}).get(name)
    if old and identity(old["pid"]) == old["created"]:
        return
    with (LOCAL / (name + ".log")).open("a", encoding="utf-8") as log:
        process = subprocess.Popen(
            args,
            cwd=cwd,
            env=dict(environment(value), **(extra or {})),
            stdout=log,
            stderr=log,
            creationflags=HIDDEN,
        )
    time.sleep(0.3)
    if process.poll() is not None:
        raise RuntimeError("Demo service failed: " + name + "; inspect its private log.")
    value.setdefault("processes", {})[name] = {"pid": process.pid, "created": identity(process.pid)}
    write(value)


def start():
    value = read()
    launch(
        value,
        "api",
        [sys.executable, "-m", "waitress", "--listen=127.0.0.1:8010", "config.wsgi:application"],
        cwd=ROOT / "backend",
    )
    for _ in range(60):
        try:
            request("health/")
            break
        except OSError:
            time.sleep(0.25)
    else:
        raise RuntimeError("Demo API did not start; see private api.log.")
    launch(
        value,
        "frontend",
        ["node", "frontend/server.mjs"],
        {
            "PORT": "2830",
            "FLOWPAY_API_URL": API,
            "FLOWPAY_ENABLE_FIXTURES": "0",
            "FLOWPAY_DEMO_LABEL": "SIMULATED data · no hardware or real money",
        },
    )
    launch(value, "devices", [sys.executable, str(Path(__file__).resolve()), "runner"])
    launch(
        value,
        "maintenance",
        [sys.executable, "backend/manage.py", "maintain_backend", "--watch", "--interval", "5"],
    )
    print("Demo running: " + WEB + "/app.html#/signin")


def command(action, meter, **fields):
    read()  # Fixed named-database guard, even for local software commands.
    folder = LOCAL / "commands"
    folder.mkdir(exist_ok=True)
    name = str(uuid4())
    path = folder / (name + ".json")
    path.write_text(json.dumps({"action": action, "meter": meter, **fields}), encoding="utf-8")
    result = folder / (name + ".result")
    for _ in range(180):
        if result.exists():
            data = json.loads(result.read_text(encoding="utf-8"))
            if "error" in data:
                raise RuntimeError(data["error"])
            return data
        time.sleep(0.25)
    raise RuntimeError("Software device did not answer. Check devices.log; do not reset its state.")


def runner():
    sys.path.insert(0, str(ROOT / "backend"))
    from simulators.device import HTTPTransport, Simulator, SimulatorError, state_lock

    objects = {}
    with ExitStack() as locks:

        def device(meter):
            value = read()
            if meter not in value["meters"]:
                raise RuntimeError("Only devices provisioned in this demo may be simulated.")
            if meter not in objects:
                path = LOCAL / (meter + ".json")
                locks.enter_context(state_lock(str(path)))
                objects[meter] = (
                    Simulator(path, meter),
                    HTTPTransport(API, value["meters"][meter]["credential"], True),
                )
            return objects[meter]

        def sample(meter, ml=0, flush=True):
            sim, transport = device(meter)
            sim.record(ml, observed=True if ml else False if not sim.eligible() else None)
            if flush:
                sim.sync(transport)
            return {"credit_ml": sim.state["credit_ml"], "total_ml": sim.state["total_ml"]}

        due = 0
        while True:
            folder = LOCAL / "commands"
            folder.mkdir(exist_ok=True)
            for path in sorted(folder.glob("*.json")):
                result = path.with_suffix(".result")
                if result.exists():
                    continue
                try:
                    task = json.loads(path.read_text(encoding="utf-8"))
                    meter, action = task["meter"], task["action"]
                    sim, transport = device(meter)
                    value = read()
                    if action == "offline":
                        value["meters"][meter]["online"] = False
                        write(value)
                        data = sample(meter, int(task.get("ml", 0)), False)
                    elif action in ["online", "reboot"]:
                        if action == "reboot":
                            objects[meter] = (
                                type(sim)(LOCAL / (meter + ".json"), meter),
                                transport,
                            )
                            sim = objects[meter][0]
                        sim.sync(transport)
                        value["meters"][meter]["online"] = True
                        write(value)
                        data = sample(meter)
                    elif action == "flow":
                        value["meters"][meter]["flow_ml"] = int(task["ml"])
                        write(value)
                        data = sample(meter)
                    elif action == "leak":
                        for _ in range(3):
                            sim.record(100, interval=1, observed=True)
                            sim.sync(transport)
                            time.sleep(1.1)
                        data = sample(meter)
                    else:
                        data = sample(meter, int(task.get("ml", 0)))
                    result.write_text(json.dumps(data), encoding="utf-8")
                except json.JSONDecodeError:
                    continue
                except (OSError, SimulatorError) as error:
                    result.write_text(json.dumps({"error": str(error)}), encoding="utf-8")
                    # Stop rather than acknowledge work retained only in memory after a failed save.
                    raise
                except Exception as error:
                    result.write_text(json.dumps({"error": str(error)}), encoding="utf-8")
            if time.monotonic() >= due:
                for meter, settings in read()["meters"].items():
                    if settings.get("online"):
                        try:
                            sample(meter, settings.get("flow_ml", 0))
                        except (OSError, SimulatorError):
                            raise
                        except Exception as error:
                            print(meter, type(error).__name__, str(error), flush=True)
                due = time.monotonic() + 5
            time.sleep(0.2)


def settle(value, payment, status="successful"):
    sys.path.insert(0, str(ROOT / "backend"))
    from simulators.payments import MockProviderClient, load_event

    event = load_event(
        LOCAL / (payment["id"] + "-" + status + ".event.json"),
        payment["provider_ref"],
        status,
        payment["amount_rwf"],
    )
    provider = MockProviderClient(API, value["environment"]["MOCK_PAYMENT_SECRET"], True)
    return provider.send(event)


def purchase(value, token, meter, amount):
    quote = request("payments/preview/", {"meter_id": meter, "amount_rwf": amount}, token)
    return request(
        "payments/mock/",
        {"meter_id": meter, "amount_rwf": amount, "tariff_version": quote["tariff_version"]},
        token,
        str(uuid4()),
    )


def provision(value, token, meter):
    data = request(
        "devices/provision/",
        {
            "meter_id": meter,
            "serial_number": "SIM-" + meter,
            "hardware_model": "SIMULATED software meter; no hardware",
            "reason": "Isolated local presentation simulation only.",
        },
        token,
    )
    value = read()
    value["meters"][meter] = {
        "credential": data["device_credential"],
        "claim_code": data["claim_code"],
        "online": False,
        "flow_ml": 0,
    }
    write(value)
    return data


def claim(token, meter, code, offset=0):
    return request(
        "devices/claim/",
        {
            "meter_id": meter,
            "claim_code": code,
            "address": "SIMULATED presentation site " + meter,
            "district": "SIMULATED district",
            "sector": "Demo sector",
            "cell": "Demo cell",
            "village": "Demo village",
            "latitude": str(-2 - offset * 0.01),
            "longitude": str(30 + offset * 0.01),
            "location_source": "manual",
            "accuracy_m": None,
            "location_consent": True,
            "pin_confirmed": True,
        },
        token,
    )


def approve(token, item):
    request(
        "claims/" + item["id"] + "/decision/",
        {"decision": "approve", "reason": "Approve explicitly simulated local installation."},
        token,
    )


def setup():
    if CONFIG.exists():
        if not read().get("seed_complete"):
            raise RuntimeError("Incomplete demo setup retained; inspect status before resuming.")
        start()
        print("Existing demo retained; no reset/reseed performed.")
        return
    import socket

    for number in [8010, 2830]:
        with socket.socket() as check:
            check.bind(("127.0.0.1", number))
    import environ
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    LOCAL.mkdir(parents=True, exist_ok=True)
    env = environ.Env()
    environ.Env.read_env(ROOT / ".env", overwrite=False)
    primary = conninfo_to_dict(env("DATABASE_URL"))
    if primary["dbname"] == DB:
        raise RuntimeError("Ordinary configuration already points at the demo; refusing setup.")
    admin = dict(primary, dbname="postgres")
    role, db_password = "flowpay_presentation", secrets.token_urlsafe(30)
    with psycopg.connect(make_conninfo(**admin), autocommit=True) as db:
        if db.execute("SELECT 1 FROM pg_database WHERE datname=%s", [DB]).fetchone():
            raise RuntimeError(
                "Named demo DB already exists without this setup file; left untouched."
            )
        if db.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", [role]).fetchone():
            raise RuntimeError("Demo role already exists without setup file; left untouched.")
        db.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE").format(
                sql.Identifier(role), sql.Literal(db_password)
            )
        )
        db.execute(
            sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(DB), sql.Identifier(role))
        )
    from urllib.parse import quote

    host, port = primary.get("host", "127.0.0.1"), primary.get("port", "55432")
    value = {
        "database": DB,
        "ordinary_database": primary["dbname"],
        "password": "FlowPay-Demo-" + secrets.token_urlsafe(9),
        "roles": {},
        "meters": {},
        "environment": {
            "DATABASE_URL": f"postgresql://{role}:{quote(db_password)}@{host}:{port}/{DB}",
            "DJANGO_SETTINGS_MODULE": "presentation_settings",
            "PYTHONPATH": str(LOCAL),
            "DJANGO_SECRET_KEY": secrets.token_urlsafe(60),
            "MOCK_PAYMENT_SECRET": secrets.token_urlsafe(48),
            "DJANGO_DEBUG": "True",
            "LAN_HTTPS_MODE": "False",
            "DB_SSL_REQUIRE": "False",
            "MOCK_PAYMENTS_ENABLED": "True",
            "SIMULATED_OTP_ENABLED": "True",
            "DJANGO_ALLOWED_HOSTS": "localhost,127.0.0.1",
            "CLIENT_ORIGINS": WEB,
            "PYTHONDONTWRITEBYTECODE": "1",
        },
    }
    write(value)
    (LOCAL / "presentation_settings.py").write_text(
        "from config.settings import *\n"
        "from pathlib import Path\nBASE_DIR = Path(__file__).parent\n",
        encoding="utf-8",
    )
    manage(value, "migrate", "--noinput")
    value["environment"]["DEMO_PASSWORD"] = value["password"]
    write(value)
    manage(value, "seed_demo")
    for i, role_name in enumerate(["administrator", "operator", "customer", "technician"]):
        value["roles"][role_name] = {"phone": f"+25078123456{i}"}
    write(value)
    populate()


def populate():
    value = read()
    if value.get("meters") or value.get("seed_complete"):
        raise RuntimeError("Existing demo records retained; refusing to duplicate setup data.")
    code = (
        "from apps.accounts.models import User; "
        "[(setattr(u,'display_name','SIMULATED '+u.role),u.save()) for u in User.objects.all()]"
    )
    manage(value, "shell", "-c", code)
    start()
    value = read()
    sessions = {r: login(value, r) for r in value["roles"]}
    for r, item in sessions.items():
        value["roles"][r]["id"] = item["user"]["id"]
    write(value)
    admin_token, customer = sessions["administrator"]["access"], sessions["customer"]["access"]
    for i in range(1, 6):
        meter = f"CW-800{i}"
        device = provision(value, admin_token, meter)
        if i != 4:
            item = claim(customer, meter, device["claim_code"], i)
            if i != 3:
                approve(admin_token, item)
        if i in [1, 2, 5]:
            command("sync", meter)
        if i in [1, 2]:
            payment = purchase(value, customer, meter, 1500 if i == 1 else 500)
            settle(value, payment)
            command("sync", meter)
            command("consume", meter, ml=3000)
        if i == 2:
            command("offline", meter)
            settle(value, purchase(value, customer, meter, 100))
        if i in [1, 5]:
            command("online", meter)
    settle(value, purchase(value, customer, "CW-8001", 200), "failed")
    purchase(value, customer, "CW-8001", 100)
    report = request(
        "incidents/reports/",
        {
            "meter_id": "CW-8001",
            "category": "meter",
            "description": "SIMULATED sensor inspection for presentation practice; no real fault.",
            "idempotency_key": str(uuid4()),
        },
        customer,
    )
    for change in [
        {"action": "triage", "priority": "high"},
        {"action": "assign", "technician_id": value["roles"]["technician"]["id"]},
    ]:
        request(
            "incidents/" + report["incident"] + "/actions/",
            {
                **change,
                "reason": "SIMULATED technician assignment for local review.",
                "idempotency_key": str(uuid4()),
            },
            admin_token,
        )
    value = read()
    value["seed_complete"] = True
    write(value)
    print("Seeded five software meters, real test payments, pending approval and assigned work.")


def prepare():
    value = read()
    seq = value.get("rehearsal_sequence", 0) + 1
    value["rehearsal_sequence"] = seq
    write(value)
    meter, phone = f"CW-{9100 + seq}", f"+25078972{1000 + seq:04d}"
    data = provision(value, login(value)["access"], meter)
    return {"meter_id": meter, "claim_code": data["claim_code"], "phone": phone}


def rehearsal():
    info = prepare()
    value = read()
    admin = login(value)["access"]
    challenge = request(
        "auth/register/",
        {
            "display_name": "SIMULATED rehearsal customer",
            "phone": info["phone"],
            "password": value["password"],
        },
    )
    otp = manage(value, "show_otp", challenge["challenge_id"])
    request("auth/otp/verify/", {"challenge_id": challenge["challenge_id"], "code": otp})
    customer = login(value, phone=info["phone"])["access"]
    meter = info["meter_id"]
    steps = []
    item = claim(customer, meter, info["claim_code"])
    steps.append("Register, verify and claim")
    approve(admin, item)
    points = request("portal/map/", token=admin)
    assert any(p["meter_id"] == meter for p in points["results"])
    command("sync", meter)
    assert request(f"meters/{meter}/summary/", token=customer)["reported_credit_ml"] == 0
    steps.append("Approve, map pin, verified zero-credit baseline")
    payment = purchase(value, customer, meter, 500)
    settle(value, payment)
    assert (
        request("payments/" + payment["id"] + "/", token=customer)["credit_status"]
        == "credit_pending"
    )
    assert command("sync", meter)["credit_ml"] == 5000
    steps.append("Test purchase, pending credit, grant delivery and ACK")
    assert command("consume", meter, ml=1000)["credit_ml"] == 4000
    request(
        "incidents/rules/",
        {
            "reason": "SIMULATED low threshold for rehearsal only.",
            "calibration_note": "Software anomaly only; no physical calibration implied.",
            "high_flow_lpm": "3.000",
            "high_flow_seconds": 1,
            "min_samples": 2,
        },
        admin,
    )
    command("leak", meter)
    incidents = request("incidents/?meter_id=" + meter, token=admin)["results"]
    incident = next(i for i in incidents if i["category"] == "abnormal_flow")
    steps.append("Measured consumption and backend-detected suspected anomaly")
    tech = login(value, "technician")["access"]
    for change, token in [
        ({"action": "triage", "priority": "high"}, admin),
        ({"action": "assign", "technician_id": value["roles"]["technician"]["id"]}, admin),
        ({"action": "accept"}, tech),
        ({"action": "start"}, tech),
    ]:
        request(
            "incidents/" + incident["id"] + "/actions/",
            {
                **change,
                "reason": "SIMULATED rehearsal workflow, no hardware action.",
                "idempotency_key": str(uuid4()),
            },
            token,
        )
    request(
        "incidents/" + incident["id"] + "/evidence/add/",
        {
            "notes": "SIMULATED software inspection evidence; no hardware touched.",
            "idempotency_key": str(uuid4()),
        },
        tech,
    )
    for action, token in [("complete", tech), ("verify", admin), ("resolve", admin)]:
        request(
            "incidents/" + incident["id"] + "/actions/",
            {
                "action": action,
                "reason": "SIMULATED inspection, verification and resolution.",
                **(
                    {"verification_notes": "Software condition cleared; hardware untested."}
                    if action == "verify"
                    else {}
                ),
                "idempotency_key": str(uuid4()),
            },
            token,
        )
    steps.append("Technician evidence, completion, utility verification and resolution")
    assert command("consume", meter, ml=99999)["credit_ml"] == 0
    settle(value, purchase(value, customer, meter, 500))
    assert command("sync", meter)["credit_ml"] == 5000
    steps.append("Credit cutoff and top-up")
    command("offline", meter, ml=500)
    time.sleep(22)
    assert request(f"meters/{meter}/summary/", token=customer)["meter"]["connectivity"] == "offline"
    assert command("reboot", meter)["credit_ml"] == 4500
    steps.append("Offline durable queue, reboot, recovery: 4.5 L")
    request(
        "incidents/rules/",
        {
            "reason": "Restore normal demo thresholds after rehearsal.",
            "calibration_note": "Uncalibrated software demonstration, not physical hardware.",
            "high_flow_lpm": "20.000",
            "high_flow_seconds": 60,
            "min_samples": 3,
        },
        admin,
    )
    result = {
        "database": DB,
        "meter_id": meter,
        "customer_phone": info["phone"],
        "steps": steps,
        "pass": len(steps),
        "physical_hardware_actions": 0,
    }
    (LOCAL / "last-rehearsal.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "setup",
            "start",
            "stop",
            "status",
            "credentials",
            "runner",
            "prepare",
            "rehearse",
            "sync",
            "consume",
            "offline",
            "online",
            "reboot",
            "flow",
            "settle",
            "otp",
        ],
    )
    parser.add_argument("--meter")
    parser.add_argument("--ml", type=int, default=0)
    parser.add_argument("--payment")
    parser.add_argument("--challenge")
    args = parser.parse_args()
    if args.action == "setup":
        setup()
    elif args.action == "start":
        start()
    elif args.action == "runner":
        runner()
    elif args.action == "credentials":
        value = read()
        print(
            json.dumps(
                {"url": WEB, "roles": value["roles"], "password": value["password"]}, indent=2
            )
        )
    elif args.action == "prepare":
        print(json.dumps(prepare(), indent=2))
    elif args.action == "rehearse":
        rehearsal()
    elif args.action == "otp":
        print(manage(read(), "show_otp", args.challenge))
    elif args.action == "settle":
        value = read()
        token = login(value)["access"]
        page = request("payments/", token=token)
        payment = None
        while True:
            payment = next(
                (p for p in page["results"] if args.payment in [p["id"], p["provider_ref"]]), None
            )
            if payment or not page.get("next"):
                break
            next_path = page["next"]
            if not next_path.startswith(API):
                raise RuntimeError("Unexpected pagination origin; no credentials forwarded.")
            page = request(next_path[len(API) :], token=token)
        if not payment:
            raise RuntimeError("Payment not found in this named demo database.")
        print(json.dumps(settle(value, payment)))
    elif args.action == "stop":
        for name, item in read().get("processes", {}).items():
            if item["created"] and identity(item["pid"]) == item["created"]:
                subprocess.run(["taskkill", "/PID", str(item["pid"]), "/F"], capture_output=True)
                print("Stopped demo-owned " + name)
    elif args.action == "status":
        value = read()
        print(
            json.dumps(
                {
                    "database": DB,
                    "web": WEB,
                    "api": API,
                    "health": request("health/"),
                    "seed_complete": value.get("seed_complete"),
                    "processes": {
                        k: identity(v["pid"]) == v["created"]
                        for k, v in value.get("processes", {}).items()
                    },
                },
                indent=2,
            )
        )
    else:
        if not args.meter or args.ml < 0:
            parser.error("Choose an explicit demo meter and a nonnegative --ml.")
        print(json.dumps(command(args.action, args.meter, ml=args.ml)))


if __name__ == "__main__":
    main()
