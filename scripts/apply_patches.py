#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
OpenViking 手工补丁固化脚本（幂等，可重复执行）

把以下 5 个手工补丁一键重打，防止 pip 重装后丢失：
  1. str_to_uint64.py      : xxhash.xxh64() 前对字符串做 UTF-8 编码
                             （否则 python-xxhash>=4 抛 TypeError，写入全部失败）
  2. xxhash 版本锁定       : 安装 xxhash<4（旧版接受 str 输入，双保险）
  3. retrieval_observer.py : 空检索不再判为不健康（官方 #3975/#3985 修复）
  4. bootstrap.py          : --with-bot 子进程强制 PYTHONUTF8=1
                             （否则 Windows/GBK 控制台无法编码 rich 输出的 ✓）
  5. vikingbot safe_name   : 会话标识中 ':' 替换为 '_'
                             （否则 Windows 上 os error 267，锁组件异常）

用法:
  <ov_env>\Scripts\python.exe D:\\soft\\openviking\\apply_patches.py
  <ov_env>\Scripts\python.exe D:\\soft\\openviking\\apply_patches.py --check   # 仅检查不修改

注意:
  - 修改的是部署环境 site-packages，不动业务代码/配置。
  - 运行后需重启 openviking-server 使补丁生效。
  - 已知风险: 本文件观察到的 openviking 包路径若随版本变化会 MISSING，届时按提示手工核对。
"""

import os
import subprocess
import sys

# ---------------------------------------------------------------------------
# 路径探测：用运行本脚本的 python 环境自动定位 openviking / vikingbot 包。
# 只需用目标环境的 python 运行本脚本（venv 或全局皆可），无需改配置。
# 若探测失败，可手动设置下列 *_OVERRIDE 变量。
# ---------------------------------------------------------------------------
PKG_OVERRIDE = os.environ.get("OV_PKG_DIR", "")   # 例: D:\\env\\Lib\\site-packages
PY = sys.executable
PIP = os.path.join(os.path.dirname(sys.executable), "pip.exe")
if not os.path.exists(PIP):
    PIP = "pip"  # 非 Windows 或 Scripts 下无 pip.exe


def _find_site_packages() -> str:
    """返回包含 openviking 包的那个 site-packages 目录。"""
    if PKG_OVERRIDE:
        return PKG_OVERRIDE
    try:
        import site as _site
        candidates = list(_site.getsitepackages()) + [_site.getusersitepackages()]
    except Exception:  # noqa: BLE001
        candidates = []
    candidates.append(os.path.join(os.path.dirname(PY), "Lib", "site-packages"))
    for sp in candidates:
        if sp and os.path.isdir(os.path.join(sp, "openviking")):
            return sp
    raise SystemExit(
        "[-] 未找到 openviking 包。请用 openviking 所在环境的 python 运行本脚本，"
        "或设置环境变量 OV_PKG_DIR 指向其 site-packages 目录。"
    )


_SP = _find_site_packages()
PKG = os.path.join(_SP, "openviking")
VB = os.path.join(_SP, "vikingbot")

# ---------------------------------------------------------------------------
# retrieval_observer.py 官方 HEAD 完整内容（修复: 空检索不判不健康）
# ---------------------------------------------------------------------------
OBSERVER_HEAD = '''# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
RetrievalObserver: Retrieval system observability tool.

Provides retrieval diagnostics accumulated by the HierarchicalRetriever.
"""

from openviking.storage.observers.base_observer import BaseObserver
from openviking_cli.utils.logger import get_logger

logger = get_logger(__name__)


class RetrievalObserver(BaseObserver):
    """
    RetrievalObserver: System observability tool for retrieval quality.

    Empty retrievals are valid outcomes. Result counts and scores are
    diagnostics only and do not determine component health.
    """

    @staticmethod
    def _get_collector():
        """Lazy import to avoid circular dependency with storage module."""
        from openviking.retrieve.retrieval_stats import get_stats_collector

        return get_stats_collector()

    def get_status_table(self) -> str:
        """Format retrieval statistics as a string table."""
        return self._format_status_as_table()

    def _format_status_as_table(self) -> str:
        """Format retrieval stats as a table using tabulate."""
        from tabulate import tabulate

        stats = self._get_collector().snapshot()

        if stats.total_queries == 0:
            return "No retrieval queries recorded."

        summary = [
            {"Metric": "Total Queries", "Value": stats.total_queries},
            {"Metric": "Total Results", "Value": stats.total_results},
            {"Metric": "Avg Results/Query", "Value": f"{stats.avg_results_per_query:.1f}"},
            {"Metric": "Zero-Result Queries", "Value": stats.zero_result_queries},
            {
                "Metric": "Zero-Result Rate",
                "Value": f"{stats.zero_result_rate:.1%}",
            },
            {"Metric": "Avg Score", "Value": f"{stats.avg_score:.4f}"},
            {
                "Metric": "Score Range",
                "Value": f"{stats.min_score:.4f} - {stats.max_score:.4f}"
                if stats.total_results > 0
                else "N/A",
            },
            {"Metric": "Rerank Used", "Value": stats.rerank_used},
            {"Metric": "Rerank Fallback", "Value": stats.rerank_fallback},
            {"Metric": "Avg Latency (ms)", "Value": f"{stats.avg_latency_ms:.1f}"},
            {"Metric": "Max Latency (ms)", "Value": f"{stats.max_latency_ms:.1f}"},
        ]

        lines = [tabulate(summary, headers="keys", tablefmt="pretty")]

        # Query breakdown by context type
        if stats.queries_by_type:
            type_data = [
                {"Context Type": ctype, "Queries": count}
                for ctype, count in sorted(
                    stats.queries_by_type.items(), key=lambda x: x[1], reverse=True
                )
            ]
            lines.append("")
            lines.append(tabulate(type_data, headers="keys", tablefmt="pretty"))

        return "\\n".join(lines)

    def __str__(self) -> str:
        return self.get_status_table()

    def is_healthy(self) -> bool:
        """Retrieval result diagnostics do not indicate component availability."""
        return True

    def has_errors(self) -> bool:
        """Empty retrieval results are valid outcomes, not errors."""
        return False
