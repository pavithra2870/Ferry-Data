"""Paths and settings. Everything Ferry writes at run time lives under var/."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env", encoding="utf-8-sig")

BATCH_SIZE = 25
SAMPLE_LIMIT = 20


def var_dir() -> Path:
    path = Path(os.environ.get("FERRY_VAR") or ROOT / "var")
    path.mkdir(parents=True, exist_ok=True)
    return path


def data_dir() -> Path:
    return Path(os.environ.get("FERRY_DATA") or ROOT / "data")
