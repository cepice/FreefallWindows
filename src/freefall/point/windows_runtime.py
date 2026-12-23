"""Private, per-user Python and CUDA dependencies for the packaged Dexter server."""
import asyncio
import os
from pathlib import Path
import secrets
import sys
import ctypes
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
            "USERNAME", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "USERPROFILE", "APPDATA",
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
        # PyInstaller's private DLLs must not shadow the managed interpreter.
        if getattr(sys, "frozen", False):
            ctypes.windll.kernel32.SetDllDirectoryW(None)
        try:
            proc = await asyncio.create_subprocess_exec(
                *map(str, args), env=env, cwd=self.bundle / "server",
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if server else output, stderr=output,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        finally:
            if getattr(sys, "frozen", False):
                ctypes.windll.kernel32.SetDllDirectoryW(sys._MEIPASS)
        if server:
            import win32job
            import win32api
            try:
                self.job = win32job.CreateJobObject(None, None)
                kind = win32job.JobObjectExtendedLimitInformation
                info = win32job.QueryInformationJobObject(self.job, kind)
                info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                win32job.SetInformationJobObject(self.job, kind, info)
                win32job.AssignProcessToJobObject(self.job, win32api.OpenProcess(0x101, False, proc.pid))
            except Exception:
                proc.kill()
                await proc.wait()
                raise
        return proc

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

    async def ensure(self, status):
        external = os.environ.get("FREEFALL_DEXTER_KEY")
        if external:
            await probe(URL, external)
            return external
        if self.process is not None and self.process.returncode is None:
            await probe(URL, self.key)
            return self.key
        if not (self.bundle / "uv.exe").is_file():
            raise RuntimeError("Chybí balíček Dexter. Použijte instalátor Freefall.")
        try:
            ctypes.WinDLL("nvcuda.dll", winmode=0x800)
        except OSError:
            raise RuntimeError("Dexter potřebuje grafiku NVIDIA s ovladačem pro CUDA 12.8.") from None
        status("Připravuji Python 3.13 a balíčky Dexteru. První stažení může trvat několik minut.")
        await self.install(subprocess.DEVNULL)
        status("Načítám Dexter-1. Při prvním spuštění se stáhne model z Hugging Face.")
        self.process = await self.spawn(self.python, "-I", self.bundle / "serve_dexter.py",
                                        server=True, output=subprocess.DEVNULL)
        try:
            async with asyncio.timeout(1800):
                while True:
                    line = await self.process.stdout.readline()
                    if not line:
                        raise RuntimeError("Dexter se nespustil. Ověřte ovladač NVIDIA, připojení a port 8770.")
                    if line.strip() == b"READY":
                        break
                await probe(URL, self.key)
                return self.key
        except BaseException:
            await self.close()
            raise

    async def close(self):
        if self.job is not None:
            self.job.Close()
            self.job = None
        if self.process is not None:
            await self.process.wait()
            self.process = None
