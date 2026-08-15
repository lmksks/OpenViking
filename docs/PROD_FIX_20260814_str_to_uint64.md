# OpenViking 生产变更文档：修复 str_to_uint64 字符串哈希报错

| 项目 | 内容 |
|---|---|
| 文档编号 | OV-PROD-20260814-01 |
| 变更日期 | 2026-08-14 |
| 涉及系统 | OpenViking 记忆服务（172.18.60.72:1933，version 0.4.13） |
| 变更类型 | Bug 修复（代码补丁） |
| 严重程度 | 高（写入静默失败，记忆数据无法落库） |
| 影响面 | 所有依赖记忆写入的 Agent 插件（ZCode 记忆插件等） |
| 建议窗口 | 低峰期执行；变更为一次性补丁，重启后即恢复 |

---

## 1. 问题描述

服务日志持续出现以下两类异常（时间 2026-08-14 16:36 前后）：

```
ERROR - Error reading existing record before partial update: Strings must be encoded before hashing
WARNING - [request_id=...] Aggregation results not available: extra_json is empty
```

**实际影响**：每次写入 embedding 时，服务先读旧记录（partial update 语义）→ 读记录时抛 `TypeError: Strings must be encoded before hashing` → 该写入被捕获后返回空 id → **写入静默失败，记忆数据无法写入向量库**。`extra_json is empty` 是写入失败的下游症状（集合为空 → count/聚合统计不到数据）。

---

## 2. 根因分析

### 2.1 调用链

```
写入 embedding
  └─ collection_schemas.py  强制 partial_update=True（v0.4.13 及上游均如此）
      └─ viking_vector_index_backend.upsert()
          └─ get([id]) 读旧记录
              └─ 本地后端 local_collection.fetch_data()
                  └─ str_to_uint64(str(key))     ← 主键 id 为字符串型
                      └─ xxhash.xxh64(input_string)   ← BUG：传了裸字符串
```

### 2.2 缺陷定位

文件：`openviking/storage/vectordb/utils/str_to_uint64.py` 第 10 行

```python
# 缺陷版本（v0.4.13 及上游最新 HEAD 均如此）
return xxhash.xxh64(input_string).intdigest()

# 修复版本（仅需一行）
return xxhash.xxh64(input_string.encode("utf-8")).intdigest()
```

`python-xxhash` 与 `hashlib` 行为一致：对未编码字符串调用会抛 `TypeError: Strings must be encoded before hashing`。已在本机复现，异常消息与生产日志完全一致。

### 2.3 关键事实

- **该缺陷为上游代码自带**：已比对 v0.4.13 tag 与最新 HEAD，均未修复。**升级服务版本无法解决**，必须手动打补丁。
- 本机开发副本 `~/.openviking/openviking-repo` 内该文件**已是修复版**（含 `.encode("utf-8")`），可作为补丁来源直接拷贝。

---

## 3. 变更内容

| 文件 | 变更 |
|---|---|
| `openviking/storage/vectordb/utils/str_to_uint64.py` | 第 10 行 `xxh64(input_string)` → `xxh64(input_string.encode("utf-8"))` |

无其它文件变更，无配置变更，无数据结构变更。

---

## 4. 实施步骤

> 在**服务器**（172.18.60.72）上执行。执行前先备份原文件。

### 4.1 诊断（确认部署方式）

```bash
# 是否 Docker 部署
docker ps | grep -i openviking

# Docker：打印容器内实际运行的代码文件路径
docker exec openviking python -c "import openviking.storage.vectordb.utils.str_to_uint64 as m; print(m.__file__)"

# 源码部署：本机打印文件路径
python -c "import openviking.storage.vectordb.utils.str_to_uint64 as m; print(m.__file__)"
```

确认目标文件内容为缺陷版本：

```bash
grep "xxh64" <上一步打印出的路径>
```

预期输出：`xxhash.xxh64(input_string).intdigest()`（无 `.encode`）。

### 4.2 备份原文件

```bash
cp <目标路径>/str_to_uint64.py <目标路径>/str_to_uint64.py.bak.$(date +%Y%m%d%H%M%S)
```

### 4.3 应用补丁

**源码部署**（改文件后重启进程）：

