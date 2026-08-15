# OpenViking 排查单：删除已存在数据报哈希错（2026-08-14）

> 目的：供服务器端（172.18.60.72:1933）处理使用。请按第 3 节逐项确认后反馈。

---

## 1. 问题现象

对远端 OpenViking 服务执行**删除已存在的资源**时失败：

```
ov rm viking://user/chenfei/resources/数据工厂接口拓扑图 --recursive
→ OpenViking API 错误 [INTERNAL] Internal server error
```

底层错误（通过 MCP forget 工具直接暴露）：

```
Strings must be encoded before hashing
```

触发场景：删除**任何已存在**的文件或目录（含单文件）都失败。
不影响：写入、检索、读取、统计。

---

## 2. 排查过程与已排除项

| 验证项 | 结果 | 说明 |
|---|---|---|
| 写入 embedding（remember / 导入） | ✅ 正常 | 174 向量落库，error 0 |
| 语义检索 find | ✅ 正常 | 命中正常 |
| 读取资源 read | ✅ 正常 | |
| 无 filter 的 count | ✅ 正常 | 214 条 |
| 带 uri filter 的 count | ✅ 正常 | 15 条（模拟删除时的计数步骤） |
| **删除不存在的路径** | ✅ 正常 | 走 not-found 分支，不触发向量删除 |
| **删除存在的记录/目录** | ❌ 报错 | 报 `Strings must be encoded before hashing` |

### 根因判断

`Strings must be encoded before hashing` 是 **v0.4.13 原版 `str_to_uint64()` 的典型 bug**：

```python
# v0.4.13 原版（错误）—— 传裸字符串给 xxhash
return xxhash.xxh64(input_string).intdigest()

# 修复版（正确）—— 先 encode
return xxhash.xxh64(input_string.encode("utf-8")).intdigest()
```

已在本机复现：修复版正常，未修复版抛的异常与远端报错**一字不差**。

### 矛盾点

- 写入（partial update get → `fetch_data → str_to_uint64`）正常 → 说明远端 `str_to_uint64` 修复**疑似已生效**；
- 删除（`delete_data → str_to_uint64`）报错 → 说明远端 `str_to_uint64` **疑似未生效**。

同一个函数不可能一半好一半坏，因此高度怀疑：
**远端 `str_to_uint64` 的修复没有真正生效**（未部署 / 部署不完整 / 修复后服务未重启 / 远端实际运行的是另一份未修复代码）。

本地开发副本 `~/.openviking/openviking-repo` 中的 `str_to_uint64.py` 已是修复版（8-13 20:20 修改），删除链路本地代码干净。

---

## 3. 服务器端待确认/处理步骤

### 3.1 确认部署方式与代码来源
```bash
# 是否 Docker
docker ps | grep -i openviking

# 找到实际运行的服务代码路径
docker exec openviking python -c \
  "import openviking.storage.vectordb.utils.str_to_uint64 as m; print(m.__file__)"
# 或源码部署：
python -c "import openviking.storage.vectordb.utils.str_to_uint64 as m; print(m.__file__)"
```

### 3.2 确认 str_to_uint64 是否修复
```bash
# 把 <路径> 替换成上面打印出的路径
grep "xxh64" <路径>/str_to_uint64.py
```
- 看到 `xxhash.xxh64(input_string.encode("utf-8"))` → 已修复
- 看到 `xxhash.xxh64(input_string)`（无 encode）→ **未修复**，请改成：

```python
return xxhash.xxh64(input_string.encode("utf-8")).intdigest()
```

### 3.3 确认服务是否已重启（最关键）
即使文件已修复，**若修复后服务进程未重启，旧进程仍在跑坏代码**。

- Docker：`docker restart openviking`（持久化修改建议用 volume 挂载覆盖，见下）
- 源码：按原启动方式重启服务

### 3.4 查看服务日志确认完整 traceback（可选）
删除时抓服务日志：
```bash
# Docker
docker logs openviking --since 10m | grep -B 5 -A 30 "encoded before hashing"
# 源码：grep 服务日志文件
grep -B 5 -A 30 "encoded before hashing" <服务日志路径>
```
若 traceback 显示 `str_to_uint64.py` 的 `xxh64(input_string)` 行 → 证实 3.2/3.3。

### 3.5 Docker 持久化修复（容器重建不丢）
1. 服务器建目录放修复版文件：
```bash
mkdir -p ~/ov-fix/openviking/storage/vectordb/utils
```
2. 修复版完整内容保存为 `~/ov-fix/openviking/storage/vectordb/utils/str_to_uint64.py`：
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
3. docker-compose.yml 的 openviking 服务 volumes 追加（容器内真实路径以 3.1 输出为准）：
```yaml
    volumes:
      - ~/ov-fix/openviking/storage/vectordb/utils/str_to_uint64.py:/app/.venv/lib/python3.12/site-packages/openviking/storage/vectordb/utils/str_to_uint64.py:ro
```
4. `docker compose up -d`

### 3.6 验证（重启后）
```bash
# 删除一个不重要的测试文件应成功（不再 INTERNAL）
ov rm <任意已存在的小文件> --timeout 60
```

---

## 4. 备注

- 升级服务版本无法解决：上游 v0.4.13 与最新 HEAD 均未修复此函数，需手动补丁。
- 同类隐患（当前未用，备查）：`openviking/storage/vectordb/collection/qdrant_collection.py:98` 的 `xxh64_intdigest(str(term))` 同样传裸字符串，仅 Qdrant 后端 + 稀疏向量场景触发。
- 删除恢复后，需要继续：删除重复路径 `数据工厂接口拓扑图/数据工厂接口拓扑图/` → 用 `--parent-auto-create viking://user/chenfei/resources` 重新导入以去掉一层冗余目录。
