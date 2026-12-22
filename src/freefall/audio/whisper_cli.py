"""Opt-in Czech transcription. Only the pinned model download needs a network."""
import asyncio
from array import array
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

import httpx

from .stt import pcm_to_wav

MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-small.bin"
MODEL_HASH = "1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b"
SIZE = 487601967


def model_path():
    return Path(os.environ["LOCALAPPDATA"]) / "FreefallPreview" / "models" / "ggml-small.bin"


async def download(path, progress):
    path.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    digest = hashlib.sha256()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        partial = Path(tmp.name)
    try:
        async with httpx.AsyncClient(follow_redirects=True, trust_env=False, timeout=60) as client:
            async with client.stream("GET", MODEL_URL) as response:
                response.raise_for_status()
                with partial.open("wb") as file:
                    async for block in response.aiter_bytes(256 * 1024):
                        total += len(block)
                        if total > SIZE:
                            raise RuntimeError("Neočekávaná velikost modelu.")
                        digest.update(block)
                        file.write(block)
                        progress(total * 100 // SIZE)
        if total != SIZE or digest.hexdigest() != MODEL_HASH:
            raise RuntimeError("Kontrolní součet modelu Whisper nesouhlasí.")
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)


def valid_model(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest() == MODEL_HASH


async def transcribe(exe, model, pcm):
    samples = array("h", pcm)
    if len(samples) < 4000 or max(map(abs, samples)) < 128:
        raise RuntimeError("Nahrávka je příliš krátká nebo tichá.")
    if not await asyncio.to_thread(valid_model, model):
        raise RuntimeError("Poškozený model Whisper. Odstraňte soubor ggml-small.bin a opakujte stažení.")
    proc = await asyncio.create_subprocess_exec(
        str(exe), "-m", str(model), "-l", "cs", "-nt", "-np",
        "--prompt", "České hlasové povely pro počítač. Stiskni Enter. Klikni na střed. Napiš. Roluj dolů. Vyber vše.",
        "-otxt", "-of", "-", "-f", "-",
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        cwd=exe.parent, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        output, _ = await asyncio.wait_for(proc.communicate(pcm_to_wav(pcm, 16000)), 90)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode or not output.strip():
        raise RuntimeError("Whisper nerozpoznal řeč. Zkontrolujte mikrofon a zkuste to znovu.")
    return output.decode("utf-8").strip()
