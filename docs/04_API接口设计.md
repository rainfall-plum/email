# API接口设计

## 登录

POST /api/login

## 邮箱

GET /api/mailboxes

POST /api/mailboxes

POST /api/mailboxes/batch

PUT /api/mailboxes/{id}

DELETE /api/mailboxes/{id}

## 标签

GET /api/tags

POST /api/tags

PUT /api/tags/{id}

DELETE /api/tags/{id}

## 邮件

- `GET /api/mailboxes/{id}/email-summaries`：收件箱列表及轮询使用。返回按接收时间、ID 倒序排列的数组，只包含 `id`、`mailbox_id`、`sender`、`subject`、`verification_code`、`is_read` 和 `received_at`；不读取正文、附件或改变已读状态。空邮箱返回 `[]`，邮箱不存在返回 404。
- `GET /api/mailboxes/{id}/emails`：保留旧接口，仍返回完整邮件列表，包含正文和附件元数据。
- `GET /api/emails/{id}`：打开单封邮件详情，包含正文和附件元数据，并将未读邮件标为已读。

以上接口均要求有效的管理员会话。

## 附件

GET /api/attachments/{id}/download
