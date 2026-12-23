"""Private, per-user Python and CUDA dependencies for the packaged Dexter server."""
import asyncio
import os
from pathlib import Path
import secrets
import subprocess

from .dexter import probe

URL = "ws://127.0.0.1:8770/ws"


class Runtime:
    def __init__(self, bundle, data):
        self.bundle = Path(bundle)
        self.data = Path(data)
        self.python = self.data / "venv/Scripts/python.exe"
        self.process = None
        self.key = secrets.token_urlsafe(32)
        self.job = None

    def environment(self):
        env = {k: v for k, v in os.environ.items() if k.upper() in {
            "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "USERPROFILE", "APPDATA",
            "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
            "TEMP", "TMP", "COMSPEC", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
        }}
        env.update(PATH=str(Path(os.environ["SystemRoot"]) / "System32"),
                   UV_PROJECT_ENVIRONMENT=str(self.data / "venv"),
                   UV_PYTHON_INSTALL_DIR=str(self.data / "python"),
                   UV_CACHE_DIR=str(self.data / "cache"), HF_HOME=str(self.data / "models"),
                   HF_HUB_DISABLE_TELEMETRY="1", PYTHONUTF8="1")
        return env

    async def spawn(self, *args, server=False, output=None):
        env = self.environment()
        if server:
            env["DEXTER_SERVER_KEY"] = self.key
        return await asyncio.create_subprocess_exec(
            *map(str, args), env=env, cwd=self.bundle / "server",
            stdin=subprocess.DEVNULL, stdout=output, stderr=output,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    async def install(self, output=None):
        self.data.mkdir(parents=True, exist_ok=True)
        proc = await self.spawn(self.bundle / "uv.exe", "--no-config", "sync", "--frozen",
                                "--no-dev", "--no-editable", "--managed-python", "--python", "3.13",
                                output=output)
        try:
            if await proc.wait() or not self.python.is_file():
                raise RuntimeError("Instalace závislostí Dexter selhala. Zkontrolujte připojení a místo na disku.")
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()

    async def check(self):
        await self.install()
        proc = await self.spawn(self.python, "-I", self.bundle / "serve_dexter.py", "--check")
        if await proc.wait():
            raise RuntimeError("Dexter import check failed")
