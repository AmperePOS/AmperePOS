"""Wspólny helper do cache'owania i natychmiastowego drukowania dokumentów (lub Zapisz jako PDF)."""
from __future__ import annotations
import hashlib
import sys
import tempfile
import time
import webbrowser
from pathlib import Path

_AUTOPRINT_SNIPPET = """
<style>
  .no-print {
    display: flex; justify-content: flex-end; gap: 8px;
    padding: 8px 12px; margin-bottom: 12px;
    border-bottom: 1px solid #000; background: #fff; font-family: Arial, sans-serif;
  }
  .no-print button {
    border: 1px solid #000; background: #fff; color: #000;
    padding: 6px 14px; font-size: 12px; font-weight: 700; cursor: pointer;
  }
  .no-print button:hover { background: #000; color: #fff; }
  @media print { .no-print { display: none !important; } }
</style>
<div class="no-print">
  <button onclick="window.print()">Drukuj / Zapisz jako PDF</button>
  <button onclick="window.close()">Zamknij</button>
</div>
<script>
  window.addEventListener('load', function () {
    setTimeout(function () { try { window.print(); } catch (e) {} }, 350);
  });
</script>
"""


def print_cache_dir() -> Path:
    """Katalog cache wydruków w trwałym katalogu danych użytkownika."""
    try:
        from .config import print_cache_dir as _cfg_print_cache_dir
        return _cfg_print_cache_dir()
    except Exception:
        d = Path(tempfile.gettempdir()) / "amperepos_print"
        d.mkdir(parents=True, exist_ok=True)
        return d


def cleanup_print_cache(max_age_days: int = 30) -> int:
    """Usuwa z cache pliki starsze niż max_age_days dni. Zwraca liczbę usuniętych plików."""
    removed = 0
    cutoff = time.time() - max_age_days * 86400
    d = print_cache_dir()
    for p in list(d.iterdir()):
        try:
            if p.is_file() and p.stat().st_mtime < cutoff:
                p.unlink(missing_ok=True)
                removed += 1
        except Exception:
            continue
    return removed


def clear_print_cache() -> tuple[int, int]:
    """Usuwa wszystkie pliki z cache wydruku. Zwraca (liczba_plików, zwolnione_bajty)."""
    removed = 0
    freed = 0
    d = print_cache_dir()
    for p in list(d.iterdir()):
        try:
            if p.is_file():
                freed += p.stat().st_size
                p.unlink(missing_ok=True)
                removed += 1
        except Exception:
            continue
    return removed, freed


def inject_autoprint(html: str, enabled: bool = True) -> str:
    """Wstawia pasek drukowania i automatyczne wywołanie window.print() (do PDF/drukarki)."""
    if not enabled or "no-print" in html:
        return html
    if "<body>" in html:
        return html.replace("<body>", "<body>\n" + _AUTOPRINT_SNIPPET, 1)
    if "<body " in html:
        idx = html.find(">", html.find("<body "))
        if idx != -1:
            return html[: idx + 1] + "\n" + _AUTOPRINT_SNIPPET + html[idx + 1 :]
    return html + _AUTOPRINT_SNIPPET


def open_for_print(filename: str, content: str, auto_print: bool = True) -> Path:
    """Otwiera dokument w oknie drukowania; jeśli zawartość (hash SHA-256) się nie zmieniła, używa istniejącego pliku."""
    d = print_cache_dir()
    safe_name = filename.replace("/", "_").replace("\\", "_")
    if not safe_name.lower().endswith(".html"):
        safe_name += ".html"
    out = d / safe_name
    hash_file = d / (safe_name + ".sha256")

    final_html = inject_autoprint(content, enabled=auto_print)
    digest = hashlib.sha256(final_html.encode("utf-8")).hexdigest()

    # Ponowne użycie istniejącego pliku, gdy treść jest identyczna
    if out.exists() and hash_file.exists():
        try:
            if hash_file.read_text(encoding="utf-8").strip() == digest:
                webbrowser.open(out.as_uri())
                return out
        except Exception:
            pass

    out.write_text(final_html, encoding="utf-8")
    try:
        hash_file.write_text(digest, encoding="utf-8")
    except Exception:
        pass
    try:
        webbrowser.open(out.as_uri())
    except Exception:
        pass
    return out


def save_and_maybe_open(path: Path, content: str, auto_print: bool = True, open_browser: bool = True) -> Path:
    """Zachowana funkcja pomocnicza dla jawnego zapisu do pliku."""
    final_content = inject_autoprint(content, enabled=auto_print) if path.suffix.lower() == ".html" else content
    path.write_text(final_content, encoding="utf-8")
    if open_browser and auto_print and path.suffix.lower() == ".html":
        try:
            webbrowser.open(path.as_uri())
        except Exception:
            pass
    return path