```bash
sed -i 's/xxhash.xxh64(input_string)/xxhash.xxh64(input_string.encode("utf-8"))/' <目标路径>/str_to_uint64.py
```

**Docker 部署**——快速生效（容器重建后丢失）：

```bash
docker exec -u root openviking sh -c 'sed -i "s/xxhash.xxh64(input_string)/xxhash.xxh64(input_string.encode(\"utf-8\"))/" <容器内路径>/str_to_uint64.py'
docker restart openviking
```

**Docker 部署**——持久化（推荐，容器重建不丢）：

1. 在服务器建补丁目录并放入修复版文件：

```bash
mkdir -p ~/ov-fix/openviking/storage/vectordb/utils
```

2. 将下列完整内容保存为 `~/ov-fix/openviking/storage/vectordb/utils/str_to_uint64.py`：

```python
# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
import xxhash


def str_to_uint64(input_string: str) -> int:
    """
    Generate a 64-bit unsigned integer hash from a string using xxHash.
    """
    return xxhash.xxh64(input_string.encode("utf-8")).intdigest()
```

3. 在 `docker-compose.yml` 的 openviking 服务 `volumes` 段追加挂载（容器内真实包路径以 4.1 诊断输出为准，注意替换）：

```yaml
    volumes:
      - ~/.openviking:/app/.openviking
      - ~/ov-fix/openviking/storage/vectordb/utils/str_to_uint64.py:/app/.venv/lib/python3.12/site-packages/openviking/storage/vectordb/utils/str_to_uint64.py:ro
```

4. 重建容器：

```bash
docker compose up -d
```

> 说明：官方镜像代码位于容器内（如 `/app/.venv/lib/python3.12/site-packages/openviking/...`），路径以 4.1 步 `docker exec ... print(m.__file__)` 实际输出为准。

### 4.4 重启服务

- 源码部署：重启 openviking 进程（`systemctl restart openviking` 或按原启动方式）。
- Docker：`docker restart openviking`（快速方案）或 `docker compose up -d`（持久化方案）。

---

## 5. 验证方案

### 5.1 日志验证

触发一次真实写入（让记忆插件记录一条内容），然后检查日志：

```bash
# Docker
docker logs openviking --since 10m | grep -E "encoded before hashing|partial update"

# 源码：grep 服务日志文件
grep -E "encoded before hashing|partial update" <服务日志路径>
```

**通过标准**：不再出现 `Error reading existing record before partial update: Strings must be encoded before hashing`。

### 5.2 数据落库验证

- 写入后查询记忆/资源列表，能看到刚写入的内容（修复前为空）。
- `extra_json is empty` 警告可接受：该条本身低危，集合有数据后 count 统计恢复正常；若仍偶发，不影响使用。

### 5.3 回归确认

- 确认服务健康：`curl http://172.18.60.72:1933/health` 返回 `"status":"ok"`。

---

## 6. 回滚方案

若补丁后出现异常：

```bash
# 恢复备份
cp <目标路径>/str_to_uint64.py.bak.<时间戳> <目标路径>/str_to_uint64.py

# Docker 持久化方案：移除 docker-compose.yml 中的挂载行后重建
docker compose up -d

# 重启服务
docker restart openviking    # 或按源码部署方式重启
```

---

## 7. 注意事项与后续

1. **升级版本无法解决**：上游 v0.4.13 与最新 HEAD 均未修复此函数；建议同时向 volcengine/OpenViking 提交 issue/PR，跟踪上游修复后可移除本补丁。
2. **同类隐患（不影响当前环境）**：`openviking/storage/vectordb/collection/qdrant_collection.py` 第 98 行 `xxhash.xxh64_intdigest(str(term))` 同样将裸字符串传给 xxhash，仅在 Qdrant 后端 + 稀疏向量场景触发，当前服务使用 local/cuVS 后端，暂不需处理，建议一并登记待后续修复。
3. **补丁来源**：本机 `~/.openviking/openviking-repo/openviking/storage/vectordb/utils/str_to_uint64.py` 已是修复版，可直接作为部署源文件。

---

## 8. 变更记录

| 版本 | 日期 | 操作人 | 说明 |
|---|---|---|---|
| 1.0 | 2026-08-14 | — | 创建；修复 str_to_uint64 字符串哈希缺陷 |
