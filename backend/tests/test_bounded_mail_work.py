"""Isolated API/worker regressions for read amplification. No SMTP/network."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from threading import Event
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.config.settings import Settings
from app.database.session import get_db
from app.main import app
from app.models import AdminUser, Attachment, Base, Email, Mailbox, OutboundEmail, Tag
from app.utils.security import hash_password


@pytest.fixture
def isolated(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'mail.sqlite'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False, autoflush=False)
    with factory() as db:
        db.add_all([AdminUser(username="tester", password_hash=hash_password("fixture")),
                    Mailbox(local_part="inbox", email_address="inbox@example.test"),
                    Mailbox(local_part="empty", email_address="empty@example.test")])
        db.commit()
    statements = []
    @event.listens_for(engine, "before_cursor_execute")
    def record(_connection, _cursor, statement, *_):
        statements.append(" ".join(statement.lower().split()))
    try:
        yield factory, statements
    finally:
        engine.dispose()


@pytest.fixture
def api(isolated):
    factory, _sql = isolated
    def test_db():
        with factory() as db:
            yield db
    app.dependency_overrides[get_db] = test_db
    try:
        with TestClient(app) as client:
            login = client.post("/api/login", json={"username": "tester", "password": "fixture"})
            login.raise_for_status()
            yield client, {"Authorization": f"Bearer {login.json()['access_token']}"}
    finally:
        del app.dependency_overrides[get_db]


def test_summary_poll_skips_bodies_attachments_and_writes(api, isolated):
    factory, sql = isolated
    client, headers = api
    fields = {"id", "mailbox_id", "sender", "subject", "verification_code", "is_read", "received_at"}
    url = "/api/mailboxes/1/email-summaries"
    assert client.get(url).status_code == 401
    assert client.get(url.replace("/1/", "/999/"), headers=headers).status_code == 404
    assert client.get(url, headers=headers).json() == []
    with factory() as db:
        for i in range(10):
            db.add(Email(mailbox_id=1, sender="sender@example.test", receiver="inbox@example.test",
                         subject=f"Fixture {i}", body_text="X" * 65536, body_html="Y" * 65536,
                         verification_code="123456", received_at=datetime(2026, 1, 1),
                         attachments=[Attachment(original_name="code.txt", stored_name="unique.txt",
                                                 file_path="unused", mime_type="text/plain", file_size=4)]))
        db.commit()
    legacy = client.get("/api/mailboxes/1/emails", headers=headers)
    legacy.raise_for_status()
    sql.clear()
    summary = client.get(url, headers=headers)
    summary.raise_for_status()
    assert [row["id"] for row in summary.json()] == list(range(10, 0, -1))
    assert summary.json() == [{k: r[k] for k in fields} for r in legacy.json()]
    assert len(summary.content) * 100 < len(legacy.content)
    assert sum("admin_users" in s for s in sql) == 1  # session revocation still checked
    assert len(sql) == 2 and all(s.startswith("select ") for s in sql)
    assert not any(x in s for x in ("body_text", "body_html", "attachments", "eml_path") for s in sql)
    detail = client.get("/api/emails/10", headers=headers).json()
    assert detail["is_read"] and detail["body_text"] == "X" * 65536 and detail["attachments"]
    assert client.get(url, headers=headers).json()[0]["is_read"]
    print(f"10 fixture emails, uncompressed bytes: legacy={len(legacy.content)} summaries={len(summary.content)}")


def test_tag_count_is_one_aggregation_including_empty_tags(api, isolated):
    factory, sql = isolated
    client, headers = api
    labels = [f"tag-{i:02}" for i in range(12)]
    with factory() as db:
        tags = [Tag(name=label) for label in labels]
        db.add_all(tags)
        db.get(Mailbox, 1).tags = tags[:10]
        db.get(Mailbox, 2).tags = tags[:1]
        db.commit()
    sql.clear()
    response = client.get("/api/tags", headers=headers)
    response.raise_for_status()
    assert [(row["name"], row["mailbox_count"]) for row in response.json()] == list(zip(labels, [2]+[1]*9+[0,0]))
    assert len(sql) == 2  # admin validation + one aggregate, independent of number of tags
    assert not any("mailboxes.email_address" in statement for statement in sql)


def test_outbound_list_projects_summary_not_body(api, isolated):
    factory, sql = isolated
    client, headers = api
    with factory() as db:
        db.add(OutboundEmail(sender_mailbox_id=1, sender="inbox@example.test", recipient="remote@example.test",
                             subject="queue fixture", body_text="X" * 100000, idempotency_key=str(uuid4()),
                             message_id="<fixture@example.test>"))
        db.commit()
    sql.clear()
    result = client.get("/api/outbound-emails?page_size=1&status=queued", headers=headers).json()
    assert result["total"] == 1 and "body_text" not in result["items"][0]
    assert len(sql) == 3  # session, filtered count, bounded page
    assert not any("body_text" in s or "idempotency_key" in s for s in sql)
    assert client.get("/api/outbound-emails/1", headers=headers).json()["body_text"] == "X" * 100000


def test_blocked_import_does_not_block_health_on_same_app(api, monkeypatch):
    from app.routers import mailboxes
    client, headers = api
    entered, release = Event(), Event()
    actual_import = mailboxes.import_usernames
    def slow_import(*args):
        entered.set()
        if not release.wait(8):
            raise RuntimeError("test import was not released")
        return actual_import(*args)
    monkeypatch.setattr(mailboxes, "import_usernames", slow_import)
    with ThreadPoolExecutor(max_workers=2) as pool:
        importing = pool.submit(client.post, "/api/mailboxes/import-usernames", headers=headers,
                                files={"file": ("names.json", b'{"usernames":["fixture"]}')})
        try:
            assert entered.wait(4)
            health = pool.submit(client.get, "/api/health").result(timeout=3)
            assert health.status_code == 200 and health.json()["status"] == "ok"
            assert not importing.done()
        finally:
            release.set()
        result = importing.result(timeout=4)
        assert result.status_code == 200 and result.json()["success_count"] == 1


def test_retention_only_reads_overflow_paths_and_unlinks_after_commit(isolated, tmp_path):
    from app.services.mail_receive_service import MailReceiveError, store_received_mail
    from app.services.parser_service import parse_email
    from tests.test_mail_receive import build_attachment_message

    factory, sql = isolated
    settings = Settings(data_dir=tmp_path, max_emails_per_mailbox=1)
    raw = build_attachment_message("inbox@example.test")
    with factory() as db:
        first = store_received_mail(db, settings, parse_email(raw), raw)
        first_id, first_path = first.id, Path(first.eml_path)
        old_attachment = Path(db.scalar(select(Attachment.file_path).where(Attachment.email_id == first_id)))
    with factory() as db:
        @event.listens_for(db, "before_commit", once=True)
        def fail(_):
            raise RuntimeError("simulated storage error")
        with pytest.raises(MailReceiveError):
            store_received_mail(db, settings, parse_email(raw), raw)
    with factory() as db:
        assert db.get(Email, first_id) is not None
        assert first_path.is_file() and old_attachment.is_file()
        assert list((tmp_path / "eml").glob("*.eml")) == [first_path]
        assert list((tmp_path / "attachments").glob("*/*")) == [old_attachment]
        sql.clear()
        newest = store_received_mail(db, settings, parse_email(raw), raw)
        reads = [s for s in sql if s.startswith("select ")]
        assert len(reads) == 5  # Includes mailbox ownership recheck under the write lock.
        assert not any("body_text" in s or "body_html" in s for s in reads)
        assert any("from emails" in s and "offset" in s for s in reads)
        assert db.get(Email, first_id) is None
        assert Path(newest.eml_path).is_file()
        assert not first_path.exists() and not old_attachment.exists()
        assert db.scalars(select(Attachment.email_id)).all() == [newest.id]


def _mail_fixture(factory, data_dir, mailbox="inbox"):
    from app.services.mail_receive_service import store_received_mail
    from app.services.parser_service import parse_email
    from tests.test_mail_receive import build_attachment_message

    raw = build_attachment_message(f"{mailbox}@example.test")
    with factory() as db:
        email = store_received_mail(db, Settings(data_dir=data_dir), parse_email(raw), raw)
        attachment = db.scalar(select(Attachment).where(Attachment.email_id == email.id))
        return email.id, attachment.id, Path(email.eml_path), Path(attachment.file_path)


def _use_delete_storage(monkeypatch, data_dir):
    from app.routers import mailboxes

    monkeypatch.setattr(mailboxes, "get_settings", lambda: Settings(data_dir=data_dir))


def test_delete_mailbox_removes_only_its_records_and_files(api, isolated, tmp_path, monkeypatch):
    from app.models.mailbox import mailbox_tags

    client, headers = api
    factory, _sql = isolated
    data_dir = tmp_path / "data"
    _use_delete_storage(monkeypatch, data_dir)
    email_id, attachment_id, eml, attachment = _mail_fixture(factory, data_dir)
    unrelated = _mail_fixture(factory, data_dir, "empty")
    with factory() as db:
        # Validate this behavior without relying on SQLite FK cascades.
        assert db.connection().exec_driver_sql("PRAGMA foreign_keys").scalar() == 0
        tag = Tag(name="both")
        db.get(Mailbox, 1).tags = [tag]
        db.get(Mailbox, 2).tags = [tag]
        db.add(OutboundEmail(sender_mailbox_id=1, sender="inbox@example.test", recipient="other@example.test",
                             subject="fixture", body_text="send history", status="sent",
                             idempotency_key=str(uuid4()), message_id="<fixture@example.test>"))
        # An unrelated legacy orphan is not automatically swept.
        db.add(Email(id=999, mailbox_id=999, sender="elsewhere@example.test", receiver="old@example.test",
                     subject="legacy orphan", received_at=datetime(2026, 1, 1)))
        db.commit()
    assert client.delete("/api/mailboxes/1").status_code == 401
    result = client.delete("/api/mailboxes/1", headers=headers)
    assert result.status_code == 204 and "X-Mailbox-Cleanup-Warning" not in result.headers
    assert not eml.exists() and not attachment.exists()
    assert unrelated[2].is_file() and unrelated[3].is_file()
    assert client.get(f"/api/emails/{email_id}", headers=headers).status_code == 404
    assert client.get(f"/api/attachments/{attachment_id}/download", headers=headers).status_code == 404
    assert client.delete("/api/mailboxes/1", headers=headers).status_code == 404
    with factory() as db:
        assert db.get(Mailbox, 1) is None and db.get(Mailbox, 2) is not None
        assert db.get(Email, email_id) is None and db.get(Email, 999) is not None
        assert db.scalars(select(mailbox_tags.c.mailbox_id)).all() == [2]
        assert db.get(OutboundEmail, 1).status == "sent"


def test_delete_rolls_back_all_records_and_leaves_files_on_commit_failure(api, isolated, tmp_path, monkeypatch):
    client, headers = api
    factory, _sql = isolated
    data_dir = tmp_path / "data"
    _use_delete_storage(monkeypatch, data_dir)
    email_id, attachment_id, eml, attachment = _mail_fixture(factory, data_dir)

    @event.listens_for(factory.class_, "before_commit", once=True)
    def fail(_session):
        raise RuntimeError("simulated storage error")

    result = client.delete("/api/mailboxes/1", headers=headers)
    assert result.status_code == 400
    assert "simulated" not in result.text
    assert eml.is_file() and attachment.is_file()
    with factory() as db:
        assert db.get(Mailbox, 1) is not None
        assert db.get(Email, email_id) is not None
        assert db.get(Attachment, attachment_id) is not None


@pytest.mark.parametrize("storage_state", ["missing", "unwritable", "outside-data-dir", "linked-dir"])
def test_delete_reports_partial_file_cleanup_without_unlinking_unowned_files(
    api, isolated, tmp_path, monkeypatch, storage_state,
):
    client, headers = api
    factory, _sql = isolated
    data_dir = tmp_path / "data"
    _use_delete_storage(monkeypatch, data_dir)
    email_id, attachment_id, eml, attachment = _mail_fixture(factory, data_dir)
    if storage_state == "missing":
        eml.unlink()
    elif storage_state == "unwritable":
        original = Path.unlink

        def denied(path, *args, **kwargs):
            if path == eml:
                raise PermissionError("simulated read-only directory")
            return original(path, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", denied)
    elif storage_state == "outside-data-dir":
        outside = tmp_path / "backups" / eml.name
        outside.parent.mkdir()
        eml.replace(outside)
        with factory() as db:
            db.get(Email, email_id).eml_path = str(outside)
            db.commit()
        eml = outside
    else:
        outside_dir = tmp_path / "external-storage"
        eml.parent.rename(outside_dir)
        try:
            eml.parent.symlink_to(outside_dir, target_is_directory=True)
        except (NotImplementedError, OSError):
            pytest.skip("Directory symlinks are unavailable on this runner")

    result = client.delete("/api/mailboxes/1", headers=headers)
    assert result.status_code == 204
    if storage_state == "missing":
        assert "X-Mailbox-Cleanup-Warning" not in result.headers
    else:
        assert result.headers["X-Mailbox-Cleanup-Warning"] == "incomplete"
        assert eml.is_file()  # Never unlink through an unsafe path or disguise an error as success.
    assert not attachment.exists()
    with factory() as db:
        assert db.get(Mailbox, 1) is None
        assert db.get(Email, email_id) is None
        assert db.get(Attachment, attachment_id) is None


@pytest.mark.parametrize("receive_commits_first", [False, True])
def test_delete_serializes_with_incoming_mail(api, isolated, tmp_path, monkeypatch, receive_commits_first):
    from app.services import mail_receive_service
    from app.services.parser_service import parse_email
    from tests.test_mail_receive import build_attachment_message

    client, headers = api
    factory, _sql = isolated
    data_dir = tmp_path / "data"
    _use_delete_storage(monkeypatch, data_dir)
    receiving, deleting, release = Event(), Event(), Event()
    raw = build_attachment_message("inbox@example.test")
    original_save = mail_receive_service._save_eml

    def hold_before_inserting(*args):
        path = original_save(*args)
        receiving.set()
        assert release.wait(5)
        return path

    def receive():
        with factory() as db:
            if receive_commits_first:
                @event.listens_for(db, "before_commit", once=True)
                def hold_before_commit(_):
                    receiving.set()
                    assert release.wait(5)
            return mail_receive_service.store_received_mail(
                db, Settings(data_dir=data_dir), parse_email(raw), raw
            )

    def observe_delete(_conn, _cursor, statement, *_):
        if statement.lower().startswith("update mailboxes set"):
            deleting.set()

    if not receive_commits_first:
        monkeypatch.setattr(mail_receive_service, "_save_eml", hold_before_inserting)

    engine = factory.kw["bind"]
    event.listen(engine, "before_cursor_execute", observe_delete)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            delivery = pool.submit(receive)
            try:
                assert receiving.wait(4)
                removal = pool.submit(client.delete, "/api/mailboxes/1", headers=headers)
                assert deleting.wait(4)
                if not receive_commits_first:
                    assert removal.result(timeout=4).status_code == 204
            finally:
                release.set()
            assert removal.result(timeout=4).status_code == 204
            if receive_commits_first:
                assert delivery.result(timeout=4).id
            else:
                with pytest.raises(mail_receive_service.MailboxNotFoundError):
                    delivery.result(timeout=4)
    finally:
        event.remove(engine, "before_cursor_execute", observe_delete)
    assert not list((data_dir / "eml").glob("*.eml"))
    assert not list((data_dir / "attachments").glob("*/*"))
    with factory() as db:
        assert db.scalars(select(Email.id)).all() == []
        assert db.scalars(select(Attachment.id)).all() == []


def test_delete_preserves_files_still_referenced_by_another_mailbox(api, isolated, tmp_path, monkeypatch):
    client, headers = api
    factory, _sql = isolated
    data_dir = tmp_path / "data"
    _use_delete_storage(monkeypatch, data_dir)
    _, _, eml, attachment = _mail_fixture(factory, data_dir)
    with factory() as db:
        db.add(Email(
            mailbox_id=2, sender="source@example.test", receiver="empty@example.test",
            received_at=datetime(2026, 1, 1), eml_path=str(eml),
            attachments=[Attachment(original_name="legacy.txt", stored_name=attachment.name,
                                    file_path=str(attachment), file_size=12)],
        ))
        db.commit()
    result = client.delete("/api/mailboxes/1", headers=headers)
    assert result.status_code == 204 and result.headers["X-Mailbox-Cleanup-Warning"] == "incomplete"
    assert eml.is_file() and attachment.is_file()
    with factory() as db:
        assert db.scalars(select(Email.mailbox_id)).all() == [2]
        assert db.scalars(select(Attachment.file_path)).all() == [str(attachment)]
