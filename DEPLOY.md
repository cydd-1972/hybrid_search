# Hybrid Memory Search — 部署说明

## 交付内容

| 文件 | 作用 |
|------|------|
| `hybrid-memory-1.0.0.tar` | 预构建镜像 |
| `docker-compose.yml` | 启动配置 |
| `.env.example` | 环境变量模板（无真实密钥） |
| `.env` | 实际配置（可由 `.env.example` 复制填写；若已单独提供则可直接用） |
| `DEPLOY.md` | 本文档 |

## 配置 `.env`

`docker compose` 启动时会自动读取**同目录**下的 `.env`。仓库只提供模板 `.env.example`（不含真实密钥），部署时请自行生成 `.env`：

```bash
cp .env.example .env
# 再用编辑器填写下表中的必填项
```

### 必填项（add / search 依赖）

| 变量 | 含义 | 示例 / 说明 |
|------|------|-------------|
| `OPENAI_EMBEDDING_API_KEY` | Embedding 服务 API Key | 必填；填你的真实密钥，勿提交到 Git |
| `OPENAI_EMBEDDING_API_BASE` | Embedding API 根地址 | 默认 `https://api.siliconflow.cn/v1`；换成自有兼容 OpenAI 的 endpoint 亦可 |
| `OPENAI_EMBEDDING_MODEL` | Embedding 模型名 | 默认 `BAAI/bge-m3`；须与 Key 对应服务商支持的模型一致 |
| `OPENAI_EMBEDDING_DIMENSIONS` | 向量维度 | 默认 `1024`；须与所选模型输出维度一致 |

### 常用可选项

| 变量 | 含义 | 默认值 | 说明 |
|------|------|--------|------|
| `PORT` | 主机映射端口 | `8000` | 访问地址为 `http://<主机>:<PORT>` |
| `HYBRID_ALPHA` | BM25 / 向量融合权重 | `0.5` | `score = α * bm25_norm + (1-α) * dense_norm`；`α` 越大越偏关键词 |
| `MEMORY_STORE_DIR` | 记忆落盘目录 | `store` | Compose 启动时会覆盖为容器内 `/app/store`，一般无需改 |

### 可选（当前 add / search 不依赖）

以下仅在后续接「生成答案 / Chat」时需要，模板中默认注释掉：

| 变量 | 含义 |
|------|------|
| `OPENAI_API_BASE` | Chat LLM API 根地址 |
| `OPENAI_API_KEY` | Chat LLM API Key |
| `OPENAI_MODEL` | Chat 模型名 |

### 注意

- **不需要** PostgreSQL / Redis 等外部数据库；`.env` 模板中也无数据库相关项。
- 主机须能访问 `OPENAI_EMBEDDING_API_BASE`（网络 / 代理 / 防火墙放行）。
- **不要**把填好密钥的 `.env` 提交到 Git；已通过 `.gitignore` 忽略。
- 更换 Embedding 模型或维度后，建议清空 `./store` 再重新导入，避免旧向量维度不一致。

## 目录与数据集放置

建议在部署目录保持如下结构：

```text
<部署目录>/
  hybrid-memory-1.0.0.tar
  docker-compose.yml
  .env.example
  .env
  DEPLOY.md
  data/                          ← 测试数据集放这里（主机路径）
    locomo_refined.json          ← 示例：LoCoMo
    longmemeval_refined.json     ← 示例：LongMemEval
  store/                         ← 写入后的记忆（自动生成，勿手改）
```

两种导入方式对应位置：

1. **上传导入** `/v1/add/upload`：数据集可在本机任意路径；curl 的 `-F file=@...` 填该本机路径即可，不必先放进 `data/`。
2. **挂载导入** `/v1/add/dataset`：必须先把文件放到部署目录的 **`data/`** 下，接口里写容器路径，例如 `/app/data/locomo_refined.json`。

## 环境要求

