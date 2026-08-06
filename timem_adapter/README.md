# TiMem Leaderboard Adapter

将评测平台（Leaderboard）的 Add / Search 协议转换为 TiMem Cloud 公开 API。

## 评测平台注册 URL

默认映射端口 `8001`（容器内仍为 8000）：

| 接口 | URL |
|------|-----|
| Add | `http://<公网主机>:8001/v1/add` |
| Search | `http://<公网主机>:8001/v1/search` |
| Health | `http://<公网主机>:8001/health` |

本机已验证可用：`http://127.0.0.1:8001`。局域网示例：`http://192.168.x.x:8001`。  
若评测平台需要公网 HTTPS，请把该端口反代/隧道到公网（Cloudflare Tunnel、FRP、云主机等），并保证进程持续运行。

## 协议映射

### Add `POST /v1/add`

Leaderboard 请求 → TiMem `POST /api/v1/memory/batch`：

- `user_id` / `session_id` 原样传入 TiMem
- `messages` 拼成一条 `content`
- `character_id` 使用环境变量 `TIMEM_CHARACTER_ID`（**建议 `default`**；TiMem 云端常会将非 default 值归一成 default，搜索需与之一致）
- 同步写入成功后返回 Leaderboard 成功体（`success/request_id/user_id/session_id`）

### Search `POST /v1/search`

Leaderboard 请求 → TiMem `POST /api/v1/memory/search`：

- `query` → `query_text`（若有 `options` 会追加）
- `top_k` → `size`
- 将 `memories[].memory/metadata.score/created_at` 映射为 `{ data: [{ id, content, score, created_at }] }`

## 启动

```bash
cd timem_adapter
cp .env.example .env
# 编辑 .env，填入 TIMEM_API_KEY

docker compose up -d --build
curl http://127.0.0.1:8001/health
```

若本机访问 `api.timem.cloud` 需要 HTTP 代理，在 `.env` 设置：

```env
HTTP_PROXY=http://host.docker.internal:26001
```

## 导出镜像（可选）

```bash
docker build -t timem-adapter:1.0.0 .
docker save -o timem-adapter-1.0.0.tar timem-adapter:1.0.0
```
