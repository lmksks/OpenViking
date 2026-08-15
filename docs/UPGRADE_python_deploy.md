# OpenViking 服务端 Python 部署升级指南（升级到 release/0.4.13-fixed）

> 适用：服务器（172.18.60.72）当前为 **Python 源码 + 虚拟环境**部署的 0.4.13 服务端。
> 目标：升级到 fork `release/0.4.13-fixed` 分支（含服务端修复 + bot 补丁 + 全部上游更新）。

## 0. 升级内容

| 项 | 说明 |
|---|---|
| 服务端代码 | 官方 main（0.4.13+）全部更新 |
| str_to_uint64 修复 | **已内置**，无需再手动打补丁 |
| bot Windows 路径补丁 | 已内置 |
| xxhash 版本 pin | `xxhash<4` 已写入 pyproject.toml（str_to_uint64 修复的配套） |
| 部署脚本 | `scripts/apply_patches.py`（如需热修复） |

## 1. 拉取目标分支源码

```bash
# 新部署（首次拉取）：
git clone --branch release/0.4.13-fixed https://github.com/lmksks/OpenViking.git ~/openviking

# 已有源码目录升级：
cd ~/openviking
git fetch origin
git checkout release/0.4.13-fixed
git pull origin release/0.4.13-fixed
```

## 2. 同步虚拟环境依赖

```bash
cd ~/openviking

# uv 方式（推荐，release 分支自带 uv.lock）：
uv sync

# pip 方式（激活已有 venv 后）：
#   source .venv/bin/activate          # Linux
#   .venv\Scripts\activate             # Windows
#   pip install -e .
```

> Python 要求 `>=3.10`。`uv.lock` 已含 `xxhash<4` pin。

## 3. 确认修复已就位

```bash
python -c "import openviking.storage.vectordb.utils.str_to_uint64 as m; print(m.__file__)"
grep "xxh64" <上面输出的路径>/str_to_uint64.py
# 期望输出：xxhash.xxh64(input_string.encode("utf-8")).intdigest()
```

## 4. 重启服务

```bash
# systemd：
sudo systemctl restart openviking

# 手动进程（先停后启）：
pkill -f "openviking-server" || true
nohup openviking-server serve > ~/openviking/server.log 2>&1 &

# 或直接 uvicorn：
nohup uvicorn openviking.server.app:app --host 0.0.0.0 --port 1933 > ~/openviking/server.log 2>&1 &
```

> 以服务器原启动方式为准（服务名/端口/日志路径）。

## 5. 验证

```bash
# 健康
curl http://127.0.0.1:1933/health

# 写删验证（核心）
curl -X POST http://127.0.0.1:1933/api/v1/debug/vector/count -H "X-API-Key: <key>"
ov rm <某个已存在测试文件> --timeout 60   # 不应再报 INTERNAL / encoded before hashing

# 日志
tail -50 ~/openviking/server.log
```

## 6. 回滚

```bash
cd ~/openviking
git checkout <原分支或tag>
uv sync
# 重启服务
```

## 7. 注意

- `health` 的 `version` 字段由 git tag 决定，可能仍显示 0.4.13 或更高；以功能正常为准。
- 升级只换代码，`~/.openviking/` 数据卷中的记忆/配置不受影响。
