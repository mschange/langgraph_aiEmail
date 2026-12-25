# 邮件智能回复

从 163 邮箱拉取来信，用 DeepSeek 识别意图并生成回复草稿。草稿必须在审核台由人确认后才会通过 SMTP 发出。没有审核通过的记录，不会调用发信。

## 本地启动

先准备 MySQL 8，并能连上 `127.0.0.1:3306`。表由应用启动时自动创建。

```bash
mysql -uroot -p -e "CREATE DATABASE IF NOT EXISTS email_ai DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;"
```

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

编辑 `backend/.env`，填上 MySQL 密码、163 的 IMAP/SMTP 授权码和 `DEEPSEEK_API_KEY`。授权码不是邮箱登录密码。

```bash
uvicorn app.main:app --reload --port 8000
```

进程环境变量会盖掉 `.env`。如果 shell 里导出过同名变量，可以先去掉再启动：

```bash
env -u DEEPSEEK_API_KEY uvicorn app.main:app --reload --port 8000
```

另开一个终端：

```bash
cd frontend
npm install
npm run dev
```

打开 http://localhost:3000 。前端把 `/api` 代理到 `127.0.0.1:8000`。

三条业务入口：

- 邮件列表：同步未读邮件，对待处理的信点「处理」，对已拒绝的信点「重新处理」
- 审核工作台：通过并发送，或拒绝。改过正文后按钮会变成「修改后通过并发送」
- 系统配置：只读，用来确认环境变量有没有读进来。邮箱只显示服务器和账号，API Key 只显示已配置或未配置

首次点「通过并发送」之前，建议把 `SMTP_REPLY_OVERRIDE` 设成自己的另一个邮箱。留空时回信会真实投递到原发件人。

整套服务也可以：

```bash
cp backend/.env.example backend/.env
docker compose up --build
```

容器里的数据库主机是 `mysql`，前端代理指向 `http://backend:8000`。这两项会覆盖本机开发用的地址。Compose 里的 MySQL root 密码与 `.env.example` 的占位密码一致；改了数据库密码就要两边一起改。

## 状态

`pending` 处理中进入 `processing`，成功后是 `draft_ready`。审核通过并发送后是 `sent`。拒绝必须写成 `rejected`，否则这封邮件既不在待审核里，列表上也没有重跑入口。已拒绝的记录可以重新打开回 `draft_ready`，这一步不调用模型。

文档搜索和 BUG 跟踪走 `backend/app/agent/agents/context_agent.py`。这个节点按意图拼一段上下文；要换真实检索，只改这里。

## 样式

Less 使用 4.2.0。4.x 发布线上没有 4.9 这个版本，其余前端版本与说明一致：React 18.3、TypeScript 5.5、Vite 5.4、Ant Design 5.20、axios 1.7。
