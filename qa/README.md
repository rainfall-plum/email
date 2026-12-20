# 浏览器端到端回归

这个脚本在本机随机端口运行真正的 FastAPI 应用，并用同源静态文件路由加载 `frontend/dist`。它不使用运行中的服务或已有账号。每次创建独立的临时 SQLite、附件、日志和合成管理员，关闭出站 worker。邮件状态是合成场景；浏览器创建的任务只入本地队列，不投递。脚本结束后清理临时库。请勿指向生产服务。

## 运行

1. Python 3.11+ 环境安装 `pip install -r backend/requirements.txt playwright`，然后 `python -m playwright install chromium`；也可用已安装的 Chromium。
2. 在 `frontend/` 执行 `npm ci && npm run build`。
3. 仓库根目录执行：

   ```sh
   python qa/browser_smoke.py --out /tmp/mail-ui-check
   # 也能指定浏览器二进制，只复测一项：
   python qa/browser_smoke.py --chromium /usr/bin/chromium --only utc-to-local-received-time --out /tmp/mail-time-check
   ```

## 覆盖和产物

- 身份：匿名路由、登录错误与成功、认证服务中断后原地重试、改密后重新登录、退出与跨标签页联动。
- 收件：邮箱列表搜索、标签过滤、分页、创建与删除、入件轮询、详情已读、附件逐字节下载、UTC 到本地显示。
- 发件：必填校验、本地入队、状态过滤、重试与上限、已写入数据库但首个 HTTP 响应丢失后使用同一提交标识确认。
- 管理：标签增删改与分配、用户名 JSON 导入、批量生成、配置保存、四种主题、等待密码核验时的关闭与故障反馈。
- 视口：1440×900、390×844 的页面截图，以及 320×568 五个页面和导入弹窗的布局断言。手机尺寸用 Chromium 模拟，不代表真机、Safari 或屏幕阅读器验收。

运行结果在指定目录：各页面与弹窗的独立 PNG、包含检查结果/实际 API 响应码/视口测量/未捕获页面异常的 `evidence.json`。脚本不写入认证值或密码。未通过的检查会生成 `FAIL-*.png` 并返回非零状态。回归动作会修改合成测试数据，运行期间无需人工操作。