- 已安装 [Docker Desktop](https://docs.docker.com/get-docker/)（或 Docker Engine）与 Compose v2
- 主机可访问 `.env` 中配置的 Embedding API
- **不需要** PostgreSQL / Redis 等外部数据库

## 启动步骤

1. 将交付文件放到同一目录；按上文配置好 `.env`；按需创建 `data/` 并放入测试 JSON  
2. 启动 Docker  
3. 执行：

```bash
cd <部署目录>
cp .env.example .env          # 若尚无 .env
# 编辑 .env，填入 OPENAI_EMBEDDING_API_KEY 等

docker load -i hybrid-memory-1.0.0.tar
docker compose up -d
docker compose ps
curl http://127.0.0.1:8000/health
# 期望: {"status":"ok"}
```

- API：`http://127.0.0.1:8000` 或 `http://<主机IP>:8000`
- 交互文档：`http://127.0.0.1:8000/docs`

修改端口：编辑 `.env` 中 `PORT`，再执行 `docker compose up -d`。

```bash
docker compose logs -f      # 日志
docker compose restart      # 重启
docker compose down         # 停止（不删除 ./store）
```

## 接口说明

### 1. 健康检查

```bash
curl http://127.0.0.1:8000/health
```

### 2. 写入单条记忆 — `POST /v1/upsert`

适用于自定义文本，或已切好的单段 session。

```bash
curl -X POST http://127.0.0.1:8000/v1/upsert \
  -H "Content-Type: application/json" \
  -d '{
    "id": "demo:session_1",
    "bucket_id": "demo",
    "text": "[Session 1 | Unknown]\nUser: hello\nAssistant: hi",
    "metadata": {"session_index": 1},
    "embed": true,
    "skip_if_exists": true
  }'
```

### 3. 批量导入数据集（推荐）— `POST /v1/add/upload`

将 LoCoMo / LongMemEval 等 JSON 或 JSONL **从本机上传到服务**，自动按 session 切分、写入 `./store` 并做 embedding。  
数据集放在本机任意位置均可；若已按上文放到 `data/`，路径可写成相对路径。

```bash
# 数据集在部署目录 data/ 下时
curl -X POST "http://127.0.0.1:8000/v1/add/upload?embed=true" \
  -F "file=@./data/locomo_refined.json"

curl -X POST "http://127.0.0.1:8000/v1/add/upload?embed=true" \
  -F "file=@./data/longmemeval_refined.json"

# 或使用本机绝对路径
# -F "file=@/home/user/datasets/locomo_refined.json"
```

可选查询参数：`embed=true|false`、`skip_if_exists=true|false`、`bucket_id=...`（多样本时一般不设，由数据内 `sample_id` 自动分桶）。

### 4. 混合检索 — `POST /v1/search`

在同一 `bucket_id` 内做 BM25 + dense 融合检索，返回 top-k 原文。

```bash
curl -X POST http://127.0.0.1:8000/v1/search \
  -H "Content-Type: application/json" \
  -d '{
    "bucket_id": "conv-26",
    "query": "When did Caroline go to the LGBTQ support group?",
    "top_k": 5,
    "alpha": 0.5
  }'
```

`hits` 按融合分排序，含 `text` 与分数。`bucket_id` 可用 `/v1/buckets` 查看。

### 5. 列出记忆桶 — `GET /v1/buckets`

```bash
curl http://127.0.0.1:8000/v1/buckets
```

### 6. 从已挂载目录导入（可选）— `POST /v1/add/dataset`

与上传接口解析逻辑相同，但不经 HTTP 传文件，而是读取容器内已挂载的文件。

前置条件：测试集已放在部署目录 **`data/`**（见上文「目录与数据集放置」）。

路径对应关系示例：

| 主机路径 | 接口中的 `data_path` |
|----------|----------------------|
| `<部署目录>/data/locomo_refined.json` | `/app/data/locomo_refined.json` |
| `<部署目录>/data/longmemeval_refined.json` | `/app/data/longmemeval_refined.json` |

```bash
curl -X POST http://127.0.0.1:8000/v1/add/dataset \
  -H "Content-Type: application/json" \
  -d '{
    "data_path": "/app/data/locomo_refined.json",
    "embed": true
  }'
```

一般情况优先用第 3 节 `/v1/add/upload`。

## 数据持久化

记忆保存在主机 `./store`：

- `docker compose down` / 重启后数据仍在
- 删除 `./store` 后才会清空

