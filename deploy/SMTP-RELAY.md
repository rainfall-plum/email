# 给 Email 应用接入有认证 SMTP 中继

建议在直连收件服务器的出站 TCP 25 不通时启用。此设置只影响 Email 应用的发件 Worker；不改宿主机 Postfix 收件、其他服务或既有 Postfix 队列。应用不应把已经交给 Postfix 的旧信重新提交给中继。

## 设置

先在供应商确认发件域或实际发件地址已获准使用；应用仍使用邮件记录的原始 `From` 和 SMTP 信封发件地址，不自动改写成登录账号。按照供应商要求完成域名验证及发件 DNS 设置，并分配仅供发件的凭据。

在服务器上受限的应用环境文件中填入本应用的设置（生产 Compose 使用 `/etc/email-platform/app.env`）：

```dotenv
EMAIL_SMTP_MODE=relay
EMAIL_SMTP_HOST=smtp.example.test
EMAIL_SMTP_PORT=587
EMAIL_SMTP_TLS=starttls
EMAIL_SMTP_USERNAME=REPLACE_WITH_SMTP_USERNAME
EMAIL_SMTP_PASSWORD=REPLACE_WITH_SMTP_CREDENTIAL
```

- 主机、端口和 TLS 模式使用供应商实际给定的值。通常 587 配 `starttls`，465 配 `implicit`；不要把另一方的端口套用到供应商给出的协议上。
- 认证只在经过证书和主机名验证的 TLS 会话内进行。缺少任何参数或 TLS 失败都不会退回明文或本机 Postfix。
- 环境文件由部署人员通过私密渠道填写，权限保持 `0600`。不把中继凭据发到聊天、放进 Git、镜像、浏览器或命令行参数，也不要将可能含明文凭据的完整 Compose 配置或容器环境输出分享给他人。
- 未开启 `relay` 的安装沿用应用与同一网络命名空间内 Postfix 的本地交接语义。普通容器的 `127.0.0.1` 不是宿主机地址。

## 安全切换与验收

1. 在独立测试数据库、临时端口和仅限本应用的数据目录下，确认配置加载及中继 TLS/认证。开始时让后台 Worker 保持关闭。
2. 创建一封有明确收件人授权的测试信；记录应用状态、中继响应、Message-ID，最后检查收件箱。只有最后一步确认用户收到；应用状态「发信服务已接收」只代表 SMTP 接收端接受了 DATA。
3. 切换前确认实际发件队列，尤其是已暂缓或投递结果不明确的旧任务；不要为了切换自动重置任务或手动冲刷 Postfix 队列。启用时只更新 Email 自己的服务，不重启收件 Postfix 或无关服务。
4. Docker 的环境文件修改需重新创建 Email API 容器才能读取；仅 restart 不会加载新环境。生产 Compose 将 Worker 开关作为外层插值，若要暂停发件，应在与实际部署一致的 Compose 启动配置中明确设为 `false`，不能只写在 API 容器的 env_file 内并假设会覆盖。
5. 出现问题先保持 Worker 关闭，保留既有数据和队列，以可审阅方式恢复上一配置。Legacy 本机路线数值没有改变；不要在尚不通的部署上默默切回。切回本机模式前必须人工核对遗留的 `sending` 任务，旧版的本机模式可能在启动时重试这些任务。

不要把这个切换当成重新发送原测试信的授权。
