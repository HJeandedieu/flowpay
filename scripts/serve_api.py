"""Run the PC API on loopback behind a trusted HTTPS reverse proxy."""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535.")
    from django.conf import settings
    from django.core.management import call_command
    from django.core.wsgi import get_wsgi_application
    from waitress import serve

    application = get_wsgi_application()
    if not settings.LAN_HTTPS_MODE:
        raise SystemExit("Set LAN_HTTPS_MODE=True and configure the trusted HTTPS proxy first.")
    call_command("check", fail_level="WARNING")
    call_command("migrate", check_unapplied=True, interactive=False)
    # Only the local proxy may reach this listener. It overwrites X-Forwarded-Proto.
    serve(
        application,
        host="127.0.0.1",
        port=args.port,
        threads=8,
        trusted_proxy="127.0.0.1",
        trusted_proxy_headers={"x-forwarded-proto"},
        clear_untrusted_proxy_headers=True,
        max_request_body_size=3 * 1024 * 1024,
    )


if __name__ == "__main__":
    main()
