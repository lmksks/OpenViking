# OpenViking ZCode 记忆插件

本包为 ZCode 提供 OpenViking 长期记忆的生命周期适配器。复用 `memory-plugin-shared` 共享运行时——不重复任何记忆逻辑，仅新增一个 ZCode 薄适配层。

## 功能

- **SessionStart** — 注入用户画像和偏好/实体到上下文。
- **UserPromptSubmit** — 搜索 OpenViking 相关记忆并注入。
- **PreToolUse**（`Read|Glob|Grep`）— 拦截 `viking://` 虚拟路径的直接访问，引导使用 MCP 工具。
- **Stop** — 立即返回，并在 detached worker 中捕获增量用户/助手对话、提交 OpenViking 会话。

ZCode 不支持 `PreCompact`/`SessionEnd`/`SubagentStart`/`SubagentStop`，因此通过 Stop 时 commit 补足 compact/会话结束信号。Rollout 文件是权威增量对话源：稳定的 host `turnId` 用于去重，也让后续 Stop 能恢复漏掉的回合；只有 rollout 文件不可用时才回退到 Hook stdin。

## 安装

### macOS / Linux

使用共享安装脚本：

```bash
bash examples/memory-plugin-shared/install.sh --harness zcode
```

安装脚本通过 `~/.zcode/` 或 `zcode` 二进制检测 ZCode，将 hooks 和 MCP 配置合并到 `~/.zcode/cli/config.json`，并将 OpenViking 凭据写入 `~/.openviking/ovcli.conf`。

### Windows（Git Bash）

Windows 上走**插件路线**（见下方"Windows 架构说明"）。两种方式等价：

**方式一：安装脚本（推荐）**。在 Git Bash 中执行同一命令，脚本的 Windows 分支会自动完成插件市场注册、插件安装和 MCP 配置：

```bash
bash examples/memory-plugin-shared/install.sh --harness zcode
```

**方式二：手动**：

1. 插件市场：ZCode 设置 → 插件管理 → 发现 → **+ → 本地目录**，选择 `%USERPROFILE%\.openviking\zcode-plugin-marketplace`，安装 `openviking-memory`。
2. 在 `~/.zcode/cli/config.json` 中写入 `mcp.servers.openviking`（stdio 型）：

```json
{
  "mcp": {
    "servers": {
      "openviking": {
        "type": "stdio",
        "command": "<node.exe 绝对路径>",
        "args": ["<openviking 集成目录>\\servers\\mcp-proxy.mjs"],
        "env": {
          "OPENVIKING_INTEGRATION_ID": "openviking-memory"
        }
      }
    }
  }
}
```

安装后需**完全重启 ZCode** 使 hook 与 MCP 生效。

### Windows 架构说明（实测结论）

- **hook 必须由插件提供**：`~/.zcode/cli/config.json` 中的配置式 hooks（`hooks.events`）在本机 ZCode 构建上会被装载但**不被执行**（marker 实测零执行）；插件 hook 会正常触发并自动启用 hook 运行器。
- **MCP 只由 config 提供**：插件清单不再声明 `mcpServers`（本机 ZCode 构建对插件型 MCP 只列不连：会话 resume 日志 `mcpServerCount: 0`、面板无状态、不可编辑），MCP 唯一来源是 config 中的 stdio 条目。
- 本地插件市场目录**不要**放在 ZCode 自管目录 `~/.zcode/cli/plugins/marketplaces/` 内（添加时会被 rename 抢占导致 EPERM）；安装脚本使用 `~/.openviking/zcode-plugin-marketplace`。
- 卸载：重跑安装脚本加卸载参数，或在插件管理中移除 `openviking-local` 市场并删除 config 中的 MCP 条目。

## Hook 实测验证结论（2026-08-15，真实 ZCode 会话）

对在线 ZCode 会话做了端到端验证：

| Hook | 结果 |
|------|------|
| `SessionStart` | 会话启动注入用户画像——通过注入的 `<openviking-context>` 块和 hook 状态 `lastSessionStartAt` 确认。 |
| `UserPromptSubmit` | 每次提问注入相关记忆召回——通过注入的 `<openviking-context>` 块和 hook 状态 `recallBlock` 确认。 |
| `PreToolUse`（`Read\|Glob\|Grep`） | 拒绝本地读取 `viking://` 路径并返回 MCP 引导语——实测触发成功。 |
| `Stop` | 在 detached worker 中捕获增量对话并提交 OpenViking 会话——上一会话捕获内容已落库、可检索，确认生效。 |

四个 hook 全部验证通过。当前会话的 `Stop` 钩子只在会话结束时触发（属正常时机，非故障）。

## 架构

插件通过 `sync.mjs` 将共享运行时 vendor 到 `scripts/shared/`。调度器（`zcode-hook.mjs`）按事件名分支；三个轻量 shim 设置环境变量并导入调度器，URI guard 使用独立入口。共享运行时提供召回、批量写入、待处理队列、凭据解析和 MCP 代理；`zcode-capture.mjs` 负责 ZCode 特有的确认与游标状态转换。

详见 [DESIGN.md](./DESIGN.md) 了解已验证的 ZCode 扩展面事实和设计决策来源。

## 测试

```bash
node --test scripts/*.test.mjs
```
