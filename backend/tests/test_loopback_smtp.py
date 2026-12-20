"""Offline mail round trips. The loopback peer captures DATA; it never forwards mail.

A fake MTA is deliberate: the real application submits via smtplib, while the
Postfix delivery step is simulated by piping the accepted bytes to its real CLI.
No privileged port, external recipient, DNS lookup for an MX, or MTA is needed.
"""
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
import os
from pathlib import Path
import smtplib
import socketserver
import subprocess
import sys
import threading
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config.settings import Settings
from app.database.session import get_db
from app.models import Base
from app.services.admin_service import ensure_bootstrap_admin
from app.services import outbound_service


BACKEND = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"


@dataclass
class Delivery:
    sender: str
    recipient: str
    data: bytes
    status: int


@contextmanager
def capture_smtp(*statuses):
    """Single-recipient test peer; replies to DATA with the scripted outcomes."""
    outcomes, deliveries = deque(statuses), []

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.connection.settimeout(5)
            sender = recipient = None
            self.wfile.write(b"220 localhost fixture\r\n")
            while line := self.rfile.readline():
                command, _, args = line.rstrip(b"\r\n").partition(b" ")
                if command.upper() in {b"EHLO", b"HELO"}:
                    reply = b"250 localhost"
                elif command.upper() == b"MAIL":
                    sender = args.decode("ascii").split("<", 1)[1].split(">", 1)[0]
                    reply = b"250 OK"
                elif command.upper() == b"RCPT":
                    recipient = args.decode("ascii").split("<", 1)[1].split(">", 1)[0]
                    reply = b"250 OK"
                elif command.upper() == b"DATA" and sender and recipient:
                    self.wfile.write(b"354 End with dot\r\n")
                    lines = []
                    while raw := self.rfile.readline():
                        if raw == b".\r\n":
                            break
                        lines.append(raw[1:] if raw.startswith(b"..") else raw)
                    else:
                        return
                    result = outcomes.popleft() if outcomes else 554
                    deliveries.append(Delivery(sender, recipient, b"".join(lines), result))
                    reply = f"{result} fixture".encode("ascii")
                elif command.upper() == b"RSET":
                    sender = recipient = None
                    reply = b"250 Reset"
                elif command.upper() == b"QUIT":
                    self.wfile.write(b"221 Bye\r\n")
                    return
                else:
                    reply = b"502 Unsupported"
                self.wfile.write(reply + b"\r\n")

    with socketserver.TCPServer((HOST, 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02})
        thread.start()
        try:
            yield server.server_address[1], deliveries
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def platform(tmp_path, monkeypatch):
    from app.main import app
    from app.routers import mailboxes, outbound

    settings = Settings(
        allowed_domain="example.org", database_url=f"sqlite:///{(tmp_path / 'mail.sqlite').as_posix()}",
        data_dir=tmp_path, log_dir=tmp_path / "logs", names_dir=tmp_path / "names",
        bootstrap_admin_username="loopback", bootstrap_admin_password=uuid4().hex,
        outbound_worker_enabled=False,
    )
    engine = create_engine(settings.database_url, connect_args={"check_same_thread": False})
    factory = sessionmaker(engine)
    try:
        Base.metadata.create_all(engine)
        with factory() as db:
            ensure_bootstrap_admin(db, settings)

        def database():
            with factory() as db:
                yield db

        monkeypatch.setitem(app.dependency_overrides, get_db, database)
        monkeypatch.setattr(mailboxes, "get_settings", lambda: settings)
        monkeypatch.setattr(outbound, "get_settings", lambda: settings)
        with TestClient(app) as client:
            login = client.post("/api/login", json={"username": settings.bootstrap_admin_username,
                                                    "password": settings.bootstrap_admin_password})
            assert login.status_code == 200
            client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
            yield client, factory, settings
    finally:
        engine.dispose()


def mailbox(client, local_part):
    response = client.post("/api/mailboxes", json={"local_part": local_part})
    assert response.status_code == 201, response.text
    return response.json()


def pipe(settings, delivery, expected=0):
    assert delivery.status == 250
    environment = {**os.environ, "EMAIL_DATABASE_URL": settings.database_url,
                   "EMAIL_DATA_DIR": str(settings.data_dir), "EMAIL_LOG_DIR": str(settings.log_dir),
                   "EMAIL_ALLOWED_DOMAIN": settings.allowed_domain}
    result = subprocess.run(
        [sys.executable, "-m", "app.workers.mail_worker", "--recipient", delivery.recipient],
        input=delivery.data, env=environment, cwd=BACKEND, capture_output=True, timeout=30,
    )
    assert result.returncode == expected, result.stderr.decode(errors="replace")


