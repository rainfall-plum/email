import os
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, load_only, selectinload

from app.config.logging import get_logger
from app.config.settings import Settings
from app.models import Attachment, Email, Mailbox
from app.services.code_service import extract_verification_code
from app.services.attachment_service import save_relevant_attachments
from app.services.parser_service import ParsedMail
from app.services.system_settings_service import get_effective_max_emails

mail_logger = get_logger("mail")


class MailReceiveError(Exception):
    pass


class MailboxNotFoundError(MailReceiveError):
    """Permanent SMTP rejection for an unknown or disabled mailbox."""


def _save_eml(raw_message: bytes, data_dir: Path) -> Path:
    eml_dir = data_dir / "eml"
    eml_dir.mkdir(parents=True, exist_ok=True)
    final_path = eml_dir / f"{uuid.uuid4().hex}.eml"
    temp_path = eml_dir / f".{final_path.name}.tmp"
    try:
        temp_path.write_bytes(raw_message)
        os.replace(temp_path, final_path)
        return final_path
    except OSError as exc:
        temp_path.unlink(missing_ok=True)
        mail_logger.error("EML file save failed path=%s", final_path, exc_info=True)
        raise MailReceiveError("邮件文件保存失败") from exc


def _find_mailbox(db: Session, receiver: str) -> Mailbox | None:
    return db.scalar(
        select(Mailbox).where(
            Mailbox.email_address == receiver.lower(),
            Mailbox.enabled.is_(True),
        )
    )


def _prune_overflow(db: Session, mailbox: Mailbox, keep: int) -> list[tuple[int, list[Path]]]:
    # Skip retained messages in the existing mailbox/date index. Only project
    # deletion metadata for overflow rows; never materialize the retained bodies.
    victims = db.scalars(
        select(Email)
        .where(Email.mailbox_id == mailbox.id)
        .order_by(Email.received_at.desc(), Email.id.desc())
        .offset(keep)
        .options(
            load_only(Email.id, Email.mailbox_id, Email.eml_path),
            selectinload(Email.attachments).load_only(Attachment.id, Attachment.email_id, Attachment.file_path),
        )
    )
    expired = []
    for old_email in victims:
        paths = [Path(old_email.eml_path)] if old_email.eml_path else []
        paths.extend(Path(attachment.file_path) for attachment in old_email.attachments)
        expired.append((old_email.id, paths))
        db.delete(old_email)
    return expired


def _unlink_pruned_files(paths: list[Path]) -> None:
    # A failed DB commit must never remove files for still-retained rows.
    # Conversely an unlink failure AFTER commit cannot be fixed by redelivering.
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            mail_logger.error("Cannot unlink expired mail file path=%s", path, exc_info=True)


def store_received_mail(
    db: Session,
    settings: Settings,
    parsed_mail: ParsedMail,
    raw_message: bytes,
) -> Email:
    mailbox = _find_mailbox(db, parsed_mail.receiver)
    if mailbox is None:
        mail_logger.warning("Recipient mailbox not found or disabled receiver=%s", parsed_mail.receiver)
        raise MailboxNotFoundError("收件邮箱不存在或已停用")
    eml_path = _save_eml(raw_message, settings.data_dir)
    saved_attachments = []
    email = Email(
        mailbox_id=mailbox.id,
        sender=parsed_mail.sender,
        receiver=parsed_mail.receiver,
        subject=parsed_mail.subject,
        body_text=parsed_mail.body_text,
        body_html=parsed_mail.body_html,
        verification_code=extract_verification_code(
            parsed_mail.subject, parsed_mail.body_text, parsed_mail.body_html
        ),
        is_read=False,
        eml_path=str(eml_path),
        message_date=parsed_mail.message_date,
        received_at=parsed_mail.received_at,
    )
    db.add(email)
    try:
        db.flush()
        # Flush has acquired the SQLite write lock. Confirm the initially
        # matched mailbox still owns this delivery before committing it.
        created_at = db.scalar(select(Mailbox.created_at).where(
            Mailbox.id == mailbox.id,
            Mailbox.email_address == mailbox.email_address,
            Mailbox.enabled.is_(True),
        ))
        if created_at != mailbox.created_at:
            raise MailboxNotFoundError("收件邮箱不存在或已停用")
        saved_attachments = save_relevant_attachments(db, settings, email, parsed_mail.attachments)
        if saved_attachments:
            db.flush()  # Include the new attachments if this mail itself is outside retention.
        expired = _prune_overflow(db, mailbox, get_effective_max_emails(db, settings))
        email_id = email.id
        db.commit()
    except Exception as exc:
        db.rollback()
        eml_path.unlink(missing_ok=True)
        for attachment in saved_attachments:
            Path(attachment.file_path).unlink(missing_ok=True)
        if isinstance(exc, MailboxNotFoundError):
            raise
        mail_logger.error("Mail database save failed receiver=%s", parsed_mail.receiver, exc_info=True)
        raise MailReceiveError("邮件保存失败") from exc
    for expired_id, paths in expired:
        _unlink_pruned_files(paths)
        mail_logger.info("Delete old mail mailbox=%s email_id=%s reason=mailbox_limit",
                         parsed_mail.receiver, expired_id)
    mail_logger.info(
        "Receive mail from=%s to=%s email_id=%s",
        parsed_mail.sender,
        parsed_mail.receiver,
        email_id,
    )
    return email
