"""Centralna konfiguracja wersji i katalogów danych użytkownika AmperePOS."""
from __future__ import annotations
import os
import shutil
import sys
from pathlib import Path

APP_NAME = "AmperePOS"
APP_VERSION = "0.1.0-beta.2"


def app_install_dir() -> Path:
    """Katalog instalacji programu (obok .exe lub katalog główny projektu)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def user_data_dir() -> Path:
    """Trwały katalog danych użytkownika (nie jest nadpisywany przy aktualizacjach)."""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        d = Path(base) / APP_NAME
    elif sys.platform == "darwin":
        d = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        d = Path(xdg) / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def certs_dir() -> Path:
    d = user_data_dir() / "certs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def backups_dir() -> Path:
    d = user_data_dir() / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def print_cache_dir() -> Path:
    d = user_data_dir() / "print_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def migrate_legacy_file(src: Path, dst: Path) -> bool:
    """Jednorazowo kopiuje stary plik do katalogu danych użytkownika (bez nadpisywania)."""
    if src.exists() and not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return True
    return False
