"""Loads config.yaml once. Env vars from .env override selected keys."""
import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT.parent / ".env")

with open(ROOT / "config.yaml", encoding="utf-8") as f:
    CONFIG = yaml.safe_load(f)

if os.getenv("ESP32_URL"):
    CONFIG["esp32"]["base_url"] = os.environ["ESP32_URL"]

if __name__ == "__main__":
    assert CONFIG["crops"][CONFIG["default_crop"]]["limit_mgL"] == 1100
    print("config ok:", CONFIG["esp32"]["base_url"])
