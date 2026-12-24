from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import venv
from pathlib import Path


def read_version(base: Path) -> str:
    version_file = base / "VERSION"
    if version_file.is_file():
        value = version_file.read_text("utf-8").strip()
        if value:
            return value
    for candidate in (base / "runtime" / "creo_mcp_pro.py", base / "creo_mcp_pro.py"):
        if candidate.is_file():
            match = re.search(r"^__version__\s*=\s*['\"]([^'\"]+)['\"]", candidate.read_text("utf-8"), re.MULTILINE)
            if match:
                return match.group(1)
    raise RuntimeError(f"Cannot determine version: missing {version_file} and no __version__ in creo_mcp_pro.py")


VERSION = read_version(Path(__file__).resolve().parent)


def app_dir(home: Path) -> Path:
    return home / "AppData/Local/creo_mcp_pro" / VERSION


def backup(path: Path) -> None:
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + f".bak-{time.strftime('%Y%m%d-%H%M%S')}"))


def install(mode: str) -> None:
    home = Path.home()
    app = app_dir(home)
    runtime = app / "runtime"
    source = Path(__file__).resolve().parent / "runtime"
    if not source.is_dir():
        raise SystemExit(f"runtime directory not found next to install.py: {source}")
    app.mkdir(parents=True, exist_ok=True)
    if not runtime.exists():
        shutil.copytree(source, runtime)
    envdir = app / ".venv"
    if not (envdir / "Scripts/python.exe").exists():
        venv.EnvBuilder(with_pip=True).create(envdir)
    python = envdir / "Scripts/python.exe"
    subprocess.check_call([str(python), "-m", "pip", "install", "mcp==1.30.0", "creopyson==0.7.8"])
    entry = runtime / "creo_mcp_pro.py"
    if mode == "codex":
        config = home / ".codex/config.toml"
        current = config.read_text("utf-8-sig") if config.exists() else ""
        kept = []
        skip = False
        for line in current.splitlines():
            if line.startswith("["):
                section = line.strip()
                skip = section == "[mcp_servers.creo_mcp_pro]" or section.startswith("[mcp_servers.creo_mcp_pro.")
            if not skip:
                kept.append(line)
        current = "\n".join(kept).rstrip() + "\n"
        backup(config)
        q = lambda value: json.dumps(str(value), ensure_ascii=False)
        current += "\n[mcp_servers.creo_mcp_pro]\n"
        current += f"command = {q(python)}\nargs = [{q(entry)}]\nstartup_timeout_sec = 45\ntool_timeout_sec = 180\n"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(current, "utf-8")
    elif mode == "workbuddy":
        config = home / ".workbuddy/mcp.json"
        data = json.loads(config.read_text("utf-8-sig")) if config.exists() else {"mcpServers": {}}
        data.setdefault("mcpServers", {})["creo_mcp_pro"] = {
            "type": "stdio", "command": str(python), "args": [str(entry)], "timeout": 180000
        }
        backup(config)
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
    else:
        raise ValueError("mode must be codex or workbuddy")
    print(f"Installed creo_mcp_pro for {mode}. Restart the client. Open Creo 2027 manually before use.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python install.py codex|workbuddy")
    install(sys.argv[1].lower())
