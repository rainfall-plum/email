#!/usr/bin/env python3
"""Compare inbox API payload and latency on a disposable Linux instance.

Run from any directory with the project's backend virtualenv:
    .venv/bin/python tools/measure_inbox.py

Starts only on a random loopback port. Never reads a real database, includes
no real credentials, and never starts the outbound worker.
"""

import argparse
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time

import httpx


def measure(client, path, requests):
    elapsed = []
    sizes = []
    for _ in range(requests):
        start = time.perf_counter()
        response = client.get(path)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        elapsed.append((time.perf_counter() - start) * 1000)
        sizes.append(len(response.content))
        rows = response.json()
        assert len(rows) == 10, f"expected 10 emails, got {len(rows)}"
        assert rows[0]["subject"] == "Synthetic 9", "wrong sort order"
        assert rows[-1]["subject"] == "Synthetic 0", "wrong sort order"
    return {"response_bytes": sizes[-1], "median_ms": round(statistics.median(elapsed), 2)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=20)
    args = parser.parse_args()
    if args.requests < 1:
        parser.error("--requests must be positive")
    backend = Path(__file__).resolve().parents[1] / "backend"
    with tempfile.TemporaryDirectory(prefix="email-inbox-measure-") as directory, socket.socket() as listener:
        root = Path(directory)
        database = root / "disposable.sqlite"
        password = secrets.token_urlsafe(24)
        env = {
            key: value for key, value in os.environ.items()
            if not key.startswith("EMAIL_")
        }
        env.update(
            EMAIL_ENVIRONMENT="development",
            EMAIL_DATABASE_URL=f"sqlite:///{database}",
            EMAIL_DATA_DIR=str(root),
            EMAIL_NAMES_DIR=str(root / "names"),
            EMAIL_LOG_DIR=str(root / "logs"),
            EMAIL_ALLOWED_DOMAIN="example.test",
            EMAIL_BOOTSTRAP_ADMIN_USERNAME="fixture_admin",
            EMAIL_BOOTSTRAP_ADMIN_PASSWORD=password,
            EMAIL_JWT_SECRET_KEY=secrets.token_urlsafe(36),
            EMAIL_OUTBOUND_WORKER_ENABLED="false",
            EMAIL_MAX_EMAILS_PER_MAILBOX="10",
            PYTHONPATH=str(backend),
        )
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        with (root / "uvicorn.log").open("w+") as log:
            service = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--fd", str(listener.fileno()), "--no-access-log"],
                cwd=root, env=env, pass_fds=(listener.fileno(),), stdout=log, stderr=log,
            )
            try:
                # Fresh connections avoid inherited-socket delayed ACK variance between
                # tiny and full-body responses. This is not a throughput test.
                with httpx.Client(
                    base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=5,
                    limits=httpx.Limits(max_keepalive_connections=0),
                ) as client:
                    for _ in range(100):
                        if service.poll() is not None:
                            break
                        try:
                            if client.get("/api/health", timeout=.25).status_code == 200:
                                break
                        except httpx.TransportError:
                            pass
                        time.sleep(.05)
                    else:
                        raise RuntimeError("isolated API never became ready")
                    if service.poll() is not None:
                        log.seek(0)
                        raise RuntimeError(f"isolated API exited early:\n{log.read()}")
                    login = client.post("/api/login", json={"username": "fixture_admin", "password": password})
                    login.raise_for_status()
                    client.headers["Authorization"] = f"Bearer {login.json()['access_token']}"
                    mailbox = client.post("/api/mailboxes", json={"local_part": "fixture"})
                    mailbox.raise_for_status()
                    mailbox_id = mailbox.json()["id"]
                    body = "0123456789abcdef" * 8192
                    with sqlite3.connect(database) as db:
                        db.executemany(
                            "INSERT INTO emails (mailbox_id, sender, receiver, subject, body_text, body_html,"
                            " is_read, received_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            [(mailbox_id, "sender@example.test", "fixture@example.test", f"Synthetic {i}",
                              body, f"<p>{body}</p>", False, f"2026-01-01 00:00:0{i}") for i in range(10)],
                        )
                    prefix = f"/api/mailboxes/{mailbox_id}"
                    paths = {"full_list": f"{prefix}/emails", "summary_list": f"{prefix}/email-summaries"}
                    for path in paths.values():
                        client.get(path)
                    result = {name: measure(client, path, args.requests) for name, path in paths.items()}
                    print(json.dumps({"requests_per_endpoint": args.requests, "messages": 10,
                                      "body_bytes_per_field": len(body), **result}))
            finally:
                service.terminate()
                try:
                    service.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    service.kill()
                    service.wait()


if __name__ == "__main__":
    main()
