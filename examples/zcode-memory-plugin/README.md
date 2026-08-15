# OpenViking Memory Plugin for ZCode

This package provides a ZCode lifecycle adapter for OpenViking long-term memory. It reuses the shared `memory-plugin-shared` runtime — no memory logic is duplicated. Only a thin ZCode adapter is new.

## What it does

- **SessionStart** — injects user profile and preferences/entities into context.
- **UserPromptSubmit** — searches OpenViking for relevant memories and injects them.
- **PreToolUse** (`Read|Glob|Grep`) — denies direct access to `viking://` URIs, redirects to MCP tools.
- **Stop** — returns immediately, then captures incremental user/assistant turns and commits the OpenViking session in a detached worker.

ZCode does not support `PreCompact`/`SessionEnd`/`SubagentStart`/`SubagentStop`, so the commit-on-`Stop` strategy compensates for the absence of compact/end-of-session signals. The rollout file is the authoritative incremental transcript: stable host `turnId` values drive deduplication and allow a later Stop to recover missed turns. Hook stdin is only a fallback when the rollout file is unavailable.

## Install

### macOS / Linux

Use the shared installer:

```bash
bash examples/memory-plugin-shared/install.sh --harness zcode
```

The installer detects ZCode via `~/.zcode/` or a `zcode` binary, merges hooks and MCP config into `~/.zcode/cli/config.json`, and writes OpenViking credentials to `~/.openviking/ovcli.conf`.

### Windows (Git Bash)

Windows uses the **plugin route** (see "Windows architecture notes" below). Either way works:

**Option 1: the installer (recommended).** Run the same command in Git Bash; the Windows branch registers the plugin marketplace, installs the plugin, and writes the MCP config:

```bash
bash examples/memory-plugin-shared/install.sh --harness zcode
```

**Option 2: manual.**

1. Marketplace: ZCode Settings → Plugin Management → Discover → **+ → Local directory**, pick `%USERPROFILE%\.openviking\zcode-plugin-marketplace`, install `openviking-memory`.
2. Write `mcp.servers.openviking` (stdio) into `~/.zcode/cli/config.json`:

```json
{
  "mcp": {
    "servers": {
      "openviking": {
        "type": "stdio",
        "command": "<absolute path to node.exe>",
        "args": ["<openviking integration dir>\\servers\\mcp-proxy.mjs"],
        "env": {
          "OPENVIKING_INTEGRATION_ID": "openviking-memory"
        }
      }
    }
  }
}
```

Fully restart ZCode after installing so the hooks and MCP take effect.

### Windows architecture notes (verified findings)

- **Hooks must come from the plugin**: config-file hooks (`hooks.events` in `~/.zcode/cli/config.json`) are loaded but never executed on the local ZCode build (verified with a marker hook); plugin hooks fire and auto-enable the hook runner.
- **MCP comes only from config**: the plugin manifest no longer declares `mcpServers` — plugin-provided MCP entries are listed but never connected on this build (session resume logs `mcpServerCount: 0`, no status, not editable). The config stdio entry is the single MCP source.
- Do not place the local marketplace directory inside ZCode's managed tree `~/.zcode/cli/plugins/marketplaces/` (ZCode renames the target on add and fails with EPERM); the installer uses `~/.openviking/zcode-plugin-marketplace`.
- Uninstall: re-run the installer with the uninstall flag, or remove the `openviking-local` marketplace in Plugin Management and delete the MCP entry from config.

## Verified hook behavior (live session, 2026-08-15)

End-to-end verification against a live ZCode session:

| Hook | Result |
|------|--------|
| `SessionStart` | Injects the user profile at session start — confirmed via the injected `<openviking-context>` block and hook state `lastSessionStartAt`. |
| `UserPromptSubmit` | Injects recalled memories per prompt — confirmed via the injected `<openviking-context>` block and hook state `recallBlock`. |
| `PreToolUse` (`Read\|Glob\|Grep`) | Denies local reads of `viking://` URIs and returns the MCP redirect message — live-tested. |
| `Stop` | Captures incremental turns and commits the OpenViking session in a detached worker; captured content is searchable in OpenViking — confirmed from the previous session's capture. |

All four hooks verified working. The `Stop` hook for the current session only fires at session end (verified timing, not a failure).

## Architecture

The plugin vendors the shared runtime into `scripts/shared/` via `sync.mjs`. The dispatcher (`zcode-hook.mjs`) branches on event name; three thin shim scripts set an environment variable and import the dispatcher, while the URI guard has its own entry point. Shared runtime modules provide recall, batching, pending queue, credential resolution, and MCP proxying; `zcode-capture.mjs` owns the ZCode-specific acknowledgement and cursor state transition.

See [DESIGN.md](./DESIGN.md) for verified ZCode extension-surface facts and decision provenance.

## Tests

```bash
node --test scripts/*.test.mjs
```