@pytest.mark.parametrize("first", [451, 550], ids=["auto-retry-after-451", "manual-retry-after-550"])
def test_submission_and_inbox_over_loopback(platform, monkeypatch, first):
    client, factory, settings = platform
    sender, receiver = mailbox(client, "author"), mailbox(client, "reader")
    request = dict(sender_mailbox_id=sender["id"], recipient=receiver["email_address"],
                   subject="本机回环", body_text="中文验证码：829301\n.下一行",
                   idempotency_key=str(uuid4()))
    url = "/api/outbound-emails"
    created = client.post(url, json=request)
    assert created.status_code == 201
    task = created.json()
    assert task["status"] == "queued"
    assert client.post(url, json=request).json()["id"] == task["id"]
    detail = f"{url}/{task['id']}"
    inbox = f"/api/mailboxes/{receiver['id']}/emails"

    with capture_smtp(first, 250) as (port, wire):
        real_smtp = smtplib.SMTP

        def local_smtp(host, destination_port, timeout):
            # Never connect to port 25; only redirect the expected local host/port.
            assert (host, destination_port) == (HOST, 25)
            return real_smtp(HOST, port, local_hostname="localhost", timeout=timeout)

        monkeypatch.setattr(smtplib, "SMTP", local_smtp)
        assert outbound_service.process_one(factory, settings)
        status = client.get(detail).json()
        assert status["attempt_count"] == 1 and status["last_error"]
        assert len(wire) == 1 and wire[0].status == first
        assert client.get(inbox).json() == []

        if first == 451:
            assert status["status"] == "retrying"
            due = datetime.fromisoformat(status["next_attempt_at"]).replace(tzinfo=None)
            assert not outbound_service.process_one(factory, settings, now=due - timedelta(seconds=1))
        else:
            assert status["status"] == "failed" and status["next_attempt_at"] is None
            assert not outbound_service.process_one(factory, settings)
            manual = client.post(detail + "/retry")
            assert manual.status_code == 200 and manual.json()["status"] == "queued"
            due = None
        assert outbound_service.process_one(factory, settings, now=due)
        assert not outbound_service.process_one(factory, settings)
        assert [item.status for item in wire] == [first, 250]
        for item in wire:
            assert (item.sender, item.recipient) == (sender["email_address"], receiver["email_address"])
            message = BytesParser(policy=policy.default).parsebytes(item.data)
            assert message["Message-ID"] == task["message_id"] and message["Subject"] == request["subject"]
            assert message.get_content_type() == "text/plain" and not message.is_multipart()
            assert message.get_content().splitlines() == request["body_text"].splitlines()
    status = client.get(detail).json()
    assert status["status"] == "sent" and status["attempt_count"] == 2 and status["last_error"] is None
    # Local 250 means MTA acceptance, not destination inbox delivery.
    assert client.get(inbox).json() == []
    pipe(settings, wire[-1])
    [record] = client.get(inbox).json()
    assert (record["receiver"], record["sender"], record["subject"]) == (
        receiver["email_address"], sender["email_address"], request["subject"])
    assert record["verification_code"] == "829301" and not record["is_read"]
    assert record["body_text"].splitlines() == request["body_text"].splitlines()
    assert client.get(f"/api/emails/{record['id']}").json()["is_read"]
    assert len(list((settings.data_dir / "eml").glob("*.eml"))) == 1


def test_envelope_recipient_and_attachment_download(platform):
    client, _, settings = platform
    receiver = mailbox(client, "recipient")
    msg = EmailMessage(policy=policy.SMTP)
    msg["From"], msg["To"], msg["Subject"] = "sender@example.org", "list@example.org", "文件"
    msg.set_content("附件见下")
    kept = bytes(range(256))
    msg.add_attachment(kept, maintype="application", subtype="octet-stream", filename="verification.bin")
    msg.add_attachment(b"ordinary", maintype="text", subtype="plain", filename="ordinary.txt")
    with capture_smtp(250, 250) as (port, wire):
        with smtplib.SMTP(HOST, port, local_hostname="localhost", timeout=5) as smtp:
            for address in (receiver["email_address"], "unknown@example.org"):
                assert smtp.send_message(msg, to_addrs=[address]) == {}
        assert len(wire) == 2
        pipe(settings, wire[0])
        pipe(settings, wire[1], expected=67)
    [item] = client.get(f"/api/mailboxes/{receiver['id']}/emails").json()
    assert item["receiver"] == receiver["email_address"] != msg["To"]
    [attachment] = item["attachments"]
    assert (attachment["original_name"], attachment["file_size"]) == ("verification.bin", len(kept))
    download = client.get(f"/api/attachments/{attachment['id']}/download")
    assert download.status_code == 200 and download.content == kept
    assert len(list((settings.data_dir / "attachments").glob("*/*"))) == 1
    assert len(list((settings.data_dir / "eml").glob("*.eml"))) == 1
