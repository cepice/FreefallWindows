"""Entry point executed by the isolated Python 3.13 environment only."""
import asyncio
import sys
from pathlib import Path

from dexter_server.config import MODEL_REPO
from dexter_server.runner import require_model_dir
from dexter_server.server import load_runner, read_key, SessionServer
from huggingface_hub import snapshot_download
import torch

REVISION = "af3ca1d275c6dbde87c8848fa14e76214d22e91e"

if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        print("Dexter imports OK", sys.version, torch.__version__)
        sys.exit(0)
    if not torch.cuda.is_available():
        sys.exit(2)
    key = read_key()
    if not key:
        sys.exit(3)
    path = snapshot_download(repo_id=MODEL_REPO, revision=REVISION)
    runner = load_runner(require_model_dir(Path(path)), "cuda:0")
    async def serve():
        server = SessionServer(runner, key)
        await server.run("127.0.0.1", 8770, lambda: print("READY", flush=True))

    asyncio.run(serve())
