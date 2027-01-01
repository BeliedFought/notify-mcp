"""
Project configuration loader.

Loads config/config.ini and .env relative to PROJECT_ROOT.
In development mode, PROJECT_ROOT is the repository root (parent of src/).
For deployed CLI tools, uncomment the appropriate platform block below.
Variants A use PROJECT_ROOT only; Variant C blocks also define DATA_DIR
and STATE_DIR (deploy_standards.md, section 07).

Usage:
    from src.config import (
        APP_NAME,
        APP_VERSION,
        CONFIG_PATH,
        ENV_PATH,
        PROJECT_ROOT,
        config,
    )

    db_server = config.get("db", "server")
    output_dir = Path(config.get("paths", "output_folder"))
"""

__all__ = ["APP_NAME", "APP_VERSION", "CONFIG_PATH", "ENV_PATH", "PROJECT_ROOT", "config"]

import configparser
import os  # noqa: F401 - used by the commented deploy blocks below
from pathlib import Path

from dotenv import load_dotenv

# Standard development mode: repository root (parent directory of src/)
PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent

# --- Deploy mode: Linux XDG ---
# _repo_root = Path(__file__).resolve().parent.parent
# if (_repo_root / ".git").exists():
#     PROJECT_ROOT = _repo_root
# else:
#     # expanduser() handles the default "~/.config"; custom XDG_CONFIG_HOME is already absolute
#     PROJECT_ROOT = (
#         Path(os.environ.get("XDG_CONFIG_HOME", "~/.config")).expanduser()
#         / "tool-name"
#     )

# --- Deploy mode: Windows AppData ---
# _repo_root = Path(__file__).resolve().parent.parent
# if (_repo_root / ".git").exists():
#     PROJECT_ROOT = _repo_root
# else:
#     PROJECT_ROOT = (
#         Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
#         / "tool-name"
#     )

# --- Deploy mode: Linux XDG (Variant C) ---
# Replaces both Variant A deploy blocks above when the tool uses Variant C
# (deploy_standards.md, section 07): versions live under DATA_DIR, state under
# STATE_DIR, and configuration stays under PROJECT_ROOT.
# Uncommenting a Variant C block also extends __all__ with DATA_DIR and STATE_DIR.
# _repo_root = Path(__file__).resolve().parent.parent
# if (_repo_root / ".git").exists():
#     PROJECT_ROOT = _repo_root
#     DATA_DIR = _repo_root / "data"
#     STATE_DIR = _repo_root / "data" / "state"
# else:
#     PROJECT_ROOT = (
#         Path(os.environ.get("XDG_CONFIG_HOME", "~/.config")).expanduser()
#         / "tool-name"
#     )
#     DATA_DIR = (
#         Path(os.environ.get("XDG_DATA_HOME", "~/.local/share")).expanduser()
#         / "tool-name"
#     )
#     STATE_DIR = (
#         Path(os.environ.get("XDG_STATE_HOME", "~/.local/state")).expanduser()
#         / "tool-name"
#     )

# --- Deploy mode: Windows AppData (Variant C) ---
# _repo_root = Path(__file__).resolve().parent.parent
# if (_repo_root / ".git").exists():
#     PROJECT_ROOT = _repo_root
#     DATA_DIR = _repo_root / "data"
#     STATE_DIR = _repo_root / "data" / "state"
# else:
#     PROJECT_ROOT = (
#         Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
#         / "tool-name"
#     )
#     DATA_DIR = (
#         Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
#         / "tool-name"
#     )
#     STATE_DIR = DATA_DIR / "state"

# Load .env secrets without overriding existing environment variables
ENV_PATH: Path = PROJECT_ROOT / ".env"
if ENV_PATH.exists():
    load_dotenv(ENV_PATH, override=False)

# Load config/config.ini
CONFIG_PATH: Path = PROJECT_ROOT / "config" / "config.ini"
config = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
if CONFIG_PATH.exists():
    config.read(CONFIG_PATH, encoding="utf-8")

APP_NAME: str = config.get("app", "name", fallback="")
APP_VERSION: str = config.get("app", "version", fallback="dev")
