"""Offline Chromium smoke test of a production build with a real, throwaway FastAPI app.

Install backend/requirements.txt and playwright in a test venv, install Chromium,
build frontend/ (npm ci && npm run build), then:
  python qa/browser_smoke.py --out /tmp/email-ui-evidence
No SMTP, existing DB, deployment, or storage state is used.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

USER, PASSWORD = "fixtureadmin", "LocalOnly!27493"
FIXTURE = b"Synthetic attachment, from the local UI test only.\n"
BASE = Path(__file__).resolve().parents[1]


def seed():
    from app.config.settings import get_settings
    from app.database.session import SessionLocal
    from app.models import Email, Mailbox, OutboundEmail, Tag
    from app.services.attachment_service import save_relevant_attachments
    from app.services.parser_service import ParsedAttachment

    with SessionLocal() as db:
        tag = Tag(name="项目")
        local = "studio"
        mailbox = Mailbox(
            local_part=local,
            email_address=local + "@example.test",
            display_name="项目来信",
            tags=[tag],
        )
        db.add(mailbox)
        db.flush()
        for i in range(23):
            name = "qateam" + str(i).zfill(2)
            db.add(Mailbox(local_part=name, email_address=name + "@example.test"))
        email = Email(
            mailbox_id=mailbox.id,
            sender="fixture@example.org",
            receiver=mailbox.email_address,
            subject="项目审核验证码",
            body_text="这是一封合成验收邮件。\n验证码：234567。",
            is_read=False,
            verification_code="234567",
            received_at=datetime(2026, 1, 2, 12, 34, 56, tzinfo=UTC),
        )
        db.add(email)
        db.flush()
        save_relevant_attachments(
            db,
            get_settings(),
            email,
            [ParsedAttachment("verification.txt", "text/plain", FIXTURE)],
        )
        for status, attempts in [
            ("queued", 0),
            ("sending", 1),
            ("sent", 1),
            ("retrying", 1),
            ("failed", 2),
            ("failed", 5),
        ]:
            db.add(
                OutboundEmail(
                    sender_mailbox_id=mailbox.id,
                    sender=mailbox.email_address,
                    recipient="fixture@example.org",
                    subject=f"场景：{status} ({attempts})",
                    body_text="这是模拟状态，不是投递记录。",
                    status=status,
                    attempt_count=attempts,
                    message_id=uuid4().hex + "@example.test",
                    last_error="演示投递失败" if status == "failed" else None,
                    idempotency_key=str(uuid4()),
                )
            )
        db.commit()


def run(repo, out, chrome, only=None):
    import uvicorn
    from app.database.session import engine
    from app.main import app
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    dist = repo / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        raise RuntimeError("Build frontend first")
    app.mount(
        "/assets", StaticFiles(directory=dist / "assets"), name="qa-static-assets"
    )

    @app.get("/favicon.png", include_in_schema=False)
    def icon():
        return FileResponse(dist / "favicon.png")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        from fastapi import HTTPException

        if path.startswith("api/"):
            raise HTTPException(404)
        return FileResponse(dist / "index.html")

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    url = "http://127.0.0.1:" + str(sock.getsockname()[1])
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
    thread = threading.Thread(
        target=server.run, kwargs={"sockets": [sock]}, daemon=True
    )
    thread.start()
    for _ in range(250):
        if server.started:
            break
        if not thread.is_alive():
            raise RuntimeError("isolated server failed during startup")
        time.sleep(0.02)
    if not server.started:
        raise RuntimeError("isolated server not ready")
    out.mkdir(parents=True, exist_ok=True)
    rows, errors, screenshots, requests, sizes = [], [], [], [], []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=chrome or None, headless=True)
            ctx = browser.new_context(
                viewport={"width": 1440, "height": 900},
                locale="zh-CN",
                permissions=["clipboard-read", "clipboard-write"],
            )
            ctx.route(
                re.compile(r"^https?://"),
                lambda r: (
                    r.continue_() if r.request.url.startswith(url + "/") else r.abort()
                ),
            )
            p = ctx.new_page()
            p.set_default_timeout(4200)
            p.on("pageerror", lambda err: errors.append(str(err)))
            p.on(
                "response",
                lambda r: (
                    requests.append(
                        [r.request.method, r.url.replace(url, ""), r.status]
                    )
                    if "/api/" in r.url
                    else None
                ),
            )

            def go(path):
                p.goto(url + path, wait_until="domcontentloaded")
                p.locator("body").wait_for()

            def btn(name, root=None):
                return (root or p).get_by_role("button", name=name, exact=True)

            def dialog(name):
                return p.get_by_role("dialog", name=name, exact=True)

            def txt(value):
                return p.get_by_text(value, exact=True).first

            def shot(name):
                p.screenshot(
                    path=out / (name + ".png"), animations="disabled", full_page=True
                )
                screenshots.append(name)

            def case(name, fn):
                if only and name != "auth-guard-login" and name not in only:
                    return
                try:
                    fn()
                except Exception as e:  # noqa: BLE001 - record every failed check, continue the suite
                    reason = str(e).strip()[:1250] or type(e).__name__
                    rows.append({"check": name, "pass": False, "details": reason})
                    print("FAIL", name, reason, flush=True)
                    try:
                        shot("FAIL-" + name)
                        go("/dashboard")
                    except Exception as capture_error:  # noqa: BLE001 - preserve original failure
                        print(
                            "Unable to capture failure state:",
                            type(capture_error).__name__,
                            flush=True,
                        )
                else:
                    rows.append({"check": name, "pass": True})
                    print("PASS", name, flush=True)

            def login(passwd=PASSWORD):
                p.get_by_placeholder("输入管理员用户名").fill(USER)
                p.get_by_placeholder("输入密码").fill(passwd)
                btn("登录后台").click()

            def anonymous():
                go("/mailboxes")
                expect(btn("登录后台")).to_be_visible()
                assert p.url.endswith("/login")
                shot("desktop-login")
                login("wrong-fixture-password")
                expect(p.get_by_text("用户名或密码错误", exact=True)).to_be_visible()
                login()
                p.wait_for_url("**/dashboard")
                expect(txt("未读邮件")).to_be_visible()

            case("auth-guard-login", anonymous)

            def empty():
                go("/outbound/new")
                expect(
                    p.get_by_text(re.compile("还没有发件邮箱")).first
                ).to_be_visible()
                go("/mailboxes")
                expect(p.get_by_text(re.compile("还没有邮箱，创建"))).to_be_visible()
                go("/outbound")
                expect(p.get_by_text(re.compile("还没有发送记录。"))).to_be_visible()

            case("initial-empty", empty)
            seed()

            from browser_scenario_matrix import register as register_scenario_matrix

            register_scenario_matrix(
                p, go, btn, dialog, shot, case, requests, sizes, out
            )

            def route_survey():
                targets = [
                    ("/dashboard", "未读邮件", "overview"),
                    ("/mailboxes", "studio@example.test", "mailboxes"),
                    ("/mailboxes/1", "项目来信", "inbox"),
                    ("/emails/1", "项目审核验证码", "message"),
                    ("/outbound/new", "收件人", "compose"),
                    ("/outbound", "场景：sent (1)", "records"),
                    ("/tags", "项目", "tags"),
                    ("/settings", "系统配置", "settings"),
                    ("/unknown-url", "页面不存在", "not-found"),
                ]
                for width, height, mode in [
                    (1440, 900, "desktop"),
                    (390, 844, "narrow"),
                ]:
                    p.set_viewport_size({"width": width, "height": height})
                    for path, ready, label in targets:
                        go(path)
                        expect(p.get_by_text(ready, exact=False).first).to_be_visible()
                        p.wait_for_timeout(100)
                        shot(mode + "-" + label)
                        dims = p.evaluate(
                            """() => [document.documentElement.scrollWidth, ...Array.from(document.querySelectorAll('main'),e=>[e.clientWidth,e.scrollWidth]).flat()]"""
                        )
                        sizes.append([mode, label, width, dims])
                        assert dims[0] <= width + 1 and (
                            len(dims) < 3 or dims[2] <= dims[1] + 1
                        ), (path, dims)

            case("routes-two-sizes", route_survey)

            def phones():
                p.set_viewport_size({"width": 390, "height": 844})
                go("/dashboard")
                op = p.get_by_role("button", name=re.compile("主导航|打开导航")).first
                expect(op).to_be_visible()
                op.click()
                nav = p.get_by_role("link", name="邮箱管理")
                expect(nav).to_be_in_viewport()
                p.keyboard.press("Escape")
                expect(op).to_have_attribute("aria-expanded", "false")
                expect(op).to_be_focused()

            case("mobile-menu-escape-focus", phones)
            p.set_viewport_size({"width": 1440, "height": 900})

            def theme_escape():
                go("/dashboard")
                t = btn("页面背景")
                t.click()
                dark = btn("暗色")
                dark.focus()
                p.keyboard.press("Escape")
                expect(dark).not_to_be_visible()
                expect(t).to_be_focused()

            case("theme-escape-focus", theme_escape)

            def guarded_fail():
                p.route(
                    "**/api/admin/profile",
                    lambda r: r.fulfill(
                        status=503,
                        content_type="application/json",
                        body='{"detail":"temporarily unavailable"}',
                    ),
                )
                try:
                    go("/mailboxes")
                    expect(
                        p.get_by_role("heading", name="暂时无法验证登录状态")
                    ).to_be_visible()
                    expect(btn("studio@example.test")).to_have_count(0)
                    shot("desktop-service-interrupted")
                finally:
                    p.unroute("**/api/admin/profile")
                btn("重试").click()
                expect(btn("studio@example.test")).to_be_visible()
                assert p.url.endswith("/mailboxes")

            case("route-service-interruption", guarded_fail)

            def send_retry():
                go("/outbound/new?sender=1")
                expect(
                    p.locator(".el-select__selected-item")
                    .filter(has_text="studio@example.test")
                    .first
                ).to_be_visible()
                p.get_by_label("收件人", exact=True).fill("fixture@example.org")
                p.get_by_label("主题", exact=True).fill("重试场景")
                p.get_by_label("纯文本正文", exact=True).fill("仅本地排队，禁用出站。")
                keys = []

                def once(rt):
                    if rt.request.method != "POST":
                        return rt.continue_()
                    keys.append(rt.request.post_data_json["idempotency_key"])
                    response = (
                        rt.fetch()
                    )  # Commit to isolated DB; simulate a lost first reply.
                    if len(keys) == 1:
                        rt.abort("failed")
                    else:
                        rt.fulfill(response=response)

                p.route("**/api/outbound-emails", once)
                try:
                    btn("提交发送").click()
                    retry_button = btn("确认原任务")
                    expect(retry_button).to_be_visible()
                    expect(retry_button).to_be_enabled()
                    retry_button.click()
                    p.wait_for_url("**/outbound")
                    assert len(keys) == 2 and keys[0] == keys[1]
                    expect(p.get_by_text("重试场景", exact=True)).to_have_count(1)
                finally:
                    p.unroute("**/api/outbound-emails")

            case("outbound-uncertain-retry", send_retry)

            def search_copy():
                go("/mailboxes")
                search = p.get_by_role("textbox", name="查找邮箱")
                search.fill("missing-qa-only")
                expect(p.get_by_text(re.compile("没有符合条件的邮箱"))).to_be_visible()
                search.fill("studio")
                addr = p.get_by_text("studio@example.test", exact=True).first
                expect(addr).to_be_visible()
                p.get_by_label("复制邮箱地址 studio@example.test").click()
                assert (
                    p.evaluate("navigator.clipboard.readText()")
                    == "studio@example.test"
                )
                btn("studio@example.test").click()
                p.wait_for_url("**/mailboxes/1")
                btn("项目审核验证码").click()
                p.wait_for_url("**/emails/1")
                expect(txt("234567")).to_be_visible()
                with p.expect_download() as download:
                    btn("下载 verification.txt").click()
                d = download.value
                assert (
                    d.suggested_filename == "verification.txt"
                    and d.path().read_bytes() == FIXTURE
                )
                p.get_by_role("button", name=re.compile("返回邮箱")).click()
                expect(btn("项目审核验证码")).to_be_visible()
                expect(p.get_by_text("未读", exact=True)).to_have_count(0)

            case("search-copy-read-download", search_copy)

            def preserve_inbox_directory():
                go("/mailboxes")
                search = p.get_by_role("textbox", name="查找邮箱")
                search.fill("studio")
                expect(btn("studio@example.test")).to_be_visible()
                btn("筛选标签").click()
                btn("项目").click()
                p.get_by_text("全部标签", exact=True).click()
                expect(btn("studio@example.test")).to_be_visible()

                btn("studio@example.test").click()
                p.wait_for_url("**/mailboxes/1")
                p.go_back()
                expect(search).to_have_value("studio")
                expect(btn("项目")).to_have_attribute("aria-pressed", "true")

                btn("studio@example.test").click()
                btn("项目审核验证码").click()
                p.wait_for_url("**/emails/1")
                p.get_by_role("button", name=re.compile("返回邮箱")).click()
                expect(btn("项目审核验证码")).to_be_visible()
                p.get_by_role("button", name=re.compile("返回邮箱")).click()
                expect(search).to_have_value("studio")
                expect(btn("项目")).to_have_attribute("aria-pressed", "true")
                expect(p.get_by_role("radio", name="全部标签")).to_be_checked()
                assert p.url.endswith("/mailboxes")

                # The criteria do not leak from this history entry to a different tab.
                sibling = ctx.new_page()
                try:
                    sibling.goto(url + "/mailboxes")
                    expect(sibling.get_by_role("textbox", name="查找邮箱")).to_have_value("")
                finally:
                    sibling.close()

            case("mailbox-retains-filter-through-message", preserve_inbox_directory)

            def paging():
                go("/mailboxes")
                search = p.get_by_role("textbox", name="查找邮箱")
                search.fill("qateam")
                expect(p.get_by_text("共 23 个邮箱")).to_be_visible()
                p.get_by_role(
                    "button", name=re.compile("下一页|next page", re.IGNORECASE)
                ).first.click()
                expect(p.get_by_text("共 23 个邮箱")).to_be_visible()
                expect(p.locator("article.mailbox-row")).to_have_count(3)
                first = p.locator("article.mailbox-row .row-title").first
                original = first.text_content()
                first.click()
                p.get_by_role("button", name=re.compile("返回邮箱")).click()
                expect(search).to_have_value("qateam")
                expect(p.locator(".el-pager .is-active")).to_have_text("2")
                expect(p.locator("article.mailbox-row")).to_have_count(3)
                expect(first).to_have_text(original)

            case("mailbox-pagination", paging)

            def tags():
                go("/tags")
                btn("增加标签").click()
                dlg = dialog("增加标签")
                dlg.get_by_role("textbox").fill("复核")
                btn("创建", dlg).click()
                card = p.locator(".tag-line.directory-row").filter(has_text="复核")
                btn("操作：复核", card).click()
                p.get_by_role("menuitem", name="修改名称").click()
                dlg = dialog("修改标签")
                dlg.get_by_role("textbox").fill("待回信")
                btn("保存", dlg).click()
                card = p.locator(".tag-line.directory-row").filter(has_text="待回信")
                expect(card).to_be_visible()
                go("/mailboxes/1")
                btn("更多操作").click()
                p.get_by_role("menuitem", name="管理邮箱标签").click()
                btn("待回信").click()
                expect(btn("待回信")).to_have_attribute("aria-pressed", "true")
                go("/tags")
                card = p.locator(".tag-line.directory-row").filter(has_text="待回信")
                btn("操作：待回信", card).click()
                p.get_by_role("menuitem", name="删除标签").click()
                p.locator(".el-message-box").get_by_role(
                    "button", name=re.compile("取消|Cancel", re.IGNORECASE)
                ).click()
                expect(card).to_be_visible()
                btn("操作：待回信", card).click()
                p.get_by_role("menuitem", name="删除标签").click()
                p.locator(".el-message-box__btns button").last.click()
                expect(card).to_have_count(0)

            case("tag-crud-and-assign", tags)

            def synthetic_message(recipient):
                from email.message import EmailMessage

                from app.config.settings import get_settings
                from app.database.session import SessionLocal
                from app.services.mail_receive_service import store_received_mail
                from app.services.parser_service import parse_email

                msg = EmailMessage()
                msg["From"] = "fixture@example.org"
                msg["To"] = recipient
                msg["Subject"] = "验收验证码 234567"
                msg.set_content("这是可删除的合成收件。")
                msg.add_attachment(
                    FIXTURE,
                    maintype="text",
                    subtype="plain",
                    filename="verification.txt",
                )
                raw = msg.as_bytes()
                with SessionLocal() as db:
                    item = store_received_mail(
                        db, get_settings(), parse_email(raw), raw
                    )
                    return Path(item.eml_path), Path(item.attachments[0].file_path)

            def boxes():
                go("/mailboxes")
                btn("创建邮箱").click()
                dlg = dialog("创建邮箱")
                dlg.get_by_label("邮箱前缀").fill("fixturebox")
                dlg.get_by_label("显示名称").fill("验收复核")
                btn("创建", dlg).click()
                expect(dlg).not_to_be_visible()
                search = p.get_by_role("textbox", name="查找邮箱")
                search.fill("fixturebox")
                expect(txt("fixturebox@example.test")).to_be_visible()
                eml, attachment = synthetic_message("fixturebox@example.test")
                btn("fixturebox@example.test").click()
                expect(
                    p.get_by_role("heading", name="fixturebox@example.test")
                ).to_be_visible()
                sibling = ctx.new_page()
                sibling.goto(p.url)
                old_row = sibling.get_by_role("button", name="验收验证码 234567")
                expect(old_row).to_be_visible()
                btn("更多操作").click()
                p.get_by_role("menuitem", name="删除邮箱").click()
                btn("取消", p.locator(".el-message-box")).click()
                expect(p.locator(".el-message-box:visible")).to_have_count(0)
                expect(btn("更多操作")).to_be_visible()
                btn("更多操作").click()
                p.get_by_role("menuitem", name="删除邮箱").click()
                btn("确认删除").click()
                p.wait_for_url("**/mailboxes")
                p.get_by_role("textbox", name="查找邮箱").fill("fixturebox")
                expect(p.get_by_text(re.compile("没有符合条件的邮箱"))).to_be_visible()

                sibling.bring_to_front()
                expect(
                    sibling.get_by_text("邮箱不存在，或已在其他页面删除。")
                ).to_be_visible(timeout=6500)
                expect(old_row).to_have_count(0)
                expect(sibling.get_by_role("button", name="更多操作")).to_have_count(0)
                assert not eml.exists() and not attachment.exists()
                sibling.close()

            case("mailbox-create-delete", boxes)

            def partial_cleanup():
                # A single synthetic, application-owned file is held by the fixture. The
                # real delete transaction and warning header flow through the production API.
                from unittest.mock import patch

                eml, attachment = synthetic_message("qateam22@example.test")
                unlink = Path.unlink

                def locked(path, *args, **kwargs):
                    if path == attachment:
                        raise PermissionError("simulated busy synthetic attachment")
                    return unlink(path, *args, **kwargs)

                go("/mailboxes/24")
                expect(btn("验收验证码 234567")).to_be_visible()
                btn("更多操作").click()
                p.get_by_role("menuitem", name="删除邮箱").click()
                with patch.object(Path, "unlink", locked):
                    with p.expect_response(
                        lambda r: (
                            r.request.method == "DELETE"
                            and r.url.endswith("/api/mailboxes/24")
                        )
                    ) as req:
                        btn("确认删除").click()
                    assert (
                        req.value.status == 204
                        and req.value.headers.get("x-mailbox-cleanup-warning")
                        == "incomplete"
                    )
                p.wait_for_url("**/mailboxes")
                expect(p.get_by_text(re.compile("部分附件文件未清理"))).to_be_visible()
                assert not eml.exists() and attachment.exists()
                attachment.unlink()

            case("mailbox-partial-file-cleanup", partial_cleanup)

            def imports():
                go("/mailboxes")
                btn("更多邮箱操作").click()
                p.get_by_role("menuitem", name="上传用户名 JSON").click()
                dlg = dialog("上传用户名 JSON")
                picker = dlg.locator("input[type=file]")
                picker.set_input_files(
                    {
                        "name": "broken.json",
                        "mimeType": "application/json",
                        "buffer": b"{",
                    }
                )
                expect(btn("开始导入", dlg)).not_to_be_enabled()
                picker.set_input_files(
                    {
                        "name": "qa-usernames.json",
                        "mimeType": "application/json",
                        "buffer": b'{"usernames":["fixturepool","fixturepool","bad name"]}',
                    }
                )
                btn("开始导入", dlg).click()
                expect(txt("导入结果")).to_be_visible()
                expect(dlg.get_by_text("bad name", exact=True)).to_be_visible()
                shot("desktop-import-result")
                btn("关闭", dlg).click()
                btn("更多邮箱操作").click()
                p.get_by_role("menuitem", name="批量生成").click()
                dlg = dialog("批量生成邮箱")
                n = dlg.get_by_role("spinbutton")
                n.fill("1")
                n.press("Tab")
                btn("开始生成", dlg).click()
                expect(dlg).not_to_be_visible()
                p.get_by_role("textbox", name="查找邮箱").fill("fixturepool")
                expect(txt("fixturepool@example.test")).to_be_visible()

            case("import-invalid-valid-batch", imports)

            def records():
                go("/outbound")
                row = p.locator("article.outbound-row").filter(
                    has_text="场景：failed (5)"
                )
                expect(btn("重试", row)).to_be_disabled()
                row = p.locator("article.outbound-row").filter(
                    has_text="场景：failed (2)"
                )
                btn("详情", row).click()
                dlg = dialog("发送详情")
                expect(dlg.get_by_text("演示投递失败", exact=True)).to_be_visible()
                shot("desktop-record-detail")
                btn("刷新详情", dlg).click()
                expect(dlg.get_by_text("场景：failed (2)", exact=True)).to_be_visible()
                btn("关闭", dlg).click()
                btn("重试", row).click()
                btn("取消", p.locator(".el-message-box")).click()
                expect(btn("重试", row)).to_be_enabled()
                btn("重试", row).click()
                btn("确认重试").click()
                expect(row.get_by_text("等待发送", exact=True)).to_be_visible()
                expect(dialog("重试确认")).not_to_be_visible()
                p.locator(".el-select__wrapper").first.click()
                p.get_by_role("option", name="发信服务已接收", exact=True).click()
                expect(
                    p.locator("article.outbound-row").filter(has_text="场景：sent (1)")
                ).to_have_count(1)
                expect(
                    p.locator("article.outbound-row").filter(
                        has_text="场景：failed (5)"
                    )
                ).to_have_count(0)

            case("outbound-status-details-retry-filter", records)

            def normal_send():
                go("/outbound/new?sender=1")
                btn("提交发送").click()
                expect(txt("请输入单个有效邮箱")).to_be_visible()
                p.get_by_label("收件人", exact=True).fill("fixture@example.org")
                p.get_by_label("主题", exact=True).fill("本地提交校验")
                p.get_by_label("纯文本正文", exact=True).fill("禁用队列，不会投递。")
                btn("提交发送").click()
                p.wait_for_url("**/outbound")
                row = p.locator("article.outbound-row").filter(has_text="本地提交校验")
                expect(row.get_by_text("等待发送", exact=True)).to_be_visible()

            case("outbound-validate-enqueue", normal_send)

            def timezone_display():
                other = browser.new_context(
                    timezone_id="Asia/Shanghai",
                    locale="zh-CN",
                    storage_state=ctx.storage_state(),
                )
                try:
                    view = other.new_page()
                    view.goto(url + "/emails/1")
                    expect(
                        view.get_by_role("heading", name="项目审核验证码")
                    ).to_be_visible()
                    local_time = (
                        view.locator(".email-meta dt")
                        .filter(has_text="接收时间")
                        .locator("xpath=following-sibling::dd[1]")
                    )
                    expect(local_time).to_contain_text("20:34:56")
                finally:
                    other.close()

            case("utc-to-local-received-time", timezone_display)

            def settings():
                go("/settings")
                row = p.locator(".setting-row").filter(
                    has_text="每个邮箱最多保留邮件数"
                )
                n = row.get_by_role("spinbutton")
                n.fill("12")
                n.press("Tab")
                btn("保存", row).click()
                p.locator(".el-message-box__btns button").last.click()
                expect(
                    p.get_by_text(re.compile("配置已保存|设置已保存")).first
                ).to_be_visible()
                p.reload()
                expect(p.get_by_role("spinbutton")).to_have_value("12")

            case("settings-save-reload", settings)

            def themes():
                go("/settings")
                for label, value in [
                    ("暗色", "dark"),
                    ("羊毛纸", "paper"),
                    ("纯白", "white"),
                    ("跟随系统", "system"),
                ]:
                    btn("页面背景").click()
                    btn(label).click()
                    p.reload()
                    expect(p.locator("html")).to_have_attribute("data-theme", value)
                    if value == "dark":
                        shot("desktop-dark-settings")

            case("theme-four-reload", themes)

            def missing():
                go("/emails/99999")
                expect(txt("邮件不存在")).to_be_visible()
                btn("重新加载").click()
                expect(txt("邮件不存在")).to_be_visible()
                go("/mailboxes/99999")
                expect(txt("邮箱不存在，或已在其他页面删除。")).to_be_visible()

            case("not-found-details", missing)

            def polling():
                from app.database.session import SessionLocal
                from app.models import Email

                # Use the maximum retention pattern: replace one message with another at the same count.
                go("/mailboxes/2")
                expect(p.get_by_text(re.compile("还没有收到邮件"))).to_be_visible()

                def deliver(subject):
                    with SessionLocal() as db:
                        e = Email(
                            mailbox_id=2,
                            sender="fixture@example.org",
                            receiver="qateam00@example.test",
                            subject=subject,
                            body_text="Synthetic body not for polling",
                            is_read=False,
                            received_at=datetime.now(UTC),
                        )
                        db.add(e)
                        db.commit()
                        return e.id

                first = deliver("新邮件甲")
                expect(btn("新邮件甲")).to_be_visible(timeout=5000)
                expect(txt("有新邮件到达")).to_be_visible()
                with SessionLocal() as db:
                    db.delete(db.get(Email, first))
                    db.commit()
                deliver("新邮件乙")
                expect(btn("新邮件乙")).to_be_visible(timeout=5000)
                expect(btn("新邮件甲")).to_have_count(0)
                assert any("/api/mailboxes/2/email-summaries" in r[1] for r in requests)

            case("inbox-poll-first-and-replaced", polling)

            def filters():
                go("/dashboard")
                btn("查看邮箱").click()
                p.wait_for_url("**/mailboxes?sort=unread_desc")
                expect(p.get_by_text("未读优先", exact=True).first).to_be_visible()
                btn("筛选标签").click()
                btn("项目").click()
                expect(p.get_by_text("共 1 个邮箱", exact=True)).to_be_visible()
                p.get_by_text("全部标签", exact=True).click()
                expect(btn("studio@example.test")).to_be_visible()

            case("dashboard-link-and-tag-filter", filters)

            def list_error():
                go("/mailboxes")
                expect(btn("studio@example.test")).to_be_visible()
                pattern = "**/api/mailboxes?*"
                p.route(
                    pattern,
                    lambda rt: rt.fulfill(
                        status=503, content_type="application/json", body="{}"
                    ),
                )
                try:
                    p.get_by_role("textbox", name="查找邮箱").fill("qateam01")
                    expect(
                        p.get_by_role("alert").filter(has_text="邮箱列表加载失败")
                    ).to_be_visible()
                    expect(btn("studio@example.test")).to_be_visible()
                finally:
                    p.unroute(pattern)
                btn("重新加载").click()
                expect(btn("qateam01@example.test")).to_be_visible()
                expect(btn("studio@example.test")).to_have_count(0)

            case("mailbox-load-failure-and-recovery", list_error)

            def compact():
                p.set_viewport_size({"width": 320, "height": 568})
                try:
                    for path, label, ready in [
                        ("/dashboard", "overview", "运行概览"),
                        ("/mailboxes", "mailboxes", "邮箱管理"),
                        ("/outbound", "outbound", "场景：sent (1)"),
                        ("/settings", "settings", "系统配置"),
                        ("/emails/1", "message", "项目审核验证码"),
                    ]:
                        go(path)
                        expect(
                            p.get_by_role("main").get_by_text(ready, exact=True).first
                        ).to_be_visible()
                        dims = p.evaluate(
                            """() => [document.documentElement.scrollWidth,document.querySelector('main').clientWidth,document.querySelector('main').scrollWidth]"""
                        )
                        sizes.append(["compact", label, 320, dims])
                        assert dims[0] <= 321 and dims[2] <= dims[1] + 1, (path, dims)
                    go("/mailboxes")
                    btn("更多邮箱操作").click()
                    p.get_by_role("menuitem", name="上传用户名 JSON").click()
                    dlg = dialog("上传用户名 JSON")
                    expect(dlg).to_be_visible()
                    x = dlg.bounding_box()
                    assert x and x["x"] >= -1 and x["width"] + x["x"] <= 321, x
                    btn("关闭", dlg).click()
                    expect(dlg).not_to_be_visible()
                finally:
                    p.set_viewport_size({"width": 1440, "height": 900})

            case("320px-pages-and-modal", compact)

            def delayed_verify():
                go("/settings")
                p.get_by_role("tab", name="管理员账户").click()
                btn("修改管理员信息").click()
                verify = dialog("验证当前密码")
                entered = verify.get_by_label("当前密码", exact=True)
                entered.fill(PASSWORD)
                held = []
                pattern = "**/api/admin/verify-password"
                p.route(pattern, lambda rt: held.append(rt))
                try:
                    with p.expect_request(pattern):
                        entered.press("Enter")
                    expect(btn("关闭", verify)).to_be_disabled()
                    p.keyboard.press("Escape")
                    expect(verify).to_be_visible()
                    assert len(held) == 1, (
                        f"Expected one verification request, got {len(held)}"
                    )
                    held[0].fulfill(
                        status=503, content_type="application/json", body="{}"
                    )
                    expect(
                        verify.get_by_text(re.compile("未能验证密码。请检查连接后重试"))
                    ).to_be_visible()
                    expect(
                        verify.get_by_text("当前密码不正确", exact=True)
                    ).to_have_count(0)
                    btn("关闭", verify).click()
                    expect(verify).not_to_be_visible()
                    expect(dialog("修改管理员信息")).not_to_be_visible()
                finally:
                    p.unroute(pattern)

            case("account-pending-interruption-close", delayed_verify)

            def account():
                go("/settings")
                p.get_by_role(
                    "tab", name=re.compile("密码修改|管理员账户|管理员信息")
                ).click()
                expect(txt(USER)).to_be_visible()
                btn("修改管理员信息").click()
                dlg = dialog("验证当前密码")
                dlg.get_by_label("当前密码", exact=True).fill("incorrect-fixture")
                btn("继续", dlg).click()
                expect(txt("当前密码不正确")).to_be_visible()
                assert p.url.endswith("/settings")
                dlg.get_by_label("当前密码", exact=True).fill(PASSWORD)
                btn("继续", dlg).click()
                edit = dialog("修改管理员信息")
                expect(edit).to_be_visible()
                edit.get_by_label("新密码", exact=True).fill(PASSWORD + "Z")
                btn("修改管理员信息", edit).click()
                confirm = p.locator(".el-message-box")
                confirm.locator("input").fill(PASSWORD + "Z")
                btn("确认修改", confirm).click()
                p.wait_for_url("**/login")
                login(PASSWORD + "Z")
                p.wait_for_url("**/dashboard")

            case("account-verify-change-relogin", account)

            def logout():
                go("/dashboard")
                sibling = ctx.new_page()
                sibling.goto(url + "/tags")
                expect(sibling.get_by_role("heading", name="标签管理")).to_be_visible()
                p.locator("aside").get_by_role("button", name="退出登录").click()
                btn("取消", p.locator(".el-message-box")).click()
                expect(txt("未读邮件")).to_be_visible()
                p.locator("aside").get_by_role("button", name="退出登录").click()
                btn("退出登录", p.locator(".el-message-box")).click()
                p.wait_for_url("**/login")
                sibling.wait_for_url("**/login")
                sibling.close()
                p.set_viewport_size({"width": 390, "height": 844})
                shot("narrow-login")

            case("logout-cancel-and-cross-tab", logout)

            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        sock.close()
        engine.dispose()
    for unknown in sorted((only or set()) - {r["check"] for r in rows}):
        rows.append({"check": unknown, "pass": False, "details": "Unknown check name"})
    report = {
        "browser": browser.version,
        "checks": rows,
        "page_errors": errors,
        "viewport_widths": sizes,
        "screenshots": screenshots,
        "api_responses": requests,
    }
    (out / "evidence.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if any(not r["pass"] for r in rows) or errors else 0


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--repo", type=Path, default=BASE)
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--chromium", default=shutil.which("chromium"))
    a.add_argument(
        "--only",
        action="append",
        help="Run one named check (repeatable); fixture login always runs",
    )
    args = a.parse_args()
    repo = args.repo.resolve()
    with tempfile.TemporaryDirectory(prefix="email-browser-fixture-") as td:
        os.environ.update(
            EMAIL_DATABASE_URL="sqlite:///" + td + "/qa.sqlite",
            EMAIL_DATA_DIR=td,
            EMAIL_LOG_DIR=td + "/logs",
            EMAIL_NAMES_DIR=td + "/names",
            EMAIL_ENVIRONMENT="development",
            EMAIL_ALLOWED_DOMAIN="example.test",
            EMAIL_OUTBOUND_WORKER_ENABLED="false",
            EMAIL_JWT_SECRET_KEY=uuid4().hex + uuid4().hex,
            EMAIL_BOOTSTRAP_ADMIN_USERNAME=USER,
            EMAIL_BOOTSTRAP_ADMIN_PASSWORD=PASSWORD,
        )
        sys.path.insert(0, str(repo / "backend"))
        return run(repo, args.out.resolve(), args.chromium, set(args.only or []))


if __name__ == "__main__":
    sys.exit(main())