'''


def _read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _write(path, content):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(content)


def _patch_file(path, marker, desc, apply_fn, check_only):
    """若文件中不存在 marker（未打补丁），调用 apply_fn(path, content) 打补丁。幂等。"""
    try:
        content = _read(path)
    except FileNotFoundError:
        print(f"  [MISSING] {desc}: 文件不存在 {path}")
        return
    if marker in content:
        print(f"  [OK]      {desc}: 已应用")
        return
    if check_only:
        print(f"  [NEED]    {desc}: 需打补丁")
        return
    try:
        apply_fn(path, content)
        if marker in _read(path):
            print(f"  [PATCHED] {desc}")
        else:
            print(f"  [FAILED]  {desc}: 写入后校验未通过")
    except Exception as e:  # noqa: BLE001
        print(f"  [FAILED]  {desc}: {e}")


def _apply_str_to_uint64(path, content):
    _write(path, content.replace(
        "xxhash.xxh64(input_string)",
        'xxhash.xxh64(input_string.encode("utf-8"))',
    ))


def _apply_observer(path, _content):
    _write(path, OBSERVER_HEAD)


def _apply_bootstrap(path, content):
    old = '        env["VIKINGBOT_WITH_OPENVIKING_SERVER"] = "1"'
    new = old + '\n        # Windows/GBK console cannot encode rich "\u2713"; force UTF-8 mode.\n        env.setdefault("PYTHONUTF8", "1")'
    if old not in content:
        raise RuntimeError("未找到 bootstrap 锚点 env[VIKINGBOT_WITH_OPENVIKING_SERVER]")
    _write(path, content.replace(old, new, 1))


def _apply_safe_name(path, content):
    old = 'return f"{self.type}__{self.channel_id}__{self.chat_id}"'
    new = old + '.replace(":", "_")'
    if old not in content:
        raise RuntimeError("未找到 safe_name 锚点")
    _write(path, content.replace(old, new, 1))


def main():
    check_only = "--check" in sys.argv[1:]
    mode = "检查模式（不改动）" if check_only else "应用模式"
    print("=" * 60)
    print("OpenViking 补丁固化脚本 -", mode)
    print("=" * 60)

    # 1. str_to_uint64
    _patch_file(
        os.path.join(PKG, "storage", "vectordb", "utils", "str_to_uint64.py"),
        'xxh64(input_string.encode("utf-8"))',
        "str_to_uint64 xxhash 编码",
        _apply_str_to_uint64,
        check_only,
    )

    # 2. xxhash 版本锁定
    try:
        out = subprocess.run(
            [PY, "-c", "import xxhash; print(xxhash.VERSION)"],
            capture_output=True, text=True, timeout=30,
        ).stdout.strip()
        if out.startswith("3."):
            print(f"  [OK]      xxhash 版本 <4: {out}")
        elif check_only:
            print(f"  [NEED]    xxhash 版本 {out or '未知'}，需安装 xxhash<4")
        else:
            subprocess.run([PIP, "install", "xxhash<4"], check=True)
            print(f"  [PATCHED] xxhash 锁定 <4（原 {out}）")
    except Exception as e:  # noqa: BLE001
        print(f"  [FAILED]  xxhash 版本锁定: {e}")

    # 3. retrieval_observer
    _patch_file(
        os.path.join(PKG, "storage", "observers", "retrieval_observer.py"),
        "Empty retrievals are valid outcomes. Result counts and scores are",
        "retrieval_observer 空检索不判不健康",
        _apply_observer,
        check_only,
    )

    # 4. bootstrap PYTHONUTF8
    _patch_file(
        os.path.join(PKG, "server", "bootstrap.py"),
        'env.setdefault("PYTHONUTF8", "1")',
        "bootstrap gateway 子进程 UTF-8",
        _apply_bootstrap,
        check_only,
    )

    # 5. vikingbot safe_name
    _patch_file(
        os.path.join(VB, "config", "schema.py"),
        'f"{self.type}__{self.channel_id}__{self.chat_id}".replace(":", "_")',
        "vikingbot safe_name 冒号 sanitize",
        _apply_safe_name,
        check_only,
    )

    print("=" * 60)
    if check_only:
        print("检查完成。若有 [NEED]，去掉 --check 重新运行以应用。")
    else:
        print("应用完成。请重启 openviking-server 使补丁生效。")
    print("=" * 60)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    main()
