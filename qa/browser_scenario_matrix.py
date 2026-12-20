"""Extra workflow assertions for the offline production-build Playwright runner."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect


def register(page, go, btn, dialog, shot, case, requests, sizes, out):
    def anonymous_unknown_route():
        base = urlparse(page.url)
        for width, height in [(1440, 900), (320, 568)]:
            context = page.context.browser.new_context(
                viewport={"width": width, "height": height}
            )
            try:
                view = context.new_page()
                view.goto(f"{base.scheme}://{base.netloc}/broken-route")
                expect(view.get_by_text("页面不存在", exact=True)).to_be_visible()
                mobile_menu = view.get_by_role("button", name="打开主导航")
                if mobile_menu.is_visible():
                    mobile_menu.click()
                    expect(view.get_by_role("button", name="退出登录")).to_be_visible()
                if view.get_by_role("button", name="退出登录").is_visible():
                    view.screenshot(
                        path=out / "anonymous-not-found-false-admin-shell.png",
                        animations="disabled",
                    )
                    raise AssertionError(
                        "未登录的 404 显示管理员主导航及退出登录；页面并无有效会话"
                    )
                expect(mobile_menu).to_have_count(0)
                expect(view.get_by_role("navigation", name="主导航")).to_have_count(0)
                cta = view.get_by_role("button", name="去登录")
                cta.focus()
                expect(cta).to_be_focused()
                view.keyboard.press("Enter")
                view.wait_for_url("**/login")
                expect(view.get_by_role("heading", name="管理员登录")).to_be_visible()
            finally:
                context.close()

    case("matrix-anonymous-not-found-no-admin-shell", anonymous_unknown_route)

    def authorized_unknown_route():
        go("/broken-route")
        expect(page.get_by_text("页面不存在", exact=True)).to_be_visible()
        expect(page.get_by_role("navigation", name="主导航")).to_be_visible()
        expect(btn("退出登录")).to_be_visible()
        action = btn("返回概览")
        action.focus()
        expect(action).to_be_focused()
        page.keyboard.press("Enter")
        page.wait_for_url("**/dashboard")

    case("matrix-authorized-not-found-retains-navigation", authorized_unknown_route)

    def login_start_and_theme_with_full_storage():
        base = urlparse(page.url)
        context = page.context.browser.new_context(viewport={"width": 390, "height": 844})
        try:
            context.add_init_script("""
                window.__anonymousShellSeen = false;
                new MutationObserver(() => {
                  if (document.querySelector('.app-shell')) window.__anonymousShellSeen = true;
                }).observe(document, {subtree: true, childList: true});
                const nativeSet = Storage.prototype.setItem;
                Storage.prototype.setItem = function (key, value) {
                  if (key === 'email_theme_mode') throw new DOMException('Full', 'QuotaExceededError');
                  return nativeSet.call(this, key, value);
                };
            """)
            view = context.new_page()
            view.goto(f"{base.scheme}://{base.netloc}/login")
            expect(view.get_by_role("heading", name="管理员登录")).to_be_visible()
            assert view.evaluate("window.__anonymousShellSeen") is False
            view.get_by_role("button", name="页面背景").click()
            view.get_by_role("button", name="暗色").click()
            expect(view.locator("html")).to_have_attribute("data-theme", "dark")
            expect(view.get_by_role("dialog", name="选择页面背景")).to_have_count(0)
            expect(view.get_by_text("背景已切换，浏览器未保存此设置。")).to_be_visible()
            view.screenshot(path=out / "matrix-narrow-theme-storage-full.png", animations="disabled")
        finally:
            context.close()

    case("matrix-neutral-login-start-and-theme-storage-full", login_start_and_theme_with_full_storage)

    def recoverable_loads():
        # The intercepted response represents temporary backend/network failure only.
        # Requests before and after interception reach the real app.
        scenarios = [
            (
                "/dashboard",
                "**/api/dashboard/stats",
                "统计数据加载失败",
                "刷新数据",
                "已接收邮件",
            ),
            ("/tags", "**/api/tags", "标签加载失败", "重新加载", "项目"),
            (
                "/settings",
                "**/api/settings",
                "配置加载失败",
                "重新加载",
                "每个邮箱最多保留邮件数",
            ),
            (
                "/outbound",
                "**/api/outbound-emails?**",
                "发送记录更新失败",
                "重新加载",
                "场景：sent (1)",
            ),
            (
                "/outbound/new",
                "**/api/outbound-emails/options",
                "发件邮箱加载失败",
                "重新加载",
                "收件人",
            ),
            (
                "/mailboxes/1",
                "**/api/mailboxes/1/email-summaries",
                "邮箱详情加载失败",
                "重新加载",
                "项目审核验证码",
            ),
            (
                "/emails/1",
                "**/api/emails/1",
                "邮件详情加载失败",
                "重新加载",
                "verification.txt",
            ),
        ]
        for pathname, pattern, failure, retry, content in scenarios:

            def respond(route):
                route.fulfill(status=503, content_type="application/json", body="{}")

            page.route(pattern, respond)
            try:
                go(pathname)
                expect(page.get_by_text(re.compile(failure)).first).to_be_visible()
            finally:
                page.unroute(pattern, respond)
            btn(retry).click()
            expect(page.get_by_text(content, exact=True).first).to_be_visible()
            expect(page.get_by_text(re.compile(failure)).first).not_to_be_visible()

    case("matrix-seven-page-load-failure-recovery", recoverable_loads)

    def delayed_loaded_lists():
        targets = [
            ("/dashboard", "**/api/dashboard/stats", ".metric-list", "—"),
            ("/mailboxes", "**/api/mailboxes?**", ".records", "正在加载邮箱…"),
            ("/tags", "**/api/tags", ".records", "正在加载标签…"),
            ("/outbound", "**/api/outbound-emails?**", ".records", "正在加载发送记录…"),
            ("/settings", "**/api/settings", ".settings-list", "正在加载配置…"),
        ]
        for path, api, view, status in targets:
            holding = []

            def hold(rt, target=holding):
                target.append(rt)

            page.route(api, hold)
            try:
                with page.expect_request(api):
                    go(path)
                expect(page.locator(view)).to_have_attribute("aria-busy", "true")
                expect(page.get_by_text(status, exact=True).first).to_be_visible()
                assert len(holding) == 1, path
                holding[0].fulfill(response=holding[0].fetch())
                expect(page.locator(view)).to_have_attribute("aria-busy", "false")
                expect(page.get_by_text(status, exact=True).first).not_to_be_visible()
            finally:
                page.unroute(api, hold)

    case("matrix-five-loading-views", delayed_loaded_lists)

    def compose_refresh_recovery():
        go("/outbound/new?sender=1")
        fields = [
            ("收件人", "fixture@example.org"),
            ("主题", "恢复原任务回归"),
            ("纯文本正文", "测试只进入本地队列。"),
        ]
        for label, value in fields:
            page.get_by_label(label, exact=True).fill(value)
        keys = []
        pattern = "**/api/outbound-emails"

        def drop_first_response(route):
            if route.request.method != "POST":
                return route.continue_()
            keys.append(route.request.post_data_json["idempotency_key"])
            response = route.fetch()
            assert response.status in (200, 201)
            if len(keys) == 1:
                return route.abort("failed")
            return route.fulfill(response=response)

        page.route(pattern, drop_first_response)
        try:
            btn("提交发送").click()
            expect(btn("确认原任务")).to_be_visible()
            page.reload(wait_until="domcontentloaded")
            found = page.get_by_role("heading", name="原发送任务已创建")
            retry = btn("确认原任务")
            submit = btn("提交发送")
            expect(found.or_(retry).or_(submit).first).to_be_visible()
            if found.is_visible():
                expect(submit).to_have_count(0)
                expect(
                    page.get_by_text(
                        re.compile(r"任务 #\d+ 已在系统中，不需要重复提交")
                    )
                ).to_be_visible()
                shot("matrix-compose-finds-prior-queued-task")
                btn("查看发送记录").click()
                page.wait_for_url("**/outbound?task=*")
                expect(
                    dialog("发送详情").get_by_text("恢复原任务回归", exact=True)
                ).to_be_visible()
                assert len(keys) == 1, "recovery must not POST the already-created task"
            elif retry.is_visible():
                retry.click()
                page.wait_for_url("**/outbound")
                assert len(keys) == 2 and len(set(keys)) == 1
            else:
                # Baseline evidence: reentering identical data after losing the pending
                # state makes a different task; SMTP stays disabled in the fixture.
                for label, value in fields:
                    page.get_by_label(label, exact=True).fill(value)
                submit.click()
                page.wait_for_url("**/outbound")
                matches = page.locator("article.outbound-row").filter(
                    has_text="恢复原任务回归"
                )
                expect(matches).to_have_count(2)
                assert keys[0] != keys[1]
                raise AssertionError(
                    "已入队但丢失首个响应；刷新后重新提交同一合成稿，用了新键，界面出现 2 个真实本地队列记录"
                )
            expect(
                page.locator("article.outbound-row").filter(has_text="恢复原任务回归")
            ).to_have_count(1)
        finally:
            page.unroute(pattern, drop_first_response)

    case("matrix-compose-reload-preserves-idempotency", compose_refresh_recovery)

    def search_retains_context():
        go("/mailboxes")
        search = page.get_by_role("textbox", name="查找邮箱")
        with page.expect_response(
            lambda r: "search=studio" in r.url and r.status == 200
        ):
            search.fill("studio")
        target = btn("studio@example.test")
        expect(target).to_be_visible()
        target.press("Enter")
        page.wait_for_url("**/mailboxes/1")
        page.get_by_role("button", name=re.compile("返回邮箱")).press("Enter")
        page.wait_for_url("**/mailboxes")
        expect(search).to_have_value("studio", timeout=1200)
        expect(page.locator("article.mailbox-row")).to_have_count(1)

    case("matrix-mailbox-open-return-preserves-filter", search_retains_context)

    def race_search():
        go("/mailboxes")
        expect(btn("studio@example.test")).to_be_visible()
        search = page.get_by_role("textbox", name="查找邮箱")
        delayed = []

        def hold(rt):
            if parse_qs(urlparse(rt.request.url).query).get("search") == ["qateam"]:
                delayed.append((rt, rt.fetch()))
            else:
                rt.continue_()

        pattern = "**/api/mailboxes?**"
        page.route(pattern, hold)
        try:
            with page.expect_request(lambda req: "search=qateam" in req.url):
                search.fill("qateam")
            search.fill("studio")
            expect(page.locator("article.mailbox-row")).to_have_count(1)
            expect(btn("studio@example.test")).to_be_visible()
            assert len(delayed) == 1
            delayed[0][0].fulfill(response=delayed[0][1])
            page.wait_for_timeout(150)
            expect(page.locator("article.mailbox-row")).to_have_count(1)
            expect(btn("studio@example.test")).to_be_visible()
        finally:
            page.unroute(pattern, hold)

    case("matrix-mailbox-ignore-outdated-search", race_search)

    def search_pagination():
        go("/mailboxes")
        expect(btn("studio@example.test")).to_be_visible()
        search = page.get_by_role("textbox", name="查找邮箱")
        search.fill("qateam")
        expect(page.get_by_text("共 23 个邮箱", exact=True)).to_be_visible()
        page.get_by_role(
            "button", name=re.compile("下一页|next page", re.IGNORECASE)
        ).click()
        expect(page.locator("article.mailbox-row")).to_have_count(3)
        start = len(requests)
        search.fill("studio")
        expect(page.get_by_text("共 1 个邮箱", exact=True)).to_be_visible()
        expect(btn("studio@example.test")).to_be_visible()
        assert (
            sum(
                "search=studio" in u
                for _, u, status in requests[start:]
                if status == 200
            )
            == 1
        )

    case("matrix-mailbox-search-reset-paging", search_pagination)

    def poll_recovery():
        go("/mailboxes/2")
        expect(page.get_by_text(re.compile("还没有收到邮件")).first).to_be_visible()
        pattern = "**/api/mailboxes/2/email-summaries"

        def fail(rt):
            rt.fulfill(status=503, content_type="application/json", body="{}")

        page.route(pattern, fail)
        try:
            expect(page.get_by_text("更新中断，5 秒后重试")).to_be_visible(timeout=5000)
            expect(page.get_by_text(re.compile("还没有收到邮件")).first).to_be_visible()
            shot("matrix-inbox-poll-retry")
        finally:
            page.unroute(pattern, fail)
        expect(page.get_by_text("自动更新", exact=True)).to_be_visible(timeout=9000)

    case("matrix-inbox-poll-outage-recovery", poll_recovery)

    def settings_preserve_unsaved():
        go("/settings")
        retention = page.get_by_role("spinbutton")
        expect(retention).to_have_value("10")
        retention.fill("12")
        retention.press("Tab")
        with page.expect_response("**/api/settings"):
            btn("刷新配置").click()
        expect(retention).to_have_value("12")
        btn("保存").click()
        confirm = dialog("保存配置")
        expect(confirm).to_be_visible()
        confirm.get_by_role(
            "button", name=re.compile("取消|Cancel", re.IGNORECASE)
        ).click()
        expect(confirm).not_to_be_visible()
        expect(retention).to_have_value("12")
        page.reload(wait_until="domcontentloaded")
        expect(retention).to_have_value("10")

    case("matrix-settings-draft-refresh-cancel", settings_preserve_unsaved)

    def keyboard_link_to_reader():
        go("/mailboxes")
        await_locator = btn("studio@example.test")
        expect(await_locator).to_be_visible()
        await_locator.focus()
        expect(await_locator).to_be_focused()
        page.keyboard.press("Enter")
        page.wait_for_url("**/mailboxes/1")
        mail = btn("项目审核验证码")
        expect(mail).to_be_visible()
        mail.focus()
        page.keyboard.press("Enter")
        page.wait_for_url("**/emails/1")
        dl = btn("下载 verification.txt")
        expect(dl).to_be_visible()
        dl.focus()
        with page.expect_download() as download:
            page.keyboard.press("Enter")
        assert download.value.suggested_filename == "verification.txt"

    case("matrix-keyboard-mailbox-message-attachment", keyboard_link_to_reader)

    def theme_long_fields_mobile():
        from app.database.session import SessionLocal
        from app.models import Email, Mailbox, Tag

        longlocal = "synthetic" + ("a" * 55)
        longsubject = "合成标题" + ("Z" * 200)
        with SessionLocal() as db:
            longbox = Mailbox(
                local_part=longlocal, email_address=longlocal + "@example.test"
            )
            longbox.tags.append(Tag(name="测试" + ("标" * 57)))
            db.add(longbox)
            db.flush()
            bid = longbox.id
            mail = Email(
                mailbox_id=bid,
                sender="fixture@example.org",
                receiver=longbox.email_address,
                subject=longsubject,
                body_text="x" * 750,
                received_at=datetime.now(UTC),
                is_read=False,
            )
            db.add(mail)
            db.commit()
            mid = mail.id
        try:
            page.set_viewport_size({"width": 320, "height": 568})
            go("/dashboard")
            btn("页面背景").click()
            btn("暗色").click()
            expect(page.locator("html")).to_have_attribute("data-theme", "dark")
            for url, name, content in [
                (f"/mailboxes/{bid}", "long-inbox", longsubject),
                (f"/emails/{mid}", "long-message", longsubject),
                ("/tags", "long-tag", "测试" + ("标" * 57)),
            ]:
                go(url)
                expect(page.get_by_text(content, exact=True).first).to_be_visible()
                dims = page.evaluate(
                    "() => [document.documentElement.scrollWidth, document.querySelector('main').clientWidth, document.querySelector('main').scrollWidth]"
                )
                sizes.append(["compact-dark", name, 320, dims])
                shot("matrix-" + name + "-compact-dark")
                assert dims[0] <= 321 and dims[2] <= dims[1] + 1, (name, dims)
        finally:
            page.set_viewport_size({"width": 1440, "height": 900})
            go("/dashboard")
            btn("页面背景").click()
            btn("跟随系统").click()
            with SessionLocal() as db:
                db.delete(db.get(Email, mid))
                db.delete(db.get(Mailbox, bid))
                db.query(Tag).filter(Tag.name == "测试" + ("标" * 57)).delete()
                db.commit()

    case("matrix-dark-mobile-long-identifiers", theme_long_fields_mobile)

    def login_api_outage():
        anonymous = page.context.browser.new_context(
            viewport={"width": 390, "height": 844}
        )
        from browser_smoke import PASSWORD, USER

        try:
            view = anonymous.new_page()
            base = urlparse(page.url)
            view.goto(f"{base.scheme}://{base.netloc}/login")
            button = view.get_by_role("button", name="登录后台")
            username = view.get_by_placeholder("输入管理员用户名")
            password = view.get_by_placeholder("输入密码")
            button.click()
            expect(view.get_by_role("alert")).to_have_text("请输入用户名和密码")

            def fail(rt):
                rt.fulfill(status=503, content_type="application/json", body="{}")

            view.route("**/api/login", fail)
            username.fill(USER)
            password.fill(PASSWORD)
            password.press("Enter")
            expect(view.get_by_role("alert")).to_contain_text("登录服务暂不可用")
            expect(password).to_have_value("")
            view.unroute("**/api/login", fail)
            password.fill(PASSWORD)
            password.press("Enter")
            view.wait_for_url("**/dashboard")
            expect(view.get_by_role("heading", name="运行概览")).to_be_visible()
        finally:
            anonymous.close()

    case("matrix-login-empty-outage-and-recovery", login_api_outage)

    def attachment_error_then_retry():
        go("/emails/1")
        download_btn = btn("下载 verification.txt")
        expect(download_btn).to_be_enabled()
        pattern = "**/api/attachments/*/download"

        def fail(rt):
            rt.fulfill(status=503, content_type="application/json", body="{}")

        page.route(pattern, fail)
        try:
            download_btn.click()
            expect(page.get_by_text("附件下载失败", exact=True)).to_be_visible()
            expect(download_btn).to_be_enabled()
        finally:
            page.unroute(pattern, fail)
        from browser_smoke import FIXTURE

        with page.expect_download() as download:
            download_btn.click()
        assert (
            download.value.suggested_filename == "verification.txt"
            and download.value.path().read_bytes() == FIXTURE
        )

    case("matrix-attachment-error-retry", attachment_error_then_retry)

    def import_validation_mobile():
        page.set_viewport_size({"width": 390, "height": 844})
        try:
            go("/mailboxes")
            btn("更多邮箱操作").click()
            page.get_by_role("menuitem", name="上传用户名 JSON").click()
            dlg = dialog("上传用户名 JSON")
            expect(dlg).to_be_visible()
            picker = dlg.locator("input[type=file]")
            for payload, feedback in [
                (
                    {"name": "wrong.txt", "mimeType": "text/plain", "buffer": b"{}"},
                    "请选择 .json 文件",
                ),
                (
                    {
                        "name": "oversized.json",
                        "mimeType": "application/json",
                        "buffer": b"x" * (1024 * 1024 + 1),
                    },
                    "文件不能超过 1 MiB",
                ),
                (
                    {
                        "name": "bad-utf8.json",
                        "mimeType": "application/json",
                        "buffer": b'{"usernames":["\xff"]}',
                    },
                    "JSON 解析失败",
                ),
            ]:
                picker.set_input_files(payload)
                expect(dlg.get_by_text(re.compile(re.escape(feedback)))).to_be_visible()
                expect(btn("开始导入", dlg)).to_be_disabled()
            with page.expect_download() as sample:
                btn("下载示例 JSON 文件", dlg).click()
            assert sample.value.suggested_filename.endswith(".json")
            assert b'"usernames"' in sample.value.path().read_bytes()
            shot("matrix-narrow-import-invalid")
        finally:
            page.set_viewport_size({"width": 1440, "height": 900})

    case("matrix-import-boundaries-and-example-mobile", import_validation_mobile)

    def two_tag_modes():
        from app.database.session import SessionLocal
        from app.models import Mailbox, Tag

        with SessionLocal() as db:
            a = db.get(Mailbox, 1)
            b = db.get(Mailbox, 2)
            tag = Tag(name="复核")
            a.tags.append(tag)
            b.tags.append(tag)
            db.commit()
            tid = tag.id
        try:
            go("/mailboxes")
            btn("筛选标签").click()
            btn("项目").click()
            btn("复核").click()
            expect(page.get_by_text("共 2 个邮箱", exact=True)).to_be_visible()
            page.get_by_text("全部标签", exact=True).click()
            expect(page.get_by_text("共 1 个邮箱", exact=True)).to_be_visible()
            expect(btn("studio@example.test")).to_be_visible()
            expect(btn("qateam00@example.test")).to_have_count(0)
        finally:
            with SessionLocal() as db:
                db.delete(db.get(Tag, tid))
                db.commit()

    case("matrix-tag-combination-any-all", two_tag_modes)

    def compose_missing_key():
        from browser_smoke import PASSWORD, USER

        isolated = page.context.browser.new_context(
            viewport={"width": 390, "height": 844}
        )
        try:
            p = isolated.new_page()
            base = urlparse(page.url)
            origin = f"{base.scheme}://{base.netloc}"
            p.goto(origin + "/login")
            p.get_by_placeholder("输入管理员用户名").fill(USER)
            p.get_by_placeholder("输入密码").fill(PASSWORD)
            p.get_by_role("button", name="登录后台").click()
            p.wait_for_url("**/dashboard")
            p.goto(origin + "/outbound/new?sender=1")

            def button(name):
                return p.get_by_role("button", name=name, exact=True)

            button("提交发送").press("Enter")
            expect(p.get_by_label("收件人", exact=True)).to_be_focused()
            expect(p.get_by_label("收件人", exact=True)).to_have_attribute(
                "aria-invalid", "true"
            )
            for label, value in [
                ("收件人", "fixture@example.org"),
                ("主题", "合成主题，仅用于回归"),
                ("纯文本正文", "这是合成正文，不应进入浏览器存储。"),
            ]:
                p.get_by_label(label, exact=True).fill(value)
            posts = []

            def drop(rt):
                if rt.request.method != "POST":
                    return rt.continue_()
                posts.append(rt.request.post_data_json["idempotency_key"])
                rt.abort("failed")

            p.route("**/api/outbound-emails", drop)
            button("提交发送").click()
            expect(button("确认原任务")).to_be_visible()
            storage = p.evaluate("() => ({...sessionStorage})")
            assert storage.get("email_pending_submission") == posts[0]
            assert not any(
                x in str(storage)
                for x in ("fixture@example.org", "合成主题", "这是合成正文")
            )
            p.reload(wait_until="domcontentloaded")
            expect(p.get_by_role("heading", name="先确认上一次提交")).to_be_visible()
            expect(
                p.get_by_text(re.compile("暂未查到原任务，不代表没有提交成功"))
            ).to_be_visible()
            expect(button("提交发送")).to_have_count(0)
            button("开始新任务").click()
            prompt = p.get_by_role("dialog", name="开始另一封邮件？")
            expect(prompt.get_by_text(re.compile("可能重复投递"))).to_be_visible()
            button("返回检查").click()
            expect(prompt).not_to_be_visible()
            expect(button("查询原任务")).to_be_visible()
            assert len(posts) == 1
        finally:
            isolated.close()

    case("matrix-compose-missing-lookup-safe-draft-and-focus", compose_missing_key)

    def relay_warning():
        from uuid import uuid4

        from app.database.session import SessionLocal
        from app.models import OutboundEmail
        from app.services.outbound_service import RELAY_RESULT_UNKNOWN

        title = "合成中继：结果未确认"
        with SessionLocal() as db:
            row = OutboundEmail(
                sender_mailbox_id=1,
                sender="studio@example.test",
                recipient="fixture@example.org",
                subject=title,
                body_text="合成，不真实投递",
                status="failed",
                attempt_count=2,
                message_id=uuid4().hex + "@example.test",
                idempotency_key=str(uuid4()),
                last_error=RELAY_RESULT_UNKNOWN,
            )
            db.add(row)
            db.commit()
            oid = row.id
        page.set_viewport_size({"width": 390, "height": 844})
        try:
            go("/outbound")
            target = page.locator("article.outbound-row").filter(has_text=title)
            expect(target.get_by_text("中继接收未确认", exact=True)).to_be_visible()
            expect(target.get_by_text("发送失败", exact=True)).to_have_count(0)
            btn("详情", target).press("Enter")
            detail = dialog("发送详情")
            expect(
                detail.get_by_text(re.compile("中继可能已接收，系统不会自动重试"))
            ).to_be_visible()
            shot("matrix-mobile-relay-uncertain-detail")
            btn("关闭", detail).click()
            expect(detail).not_to_be_visible()
            btn("重试", target).press("Enter")
            confirm = dialog("核实接收结果后再发送")
            expect(confirm.get_by_text(re.compile("可能产生重复邮件"))).to_be_visible()
            shot("matrix-mobile-relay-uncertain-retry")
            btn("取消", confirm).click()
            expect(confirm).not_to_be_visible()
            assert not any(
                m == "POST" and u.endswith(f"/{oid}/retry") for m, u, _ in requests
            )
            with SessionLocal() as db:
                row = db.get(OutboundEmail, oid)
                assert row.status == "failed" and row.attempt_count == 2
        finally:
            page.set_viewport_size({"width": 1440, "height": 900})
            with SessionLocal() as db:
                db.delete(db.get(OutboundEmail, oid))
                db.commit()

    case("matrix-relay-unconfirmed-distinct-and-confirmation", relay_warning)
