"""Settings, read from environment variables or a local .env file."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

ARCHITECT_MODEL = os.getenv("ARCHITECT_MODEL", "gemma4:12b")
TESTER_MODEL = os.getenv("TESTER_MODEL", "gemma4:12b")
CODER_MODEL = os.getenv("CODER_MODEL", "gemma4:12b")
NUM_CTX = int(os.getenv("NUM_CTX", "32768"))

# Old versions of replaced files are kept here.
RUNS_DIR = ROOT / "runs"

# The project the agents work on. Relative paths start from this folder.
TARGET_PROJECT_DIR = (
    ROOT / os.getenv("TARGET_PROJECT_DIR", "../barkestry")
).resolve()
