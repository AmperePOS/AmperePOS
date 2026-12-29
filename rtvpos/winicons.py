"""Ikony okien i paska zadań AmperePOS (Windows .ico + AppUserModelID, Linux/KDE Wayland PNG + .desktop)."""
from __future__ import annotations
import math
import struct
import sys
import zlib
from pathlib import Path

MODULE_COLORS = {
    "home": (56, 189, 248),       # sky (AmperePOS A)
    "sale": (34, 197, 94),        # green (koszyk)
    "products": (14, 165, 233),   # cyan-blue (paczka)
    "customers": (20, 184, 166),  # teal (ludzie)
    "orders": (245, 158, 11),     # amber (lista)
    "claims": (244, 63, 94),      # rose (klucz / serwis)
    "promos": (168, 85, 247),     # purple (metka / rabat)
    "sales": (59, 130, 246),      # blue (dokument)
    "audit": (148, 163, 184),     # slate (historia / zegar)
    "settings": (100, 116, 139),  # gray (zębatka)
}

ICON_VERSION = "v2"


def _icons_dir() -> Path:
    base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
    d = base / "icons"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _load_bold_font(size: int):
    from PIL import ImageFont
    for candidate in (
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/noto/NotoSans-Bold.ttf",
        "DejaVuSans-Bold.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _render_module_image(key: str, size: int):
    """Renderuje ostrą ikonę (4x supersampling) z rounded square + symbolem modułu."""
    from PIL import Image, ImageDraw

    ss = size * 4
    img = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    accent = MODULE_COLORS.get(key, MODULE_COLORS["home"])
    bg = (15, 23, 42, 255)
    pad = int(ss * 0.04)
    rad = int(ss * 0.22)
    bw = max(2, int(ss * 0.065))

    # Zaokrąglony kwadrat
    d.rounded_rectangle([pad, pad, ss - pad, ss - pad], radius=rad, fill=bg, outline=accent + (255,), width=bw)

    sw = max(2, int(ss * 0.068))  # grubość kreski ikony
    col = accent + (255,)

    def line(x1, y1, x2, y2):
        d.line([(ss * x1, ss * y1), (ss * x2, ss * y2)], fill=col, width=sw)

    def circle(cx, cy, r, fill=None, outline=col):
        d.ellipse([ss * (cx - r), ss * (cy - r), ss * (cx + r), ss * (cy + r)], fill=fill, outline=outline, width=sw)

    if key == "home":
        # Logo AmperePOS: duże, wyraziste "A" w zaokrąglonym kwadracie
        font = _load_bold_font(int(ss * 0.62))
        bbox = d.textbbox((0, 0), "A", font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        tx = (ss - tw) / 2 - bbox[0]
        ty = (ss - th) / 2 - bbox[1] - ss * 0.015
        d.text((tx, ty), "A", font=font, fill=col)

    elif key == "sale":
        # Koszyk zakupowy (shopping cart)
        line(0.20, 0.28, 0.30, 0.28)
        line(0.30, 0.28, 0.37, 0.62)
        line(0.37, 0.62, 0.74, 0.62)
        line(0.74, 0.62, 0.80, 0.38)
        line(0.32, 0.38, 0.80, 0.38)
        circle(0.41, 0.74, 0.055, fill=col, outline=None)
        circle(0.70, 0.74, 0.055, fill=col, outline=None)

    elif key == "products":
        # Paczka / pudełko (package)
        pts = [(0.50, 0.22), (0.76, 0.36), (0.76, 0.66), (0.50, 0.80), (0.24, 0.66), (0.24, 0.36)]
        d.polygon([(ss * x, ss * y) for x, y in pts], outline=col, width=sw)
        line(0.24, 0.36, 0.50, 0.50)
        line(0.76, 0.36, 0.50, 0.50)
        line(0.50, 0.50, 0.50, 0.80)

    elif key == "customers":
        # Osoba / klienci (user)
        circle(0.50, 0.36, 0.13)
        d.arc([ss * 0.25, ss * 0.54, ss * 0.75, ss * 0.94], start=180, end=360, fill=col, width=sw)

    elif key == "orders":
        # Lista / schowek (clipboard list)
        d.rounded_rectangle([ss * 0.26, ss * 0.25, ss * 0.74, ss * 0.79], radius=int(ss * 0.06), outline=col, width=sw)
        d.rounded_rectangle([ss * 0.39, ss * 0.19, ss * 0.61, ss * 0.29], radius=int(ss * 0.04), fill=bg, outline=col, width=sw)
        line(0.37, 0.42, 0.63, 0.42)
        line(0.37, 0.54, 0.63, 0.54)
        line(0.37, 0.66, 0.55, 0.66)

    elif key == "claims":
        # Klucz serwisowy (wrench / repair)
        line(0.30, 0.72, 0.60, 0.42)
        circle(0.67, 0.35, 0.12)
        d.ellipse([ss * 0.65, ss * 0.24, ss * 0.82, ss * 0.41], fill=bg)
        circle(0.30, 0.72, 0.055, fill=col, outline=None)

    elif key == "promos":
        # Metka rabatowa (tag)
        pts = [(0.24, 0.24), (0.52, 0.24), (0.78, 0.50), (0.50, 0.78), (0.24, 0.52)]
        d.polygon([(ss * x, ss * y) for x, y in pts], outline=col, width=sw)
        circle(0.38, 0.38, 0.045, fill=col, outline=None)

    elif key == "sales":
        # Dokument / faktura (file-text)
        d.rounded_rectangle([ss * 0.27, ss * 0.20, ss * 0.73, ss * 0.80], radius=int(ss * 0.05), outline=col, width=sw)
        line(0.37, 0.36, 0.63, 0.36)
        line(0.37, 0.49, 0.63, 0.49)
        line(0.37, 0.62, 0.55, 0.62)

    elif key == "audit":
        # Zegar / historia (clock)
        circle(0.50, 0.50, 0.27)
        line(0.50, 0.50, 0.50, 0.33)
        line(0.50, 0.50, 0.63, 0.58)

    elif key == "settings":
        # Zębatka (settings gear)
        for i in range(8):
            ang = i * math.pi / 4
            x1 = 0.50 + math.cos(ang) * 0.20
            y1 = 0.50 + math.sin(ang) * 0.20
            x2 = 0.50 + math.cos(ang) * 0.30
            y2 = 0.50 + math.sin(ang) * 0.30
            line(x1, y1, x2, y2)
        circle(0.50, 0.50, 0.20, fill=bg, outline=col)
        circle(0.50, 0.50, 0.08, fill=bg, outline=col)

    return img.resize((size, size), Image.Resampling.LANCZOS)


def _fallback_png_bytes(size: int, accent: tuple[int, int, int]) -> bytes:
    """Prosty fallback PNG bez Pillow."""
    ar, ag, ab = accent
    pixels = bytearray()
    for y in range(size):
        pixels.append(0)
        for x in range(size):
            nx, ny = x / (size - 1), y / (size - 1)
            r_in = 0.22
            dx = max(0, r_in - nx, nx - (1 - r_in))
            dy = max(0, r_in - ny, ny - (1 - r_in))
            if dx * dx + dy * dy > r_in * r_in:
                pixels.extend((0, 0, 0, 0))
            elif nx < 0.10 or nx > 0.90 or ny < 0.10 or ny > 0.90:
                pixels.extend((ar, ag, ab, 255))
            else:
                pixels.extend((15, 23, 42, 255))
    raw = zlib.compress(bytes(pixels), 9)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")


def _make_ico(path: Path, key: str):
    try:
        base_img = _render_module_image(key, 256)
        base_img.save(path, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    except Exception:
        accent = MODULE_COLORS.get(key, MODULE_COLORS["home"])
        pngs = [_fallback_png_bytes(s, accent) for s in (16, 32, 48)]
        header = struct.pack("<HHH", 0, 1, len(pngs))
        offset = 6 + 16 * len(pngs)
        entries = b""
        for s, data in zip((16, 32, 48), pngs):
            entries += struct.pack("<BBBBHHII", s, s, 0, 0, 1, 32, len(data), offset)
            offset += len(data)
        path.write_bytes(header + entries + b"".join(pngs))


def get_module_icon(key: str) -> Path:
    path = _icons_dir() / f"{key}_{ICON_VERSION}.ico"
    if not path.exists():
        _make_ico(path, key)
    return path


def get_module_icon_png(key: str, size: int = 128) -> Path:
    path = _icons_dir() / f"{key}_{ICON_VERSION}.png"
    if not path.exists():
        try:
            _render_module_image(key, size).save(path, format="PNG")
        except Exception:
            path.write_bytes(_fallback_png_bytes(size, MODULE_COLORS.get(key, MODULE_COLORS["home"])))
    return path


def apply_window_icon(win, key: str = "home"):
    """Ustawia ikonę okna na Windows (.ico) oraz Linux/KDE Wayland/X11 (iconphoto PNG)."""
    if sys.platform == "win32":
        try:
            win.iconbitmap(str(get_module_icon(key)))
        except Exception:
            pass
        return
    try:
        import tkinter as tk

        png_path = get_module_icon_png(key, 128)
        img = tk.PhotoImage(master=win, file=str(png_path))
        win.iconphoto(key == "home", img)
        win._icon_photo_ref = img
    except Exception:
        pass


def install_linux_desktop_entry():
    """Tworzy plik .desktop i ikonę hicolor dla poprawnej ikony na pasku zadań KDE Plasma (Wayland)."""
    if not sys.platform.startswith("linux"):
        return
    try:
        home = Path.home()
        icon_dir = home / ".local" / "share" / "icons" / "hicolor" / "256x256" / "apps"
        app_dir_local = home / ".local" / "share" / "applications"
        icon_dir.mkdir(parents=True, exist_ok=True)
        app_dir_local.mkdir(parents=True, exist_ok=True)

        icon_dst = icon_dir / "amperepos.png"
        try:
            _render_module_image("home", 256).save(icon_dst, format="PNG")
        except Exception:
            icon_dst.write_bytes(_fallback_png_bytes(256, MODULE_COLORS["home"]))

        if getattr(sys, "frozen", False):
            exec_cmd = f'"{Path(sys.executable).resolve()}"'
        else:
            main_py = Path(__file__).resolve().parent.parent / "main.py"
            exec_cmd = f'"{sys.executable}" "{main_py}"'

        desktop_path = app_dir_local / "amperepos.desktop"
        desktop_content = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=AmperePOS\n"
            "Comment=System POS dla sklepu RTV\n"
            f"Exec={exec_cmd}\n"
            "Icon=amperepos\n"
            "Terminal=false\n"
            "Categories=Office;Finance;\n"
            "StartupWMClass=amperepos\n"
        )
        desktop_path.write_text(desktop_content, encoding="utf-8")
    except Exception:
        pass


def set_window_app_id(win, app_id: str):
    """Ustawia osobny AppUserModelID dla danego okna (Windows nie grupuje go na pasku zadań)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        hwnd = int(win.winfo_id())
        parent = ctypes.windll.user32.GetParent(hwnd)
        if parent:
            hwnd = parent

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        class PROPERTYKEY(ctypes.Structure):
            _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]

        class PROPVARIANT(ctypes.Structure):
            _fields_ = [
                ("vt", wintypes.USHORT),
                ("wReserved1", wintypes.USHORT),
                ("wReserved2", wintypes.USHORT),
                ("wReserved3", wintypes.USHORT),
                ("pwszVal", wintypes.LPWSTR),
                ("pad", ctypes.c_ulonglong),
            ]

        IID_IPropertyStore = GUID(
            0x886D8EEB, 0x8CF2, 0x4446,
            (ctypes.c_ubyte * 8)(0x8D, 0x02, 0xCD, 0xBA, 0x1D, 0xBD, 0xCF, 0x99),
        )
        PKEY_AppUserModel_ID = PROPERTYKEY(
            GUID(0x9F4C2855, 0x9F79, 0x4B39, (ctypes.c_ubyte * 8)(0xA8, 0xD0, 0xE1, 0xD4, 0x2D, 0xE1, 0xD5, 0xF3)),
            5,
        )

        store_ptr = ctypes.c_void_p()
        hr = ctypes.windll.shell32.SHGetPropertyStoreForWindow(
            wintypes.HWND(hwnd), ctypes.byref(IID_IPropertyStore), ctypes.byref(store_ptr)
        )
        if hr != 0 or not store_ptr.value:
            return

        vtbl = ctypes.cast(store_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        SetValue = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT))(vtbl[6])
        Commit = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtbl[7])
        Release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])

        pv = PROPVARIANT()
        pv.vt = 31  # VT_LPWSTR
        pv.pwszVal = app_id
        SetValue(store_ptr, ctypes.byref(PKEY_AppUserModel_ID), ctypes.byref(pv))
        Commit(store_ptr)
        Release(store_ptr)
    except Exception:
        pass
