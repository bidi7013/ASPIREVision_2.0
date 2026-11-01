"""Start the web dashboard on this machine only.

    python scripts/serve.py
Then open http://127.0.0.1:8000
"""
import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # import aspire/ without installing it
os.chdir(ROOT)  # paths in configs are relative to the repo root

import uvicorn  # noqa: E402

from aspire.server import create_app  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("--port", type=int, default=8000)
a = p.parse_args()

# 127.0.0.1 only: the API has no login, and recordings must not leave this machine
uvicorn.run(create_app(), host="127.0.0.1", port=a.port)
