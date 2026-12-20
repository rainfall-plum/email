"""Real loopback TCP/TLS/AUTH only; a local capture peer never forwards mail."""

import base64
from contextlib import contextmanager
from datetime import timedelta
from email import policy
from email.parser import BytesParser
import logging
import shutil
import socket
import socketserver
import ssl
import subprocess
import threading
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config.settings import Settings
from app.models import Base, Mailbox, OutboundEmail
from app.schemas.outbound import OutboundCreate, OutboundDetail
from app.services import outbound_service as service


HOST = "127.0.0.1"
SMTP_USER = "fake-relay-user@example.org"
SMTP_SECRET = "loopback-auth-canary-password"
BODY = "回环测试 <b>纯文本</b>\n.第二行"


@pytest.fixture(scope="module")
def tls_files(tmp_path_factory):
    openssl = shutil.which("openssl")
    if not openssl:
        pytest.skip("OpenSSL CLI is required to issue the disposable loopback TLS certificate")
    directory = tmp_path_factory.mktemp("smtp-certs")

    def run(*args):
        subprocess.run([openssl, *args], cwd=directory, capture_output=True, check=True, timeout=20)

    run("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
        "-subj", "/CN=Local SMTP Test CA", "-addext", "basicConstraints=critical,CA:TRUE",
        "-keyout", "ca.key", "-out", "ca.crt")
    run("req", "-new", "-newkey", "rsa:2048", "-nodes",
        "-subj", f"/CN={HOST}", "-keyout", "smtp.key", "-out", "smtp.csr")
    (directory / "extensions.cnf").write_text(
        "basicConstraints=critical,CA:FALSE\nextendedKeyUsage=serverAuth\nsubjectAltName=IP:127.0.0.1\n",
        encoding="utf-8",
    )
    run("x509", "-req", "-in", "smtp.csr", "-CA", "ca.crt", "-CAkey", "ca.key",
        "-CAcreateserial", "-days", "2", "-extfile", "extensions.cnf", "-out", "smtp.crt")
    return directory


