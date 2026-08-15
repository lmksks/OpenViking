# OpenViking 生产排查文档：Bot 锁组件异常（Windows 冒号路径缺陷）

| 项目 | 内容 |
|---|---|
| 文档编号 | OV-PROD-20260815-01 |
| 变更日期 | 2026-08-15 |
| 涉及系统 | OpenViking 记忆服务（172.18.60.72:1933，version 0.4.13，`--with-bot`） |
| 变更类型 | 排查记录 + 环境补丁 |
| 严重程度 | 中（Bot 触发时所有写入操作 UNAVAILABLE，重启恢复） |
| 影响面 | Windows + `--with-bot` 环境；Linux 不受影响 |

---

## 1. 问题描述

用户观察到服务端**锁组件异常**，重启服务端后恢复。异常期间服务日志出现：

```
Storage backend unavailable: internal error: lock error: lock i/o error:
failed to create lock dir: lock i/o error: failed to create lock dir
'/local/default/user/chenfei/sessions/cli__default__4ab668637bdb513f9384c8a8:7425fd71-...':
plugin error: failed to create directory: 目录名称无效。 (os error 267)
```

锁观察器（`/api/v1/observer/lock`）在 `pathlock_observe()` 抛异常时判为
"Not initialized"（`is_healthy=False`）。实际影响：**所有需要加锁的写入操作**
（会话提交、记忆写入、资源删除等）报 `UNAVAILABLE`。

## 2. 根因分析

### 2.1 错误链

```
用户通过 Bot 发消息（OpenAPI 通道）
  └─ vikingbot channels/openapi.py:_scoped_session_id()
       base = f"{principal_scope}:{session_id}"        ← 冒号拼接
  └─ SessionKey.chat_id = storage_key（含冒号）
  └─ SessionKey.safe_name()
       return f"{type}__{channel_id}__{chat_id}"       ← 含冒号，作为 OpenViking session_id
  └─ OpenViking 会话目录: sessions/<session_id>/
  └─ RAGFS 锁: sessions/<session_id>/.path.ovlock      ← 锁文件放在被锁路径下
  └─ ensure_lock_dir() 逐级 mkdir 父目录
       └─ Windows 上 ":" 是非法目录字符 → ERROR_INVALID_NAME (os error 267)
  └─ 锁创建失败 → 写操作全部 UNAVAILABLE → 锁组件异常
```

### 2.2 缺陷定位

- **vikingbot `config/schema.py:1050` `SessionKey.safe_name()`**：将含 `:` 的
  `chat_id` 直接拼进返回串，该串被 OpenViking 用作会话目录名。
- **vikingbot `channels/openapi.py:1113` `_scoped_session_id()`**：用 `:` 拼接
  `principal_scope` 与 `session_id` 作为持久化存储键（`base` 本身含 `:`）。

### 2.3 关键事实

- **Windows 特有缺陷**：`:` 在 Linux/macOS 是合法文件名字符，RAGFS 锁逻辑在
  Linux 上正常；仅 Windows（或 FAT 等受限文件系统）触发。
- **非 OpenViking 服务端问题**：根因在 vikingbot 的 OpenAPI 通道生成 session 标识时
  使用 `:`，OpenViking 服务端只是忠实地把该字符串用作目录名。
- 触发条件：`--with-bot` 模式下，Bot 的 OpenAPI 会话（session_id 由 vikingbot
  生成，形如 `cli__default__<scope>:<session_id>`）与 OpenViking 会话沉淀交互。
- 正常 REST 会话（UUID）与 MCP 会话（`mcp-store-*`）均无冒号，不受影响。

## 3. 变更内容

| 文件 | 变更 |
|---|---|
| `vikingbot/config/schema.py` `safe_name()` | `":"` → `"_"` 替换（`.replace(":", "_")`） |

```python
# 修改前
def safe_name(self):
    return f"{self.type}__{self.channel_id}__{self.chat_id}"

# 修改后
def safe_name(self):
    return f"{self.type}__{self.channel_id}__{self.chat_id}".replace(":", "_")
```

说明：
- `safe_name()` 是 session 标识的最终落盘形式，从源头 sanitize 可覆盖
  OpenViking 会话目录与锁文件路径两条链路。
- `_scoped_session_id()` 内部用于 `_session_generation_path()` 的 `base` 只做
  sha256 摘要文件名（不含冒号落盘），无需改动。
- `SessionKey.from_safe_name()` 按 `__` 切分，不受 `:`→`_` 影响。

## 4. 实施步骤

> 修改部署环境 site-packages 中的 vikingbot（随 openviking 分发，位于
> `<venv>/Lib/site-packages/vikingbot/config/schema.py`）。执行前备份。

```bash
# 备份
cp <venv>/Lib/site-packages/vikingbot/config/schema.py \
   <venv>/Lib/site-packages/vikingbot/config/schema.py.bak.$(date +%Y%m%d%H%M%S)

# 修改 safe_name（vikingbot/config/schema.py:1050）
#   return f"{self.type}__{self.channel_id}__{self.chat_id}".replace(":", "_")
```

重启服务（`openviking-server --with-bot`）使 vikingbot 重新加载。

## 5. 验证方案

1. 触发一次带冒号 session_id 的 Bot chat 请求
   （session_id 形如 `test-colon-verify:123456`）。
2. 确认会话目录创建成功，且目录名中 `:` 已替换为 `_`：
   ```bash
   ls <data>/viking/default/user/<user>/sessions/
   # 期望: cli__default__<channel>_<sanitized-id>（无冒号）
   ```
3. 确认无新锁错误：
   ```bash
   grep "os error 267\|failed to create lock dir" <bot日志>
   # 期望: 无新增记录
   ```
4. 确认锁观察器正常：
   ```bash
   curl /api/v1/observer/lock -H "X-API-Key: <user_key>"
   # 期望: {"name":"lock","is_healthy":true,"has_errors":false,...}
   ```

**实测结果（2026-08-15）**：带冒号 session 的会话目录正常创建
（`cli__default__4ab6..._test-colon-verify_123456`），补丁后 0 次 `os error 267`。

## 6. 回滚方案

```bash
cp <venv>/.../schema.py.bak.<时间戳> <venv>/.../schema.py
# 重启服务
```

## 7. 注意事项与后续

1. **环境补丁非持久**：vikingbot 是独立包，重新 `pip install openviking`/
   `pip install vikingbot` 会覆盖。建议跟踪上游修复后移除本补丁。
2. **上游 issue**：#4012 已提交（见 issue 正文），含完整复现与修复建议。
3. **旧数据兼容**：补丁前已创建的含冒号会话目录不会自动迁移，但已存在、
   不再触发建目录，不影响运行。
4. **同类隐患**：任何将用户可控字符串（含 `:`）直接用作 OpenViking 目录名的
   集成方在 Windows 上均可能触发同一缺陷；建议服务端对会话目录名做合法化校验。

## 8. 变更记录

| 版本 | 日期 | 操作人 | 说明 |
|---|---|---|---|
| 1.0 | 2026-08-15 | — | 排查并定位 Bot 锁组件异常根因；环境补丁 safe_name sanitize |
