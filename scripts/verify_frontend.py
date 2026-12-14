"""Run the browser frontend against an isolated temporary Django/PostgreSQL API."""

import json
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import environ
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

root = Path(__file__).resolve().parents[1]
os.chdir(root)
python = sys.executable
env = environ.Env()
environ.Env.read_env(root / ".env", overwrite=False)
original = urlsplit(env("DATABASE_URL"))
info = conninfo_to_dict(env("DATABASE_URL"))
info["dbname"] = "postgres"
name = "cashwater_frontend_" + uuid4().hex[:12]
password = secrets.token_urlsafe(28)
with socket.socket() as probe:
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
api = frontend = None
created = False
subprocess.run([python, "scripts/local_database.py", "start"], check=True)
try:
    frontend = subprocess.Popen(
        ["node", "frontend/server.mjs"],
        env=dict(os.environ, PORT="0"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    frontend_url = frontend.stdout.readline().strip().split(" ")[-1]
    assert frontend_url.startswith("http://127.0.0.1:")
    child = dict(
        os.environ,
        DATABASE_URL=urlunsplit(original._replace(path="/" + name)),
        DJANGO_DEBUG="True",
        LAN_HTTPS_MODE="False",
        SIMULATED_OTP_ENABLED="True",
        MOCK_PAYMENTS_ENABLED="True",
        CLIENT_ORIGINS=frontend_url,
        DJANGO_ALLOWED_HOSTS="localhost,127.0.0.1",
    )
    with psycopg.connect(**info, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        created = True
    subprocess.run(
        [python, "backend/manage.py", "migrate", "--noinput"],
        env=child,
        stdout=subprocess.PIPE,
        check=True,
    )
    seed = (
        'from apps.accounts.models import User; import json,sys; p=json.load(sys.stdin); '
        '[User.objects.create_user(phone="+25078123456"+str(i),password=p,role=r,'
        'is_phone_verified=True) for i,r in '
        '[(0,"administrator"),(1,"operator"),(2,"customer")]]'
    )
    subprocess.run(
        [python, "backend/manage.py", "shell", "-c", seed],
        input=json.dumps(password),
        text=True,
        env=child,
        capture_output=True,
        check=True,
    )
    api_url = f"http://127.0.0.1:{port}/api/v1/"
    log = (root / ".local/frontend-live-api.log").open("w")
    api = subprocess.Popen(
        [python, "-m", "waitress", f"--listen=127.0.0.1:{port}", "config.wsgi:application"],
        env=child,
        cwd=root / "backend",
        stdout=log,
        stderr=log,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )

    def request(path, data=None, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(
            api_url + path,
            headers=headers,
            data=json.dumps(data).encode() if data is not None else None,
        )
        with urllib.request.urlopen(req, timeout=15) as response:
            return json.load(response)

    for _ in range(40):
        if api.poll() is not None:
            raise RuntimeError("API exited before startup.")
        try:
            request("health/")
            break
        except OSError:
            time.sleep(0.3)
    else:
        raise RuntimeError("API startup timed out.")
    admin = request("auth/login/", {"phone": "+250781234560", "password": password})["access"]
    customer = request("auth/login/", {"phone": "+250781234562", "password": password})["access"]
    request(
        "tariffs/",
        {"price_rwf_per_liter": 100, "reason": "Isolated frontend integration tariff."},
        admin,
    )
    device = request(
        "devices/provision/",
        {
            "meter_id": "CW-0001",
            "serial_number": "FRONTEND-LIVE",
            "hardware_model": "ESP simulated",
            "reason": "Isolated browser integration device.",
        },
        admin,
    )
    claim = request(
        "devices/claim/",
        {
            "meter_id": "CW-0001",
            "claim_code": device["claim_code"],
            "address": "Isolated browser test",
            "district": "Gasabo",
            "sector": "Remera",
            "cell": "Rukiri",
            "village": "Test village",
            "latitude": "-1.951000",
            "longitude": "30.112000",
            "accuracy_m": None,
            "location_source": "manual",
            "location_consent": True,
            "pin_confirmed": True,
        },
        customer,
    )
    request(
        "claims/" + claim["id"] + "/decision/",
        {"decision": "approve", "reason": "Verified isolated browser test installation."},
        admin,
    )
    sys.path.insert(0, str(root / "backend"))
    from simulators.device import HTTPTransport, Simulator

    state_file = root / ".local" / ("frontend-meter-" + name + ".json")
    sim = Simulator(state_file, "CW-0001")
    sim.record(0)
    sim.sync(HTTPTransport(api_url, device["device_credential"], True))
    run_env = dict(
        child, CW_TEST_FRONTEND=frontend_url, CW_TEST_API=api_url, CW_TEST_PASSWORD=password
    )
    subprocess.run(["node", "frontend/tests/live.cjs"], env=run_env, check=True)
    state_file.unlink(missing_ok=True)
finally:
    if api:
        api.terminate()
        api.wait(timeout=15)
    if frontend:
        frontend.terminate()
        frontend.wait(timeout=15)
    if created:
        assert name.startswith("cashwater_frontend_") and len(name) == 31
        with psycopg.connect(**info, autocommit=True) as connection:
            connection.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
    for state_file in (root / ".local").glob("frontend-meter-" + name + ".json*"):
        assert state_file.resolve().is_relative_to((root / ".local").resolve())
        state_file.unlink()
    subprocess.run([python, "scripts/local_database.py", "stop"], check=True)
