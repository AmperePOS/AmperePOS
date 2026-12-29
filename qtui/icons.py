"""Ikony Qt6 dla AmperePOS (Windows AppUserModelID + Linux KDE Wayland)."""
from __future__ import annotations
import sys
from PySide6.QtGui import QIcon
from rtvpos.winicons import get_module_icon_png, install_linux_desktop_entry


def module_icon(key: str = "home") -> QIcon:
    try:
        return QIcon(str(get_module_icon_png(key, 128)))
    except Exception:
        return QIcon()


def apply_qt_window_id(widget, key: str):
    """Ustawia osobny AppUserModelID na Windows (brak grupowania okien na pasku zadań)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        hwnd = int(widget.winId())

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
        pv.vt = 31
        pv.pwszVal = f"AmperePOS.{key}"
        SetValue(store_ptr, ctypes.byref(PKEY_AppUserModel_ID), ctypes.byref(pv))
        Commit(store_ptr)
        Release(store_ptr)
    except Exception:
        pass


__all__ = ["module_icon", "apply_qt_window_id", "install_linux_desktop_entry"]
