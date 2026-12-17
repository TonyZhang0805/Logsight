#!/usr/bin/env python3
"""Safely write ZHIPU_API_KEY into .env.local without echoing the key.

Usage:
    make zhipu-key
    # or
    python3 scripts/set_zhipu_key.py

The script prompts with hidden input, updates only the ZHIPU_API_KEY line,
keeps the other local settings, enforces chmod 600, and verifies that
.env.local is gitignored. It never prints the key.
"""

from __future__ import annotations

import getpass
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / ".env.local"
EXAMPLE = ROOT / ".env.example"

DEFAULTS = {
    "WEB_SEARCH_PROVIDER": "zhipu",
    "ZHIPU_SEARCH_ENGINE": "search_std",
    "ZHIPU_SEARCH_INTENT": "false",
    "ZHIPU_SEARCH_COUNT": "5",
    "ZHIPU_SEARCH_CONTENT_SIZE": "medium",
    "ZHIPU_SEARCH_RECENCY": "noLimit",
}

KEY_RE = re.compile(r"^([A-Z0-9_]+)=")


def clean_key(raw: str) -> str:
    key = raw.strip()
    if key.lower().startswith("bearer "):
        key = key[7:].strip()
    if key.startswith("ZHIPU_API_KEY="):
        key = key.split("=", 1)[1].strip()
    if len(key) >= 2 and key[0] == key[-1] and key[0] in "\"'":
        key = key[1:-1].strip()
    return key


def upsert_env(path: Path, key: str) -> None:
    """Replace ZHIPU_API_KEY and add missing Web Search defaults."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    out: list[str] = []
    seen: set[str] = set()
    key_seen = False

    for line in lines:
        match = KEY_RE.match(line)
        if match:
            name = match.group(1)
            if name == "ZHIPU_API_KEY":
                out.append(f"ZHIPU_API_KEY={key}")
                key_seen = True
                seen.add(name)
                continue
            if name == "WEB_SEARCH_PROVIDER":
                out.append("WEB_SEARCH_PROVIDER=zhipu")
                seen.add(name)
                continue
            if name in DEFAULTS:
                # Preserve a user's deliberate engine / count choice.
                out.append(line)
                seen.add(name)
                continue
        out.append(line)

    if not key_seen:
        if out and out[-1].strip():
            out.append("")
        out.append("# --- Zhipu Web Search (智谱联网搜索) ---")
        out.append(f"ZHIPU_API_KEY={key}")
        seen.add("ZHIPU_API_KEY")

    for name, value in DEFAULTS.items():
        if name not in seen:
            out.append(f"{name}={value}")

    text = "\n".join(out).rstrip() + "\n"
    fd, tmp = tempfile.mkstemp(prefix=".env.local.", dir=str(path.parent))
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    os.chmod(path, 0o600)


def main() -> int:
    print("智谱 API Key 获取：https://bigmodel.cn/apikey/platform")
    if not sys.stdin.isatty():
        print("请在交互式终端里运行：make zhipu-key", file=sys.stderr)
        return 2

    raw = getpass.getpass("粘贴 ZHIPU_API_KEY（输入不会显示，回车确认）：")
    key = clean_key(raw)
    if not key:
        print("key 为空，未修改。", file=sys.stderr)
        return 2
    if any(char.isspace() for char in key):
        print("key 里包含空白，请重新复制。", file=sys.stderr)
        return 2

    if not ENV_FILE.exists():
        if EXAMPLE.exists():
            shutil.copyfile(EXAMPLE, ENV_FILE)
            os.chmod(ENV_FILE, 0o600)
            print("已从 .env.example 创建 .env.local。")
        else:
            ENV_FILE.write_text("", encoding="utf-8")
            os.chmod(ENV_FILE, 0o600)

    upsert_env(ENV_FILE, key)
    print(f"已写入 {ENV_FILE}（权限 600，key 未回显）。")

    try:
        subprocess.run(
            ["git", "-C", str(ROOT), "check-ignore", "-q", ".env.local"],
            check=True,
        )
        print("已确认 .env.local 被 gitignore。")
    except (subprocess.CalledProcessError, FileNotFoundError):
        print("警告：.env.local 未被 gitignore；请先检查 .gitignore。", file=sys.stderr)
        return 1

    print("配置完成；接下来会自动跑最小搜索测试。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