@contextmanager
def capture_relay(tls_files, tls_mode, *, advertise_starttls=True, auth_reply=235, data_replies=(250,)):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tls_files / "smtp.crt", tls_files / "smtp.key")
    commands, deliveries, unexpected_errors = [], [], []
    replies = iter(data_replies)

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            connection, reader = self.request, None
            connection.settimeout(5)
            encrypted = authenticated = False
            sender = recipient = None

            def write(line):
                connection.sendall(line + b"\r\n")

            def upgrade():
                nonlocal connection, reader, encrypted
                if reader is not None:
                    reader.close()
                connection = context.wrap_socket(connection, server_side=True)
                reader = connection.makefile("rb")
                encrypted = True

            try:
                if tls_mode == "implicit":
                    upgrade()
                else:
                    reader = connection.makefile("rb")
                write(b"220 loopback test relay")
                while line := reader.readline():
                    verb, _, arg = line.rstrip(b"\r\n").partition(b" ")
                    verb = verb.upper()
                    commands.append((verb, encrypted))
                    if verb in {b"EHLO", b"HELO"}:
                        write(b"250-loopback")
                        if not encrypted and advertise_starttls:
                            write(b"250-STARTTLS")
                        # Offering AUTH even in plain mode lets the test catch fallback.
                        write(b"250 AUTH PLAIN")
                    elif verb == b"STARTTLS" and not encrypted and advertise_starttls:
                        write(b"220 Ready to start TLS")
                        upgrade()
                    elif verb == b"AUTH":
                        token = b"PLAIN " + base64.b64encode(f"\0{SMTP_USER}\0{SMTP_SECRET}".encode())
                        authenticated = encrypted and arg == token and auth_reply == 235
                        if authenticated:
                            write(b"235 Authentication succeeded")
                        else:
                            # A relay response can contain arbitrary sensitive fields. The
                            # app should surface a safe classification, not its raw text.
                            code = auth_reply if auth_reply != 235 else 535
                            write(f"{code} {SMTP_USER} {SMTP_SECRET} relay-private-response".encode())
                    elif verb == b"MAIL" and authenticated:
                        sender = arg.split(b"<", 1)[1].split(b">", 1)[0].decode()
                        write(b"250 Sender accepted")
                    elif verb == b"RCPT" and authenticated:
                        recipient = arg.split(b"<", 1)[1].split(b">", 1)[0].decode()
                        write(b"250 Recipient accepted")
                    elif verb == b"DATA" and sender and recipient and authenticated:
                        write(b"354 End with dot")
                        data = []
                        while raw := reader.readline():
                            if raw == b".\r\n":
                                break
                            data.append(raw[1:] if raw.startswith(b"..") else raw)
                        else:
                            raise AssertionError("DATA ended without terminator")
                        deliveries.append((sender, recipient, b"".join(data)))
                        reply = next(replies)
                        if reply is not None:
                            write(f"{reply} Fixture DATA result".encode())
                        if reply in {250, None}:
                            # No QUIT response after acceptance. None simulates loss of
                            # connection after complete DATA, before the final reply.
                            return
                    else:
                        write(b"503 Unsupported sequence")
            except ssl.SSLError as exc:
                if encrypted or exc.reason not in {
                    "TLSV1_ALERT_UNKNOWN_CA", "SSLV3_ALERT_BAD_CERTIFICATE", "SSLV3_ALERT_CERTIFICATE_UNKNOWN"
                }:
                    unexpected_errors.append(type(exc).__name__ + ":" + str(exc.reason))
            except Exception as exc:
                unexpected_errors.append(type(exc).__name__)
            finally:
                if reader is not None:
                    reader.close()
                connection.close()

    with socketserver.TCPServer((HOST, 0), Handler) as peer:
        thread = threading.Thread(target=peer.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        try:
            yield peer.server_address[1], commands, deliveries
        finally:
            peer.shutdown()
            thread.join()
            assert not unexpected_errors, unexpected_errors


@pytest.fixture
def queue(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'relay.sqlite'}")
    try:
        Base.metadata.create_all(engine)
        factory = sessionmaker(engine, expire_on_commit=False)
        with factory() as db:
            sender = Mailbox(local_part="loopbackauthor", email_address="loopbackauthor@example.org")
            db.add(sender)
            db.commit()
        yield factory, sender
    finally:
        engine.dispose()


def configured_task(queue, tmp_path, monkeypatch, mode, host, port):
    factory, sender = queue
    for key, value in dict(MODE="relay", HOST=host, PORT=str(port), TLS=mode,
                           USERNAME=SMTP_USER, PASSWORD=SMTP_SECRET).items():
        monkeypatch.setenv(f"EMAIL_SMTP_{key}", value)
    settings = Settings(allowed_domain="example.org", data_dir=tmp_path, _env_file=None)
    payload = OutboundCreate(sender_mailbox_id=sender.id, recipient="loopbackreader@example.org",
                             subject="经中继发送", body_text=BODY, idempotency_key=uuid4())
    with factory() as db:
        task = service.create_outbound(db, settings, payload)
    return settings, task


def process_once(queue, settings, task, monkeypatch, host, port, now=None):
    # Bind actual kernel TCP to the fixture only. Catch and block unexpected fallbacks,
    # including default local Postfix on :25, without contacting any other endpoint.
    real_connect = socket.create_connection
    attempts = []

    def local_connect(address, *args, **kwargs):
        attempts.append(address)
        assert address == (host, port), "SMTP attempted to contact a non-fixture endpoint"
        return real_connect((HOST, port), *args, **kwargs)

    with monkeypatch.context() as scoped:
        scoped.setattr(socket, "create_connection", local_connect)
        assert service.process_one(queue[0], settings, now=now)
    assert attempts == [(host, port)]
    with queue[0]() as db:
        return OutboundDetail.model_validate(db.get(OutboundEmail, task.id))


def assert_idle(queue, settings, monkeypatch, now=None):
    attempts = []

    def refuse(address, *args, **kwargs):
        attempts.append(address)
        raise AssertionError("An idle queue must not contact any SMTP endpoint")

    with monkeypatch.context() as scoped:
        scoped.setattr(socket, "create_connection", refuse)
        assert not service.process_one(queue[0], settings, now=now)
    assert not attempts


@pytest.mark.parametrize("mode", ["starttls", "implicit"])
def test_authenticated_relay_over_verified_tls(queue, tmp_path, monkeypatch, tls_files, mode):
    monkeypatch.setenv("SSL_CERT_FILE", str(tls_files / "ca.crt"))
    with capture_relay(tls_files, mode) as (port, wire, mail):
        settings, task = configured_task(queue, tmp_path, monkeypatch, mode, HOST, port)
        saved = process_once(queue, settings, task, monkeypatch, HOST, port)
        assert saved.status == "sent" and saved.attempt_count == 1 and saved.sent_at
        assert_idle(queue, settings, monkeypatch)
    prefix = [(b"EHLO", False), (b"STARTTLS", False)] if mode == "starttls" else []
    assert wire == prefix + [(verb, True) for verb in (b"EHLO", b"AUTH", b"MAIL", b"RCPT", b"DATA")]
    [(sender, receiver, raw)] = mail
    assert (sender, receiver) == (task.sender, task.recipient)
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    assert (msg["From"], msg["To"], msg["Message-ID"]) == (sender, receiver, task.message_id)
    assert msg["Subject"] == task.subject and msg.get_content_charset() == "utf-8"
    assert msg.get_content_type() == "text/plain" and not msg.is_multipart()
    assert msg.get_content().splitlines() == BODY.splitlines()


@pytest.mark.parametrize("mode, failure", [
    ("starttls", "no-upgrade"), ("starttls", "untrusted"), ("implicit", "wrong-identity"),
    ("starttls", "bad-auth"), ("implicit", "bad-auth"), ("starttls", "temporary-auth"),
])
def test_relay_failures_do_not_send_or_leak(queue, tmp_path, monkeypatch, tls_files, caplog, mode, failure):
    security_log = logging.getLogger("email_platform")
    security_log.addHandler(caplog.handler)
    caplog.set_level(logging.INFO, logger="email_platform")
    monkeypatch.setenv("SSL_CERT_FILE", str(tls_files / "ca.crt"))
    if failure == "untrusted":
        monkeypatch.delenv("SSL_CERT_FILE")
    host = "localhost" if failure == "wrong-identity" else HOST
    auth_reply = {"bad-auth": 535, "temporary-auth": 454}.get(failure, 235)
    try:
        with capture_relay(tls_files, mode, advertise_starttls=failure != "no-upgrade",
                           auth_reply=auth_reply) as (port, wire, mail):
            settings, task = configured_task(queue, tmp_path, monkeypatch, mode, host, port)
            saved = process_once(queue, settings, task, monkeypatch, host, port)
        expected_status = "retrying" if failure == "temporary-auth" else "failed"
        assert saved.attempt_count == 1 and saved.status == expected_status
        assert (saved.next_attempt_at is not None) == (expected_status == "retrying")
        assert saved.sent_at is None and saved.last_error and not mail
        assert not any(verb in {b"MAIL", b"RCPT", b"DATA"} for verb, _ in wire)
        if auth_reply != 235:
            assert [(verb, secure) for verb, secure in wire if verb == b"AUTH"] == [(b"AUTH", True)]
        else:
            assert not any(verb == b"AUTH" for verb, _ in wire)
        token = base64.b64encode(f"\0{SMTP_USER}\0{SMTP_SECRET}".encode()).decode()
        for sensitive in (SMTP_USER, SMTP_SECRET, token, "relay-private-response", BODY):
            assert sensitive not in saved.last_error and sensitive not in caplog.text
        assert SMTP_SECRET not in repr(settings) and SMTP_USER not in repr(settings)
        assert "Outbound exception" in caplog.text
    finally:
        security_log.removeHandler(caplog.handler)


def test_relay_retries_only_explicit_temporary_data_failure(queue, tmp_path, monkeypatch, tls_files):
    monkeypatch.setenv("SSL_CERT_FILE", str(tls_files / "ca.crt"))
    with capture_relay(tls_files, "starttls", data_replies=(451, 250)) as (port, wire, mail):
        settings, task = configured_task(queue, tmp_path, monkeypatch, "starttls", HOST, port)
        first = process_once(queue, settings, task, monkeypatch, HOST, port)
        assert first.status == "retrying" and first.attempt_count == 1 and first.next_attempt_at
        due = first.next_attempt_at.replace(tzinfo=None)
        assert_idle(queue, settings, monkeypatch, now=due - timedelta(seconds=1))
        final = process_once(queue, settings, task, monkeypatch, HOST, port, now=due)
        assert final.status == "sent" and final.attempt_count == 2
        assert_idle(queue, settings, monkeypatch)
    assert wire.count((b"AUTH", True)) == wire.count((b"DATA", True)) == len(mail) == 2
    assert [BytesParser(policy=policy.default).parsebytes(item[2])["Message-ID"] for item in mail] == [
        task.message_id, task.message_id,
    ]


def test_relay_does_not_replay_after_ambiguous_data_disconnect(queue, tmp_path, monkeypatch, tls_files):
    monkeypatch.setenv("SSL_CERT_FILE", str(tls_files / "ca.crt"))
    with capture_relay(tls_files, "implicit", data_replies=(None,)) as (port, wire, mail):
        settings, task = configured_task(queue, tmp_path, monkeypatch, "implicit", HOST, port)
        saved = process_once(queue, settings, task, monkeypatch, HOST, port)
        assert saved.status == "failed" and saved.attempt_count == 1
        assert saved.sent_at is None and saved.next_attempt_at is None and saved.last_error
        assert_idle(queue, settings, monkeypatch, now=service.utcnow() + timedelta(hours=1))
    assert len(mail) == wire.count((b"DATA", True)) == 1
