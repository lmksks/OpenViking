# OpenViking 部署说明：release/0.4.13-fixed 分支

> 完整部署分支。含官方 v0.4.13+ 最新 main 全部内容，叠加服务端修复、客户端 Windows 支持与生产运维文档。

## 1. 分支内容

| 内容 | 说明 |
|---|---|
| 服务端 | 官方最新 main（v0.4.13+79 commits） |
| 服务端修复 | `str_to_uint64` xxh64 encode 修复（写删正常）、bot Windows 路径补丁、`xxhash<4` pin |
| 客户端 | ZCode 记忆插件 Windows（Git Bash）支持 |
| 生产文档 | `docs/PROD_FIX_20260814_str_to_uint64.md`、`docs/TROUBLESHOOT_20260814_delete_hash_error.md`、`docs/PROD_FIX_20260815_bot_lock_win_path.md` |
| 部署脚本 | `scripts/apply_patches.py`（Windows 热修复部署用） |

## 2. 拉取源码

```bash
git clone --branch release/0.4.13-fixed https://github.com/lmksks/OpenViking.git /d/openviking-deploy
```

> 该分支本身就是完整源码，无需再叠加 main 或其他分支。

## 3. 服务端部署（Docker，与生产一致）

仓库自带 `docker-compose.yml`，使用官方镜像 `ghcr.io/volcengine/openviking:latest`（0.4.13），服务端口 1933（Caddy 1934 反代），数据卷 `~/.openviking:/app/.openviking`。

```bash
cd /d/openviking-deploy
docker compose up -d
```

**重要**：官方 `latest` 镜像**不含** str_to_uint64 修复。两种处理方式：

- **方式 A（推荐，持久）**：在 `docker-compose.yml` 的 openviking 服务 `volumes` 追加挂载，用本分支的修复文件覆盖容器内文件：
  ```yaml
  volumes:
    - ~/.openviking:/app/.openviking
    - ./openviking/storage/vectordb/utils/str_to_uint64.py:/app/.venv/lib/python3.12/site-packages/openviking/storage/vectordb/utils/str_to_uint64.py:ro
  ```
  > 容器内实际包路径以 `docker exec openviking python -c "import openviking.storage.vectordb.utils.str_to_uint64 as m; print(m.__file__)"` 输出为准。

- **方式 B（源码部署）**：直接用本分支代码 `pip install -e .` 部署，修复天然包含，无需挂载。

## 4. 客户端（ZCode 记忆插件）

客户端改动在 `examples/zcode-memory-plugin/`，含 Windows（Git Bash）安装支持。部署/安装方式见该插件 `README.md` / `README_CN.md` 的 "Windows (Git Bash)" 小节。

## 5. 验证

```bash
# 服务健康
curl http://<server>:1933/health   # 期望 {"status":"ok",...}

# 修复生效（写一条记忆后）
curl http://<server>:1933/api/v1/debug/vector/count   # 向量数增加
# 删除应正常（不报 INTERNAL / encoded before hashing）
ov rm <某已存在文件> --timeout 60
```

## 6. 与上游同步

- `main` 分支保持官方纯净镜像，用于跟踪上游：`git fetch upstream && git merge upstream/main`。
- `release/0.4.13-fixed` 是固定部署快照，如需升级到更新的上游版本，重新基于新 main 合并即可。
