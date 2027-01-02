"""Mobilny skaner kodow (HTTPS serwer dla telefonu/tabletu w sieci lokalnej)."""
from __future__ import annotations
import ipaddress
import json
import socket
import ssl
import sys
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from .config import app_install_dir, certs_dir, migrate_legacy_file


def app_dir() -> Path:
    return app_install_dir()


def _cert_paths() -> tuple[Path, Path, Path, Path]:
    """Zwraca ścieżki (ca_cert, ca_key, srv_cert, srv_key) w trwałym katalogu użytkownika."""
    cdir = certs_dir()
    base = app_install_dir()
    # Jednorazowa migracja starych certyfikatów z katalogu programu
    for name in ("rtvpos_ca.crt", "rtvpos_ca.key", "keypad_cert.pem", "keypad_key.pem"):
        migrate_legacy_file(base / name, cdir / name)
    return (
        cdir / "rtvpos_ca.crt",
        cdir / "rtvpos_ca.key",
        cdir / "keypad_cert.pem",
        cdir / "keypad_key.pem",
    )


def public_ca_path() -> Path:
    """Zwraca ścieżkę do publicznego certyfikatu CA (bez klucza prywatnego)."""
    ca_cert_path, _, _, _ = _cert_paths()
    return ca_cert_path


def list_local_ips() -> list[str]:
    """Zwraca listę wszystkich lokalnych adresów IPv4 (główny LAN na początku)."""
    found: list[str] = []
    # 1. Domyślna trasa wyjściowa (działa także w sieci LAN bez internetu)
    for probe in ("8.8.8.8", "10.255.255.255"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.3)
            s.connect((probe, 80))
            ip = s.getsockname()[0]
            s.close()
            if ip and not ip.startswith(("127.", "169.254.")) and ip not in found:
                found.append(ip)
        except Exception:
            pass
    # 2. Pozostałe interfejsy (Ethernet, Wi-Fi itp.)
    try:
        for res in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = res[4][0]
            if ip and not ip.startswith(("127.", "169.254.")) and ip not in found:
                found.append(ip)
    except Exception:
        pass
    # VirtualBox Host-Only (192.168.56.x) zawsze na koniec, żeby nie nadpisywał prawdziwego LAN
    found.sort(key=lambda a: (a.startswith("192.168.56."), a.startswith("172.17."), a.startswith("172.18.")))
    return found or ["127.0.0.1"]


def local_ip() -> str:
    return list_local_ips()[0]


def type_text_windows(text: str, press_enter: bool = False):
    """Wpisuje tekst jak fizyczna klawiatura (HID) do aktywnego okna na Windows."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    INPUT_KEYBOARD = 1
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_UNICODE = 0x0004
    VK_RETURN = 0x0D

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
        ]

    class INPUT_UNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", INPUT_UNION)]

    events = []
    for ch in text:
        code = ord(ch)
        events.append(INPUT(type=INPUT_KEYBOARD, u=INPUT_UNION(ki=KEYBDINPUT(0, code, KEYEVENTF_UNICODE, 0, None))))
        events.append(INPUT(type=INPUT_KEYBOARD, u=INPUT_UNION(ki=KEYBDINPUT(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, None))))
    if press_enter:
        events.append(INPUT(type=INPUT_KEYBOARD, u=INPUT_UNION(ki=KEYBDINPUT(VK_RETURN, 0, 0, 0, None))))
        events.append(INPUT(type=INPUT_KEYBOARD, u=INPUT_UNION(ki=KEYBDINPUT(VK_RETURN, 0, KEYEVENTF_KEYUP, 0, None))))

    arr = (INPUT * len(events))(*events)
    user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))


def ensure_cert(ip: str, force_regen: bool = False) -> tuple[Path, Path] | None:
    """Tworzy lokalne Root CA (rtvpos_ca.crt) i podpisany nim certyfikat HTTPS serwera."""
    ca_cert_path, ca_key_path, cert_path, key_path = _cert_paths()
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

        now = datetime.now(timezone.utc)
        hostname = ""
        try:
            hostname = socket.gethostname().strip()
        except Exception:
            hostname = ""

        # 1. Lokalne Root CA (generowane raz w katalogu użytkownika, nie nadpisywane przy aktualizacjach)
        if ca_cert_path.exists() and ca_key_path.exists():
            ca_key = serialization.load_pem_private_key(ca_key_path.read_bytes(), password=None)
            ca_cert = x509.load_pem_x509_certificate(ca_cert_path.read_bytes())
        else:
            ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "AmperePOS Local CA")])
            ca_cert = (
                x509.CertificateBuilder()
                .subject_name(ca_name)
                .issuer_name(ca_name)
                .public_key(ca_key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(days=1))
                .not_valid_after(now + timedelta(days=3650))
                .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
                .add_extension(
                    x509.KeyUsage(
                        digital_signature=True, content_commitment=False, key_encipherment=False,
                        data_encipherment=False, key_agreement=False, key_cert_sign=True,
                        crl_sign=True, encipher_only=False, decipher_only=False,
                    ),
                    critical=True,
                )
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
                .sign(ca_key, hashes.SHA256())
            )
            ca_key_path.write_bytes(
                ca_key.private_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PrivateFormat.TraditionalOpenSSL,
                    encryption_algorithm=serialization.NoEncryption(),
                )
            )
            ca_cert_path.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))

        # 2. Sprawdź, czy istniejący certyfikat serwera jest podpisany przez nasze CA, ważny i zawiera wszystkie bieżące IP LAN
        all_ips = list_local_ips()
        if ip and ip not in all_ips:
            all_ips.insert(0, ip)
        required_ips = {a for a in all_ips if a != "127.0.0.1"} | {ip}
        need_new_srv = force_regen
        if not need_new_srv and cert_path.exists() and key_path.exists():
            try:
                old_cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
                san_ext = old_cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
                ips = {str(a) for a in san_ext.get_values_for_type(x509.IPAddress)}
                valid_until = (
                    old_cert.not_valid_after_utc
                    if hasattr(old_cert, "not_valid_after_utc")
                    else old_cert.not_valid_after.replace(tzinfo=timezone.utc)
                )
                if old_cert.issuer == ca_cert.subject and required_ips.issubset(ips) and valid_until > (now + timedelta(days=7)):
                    need_new_srv = False
                else:
                    need_new_srv = True
            except Exception:
                need_new_srv = True
        elif not cert_path.exists() or not key_path.exists():
            need_new_srv = True

        if need_new_srv:
            srv_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            srv_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, ip)])
            san = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            if hostname and hostname.lower() != "localhost":
                san.append(x509.DNSName(hostname))
            seen_ips = {"127.0.0.1"}
            for cand_ip in all_ips:
                if cand_ip in seen_ips:
                    continue
                try:
                    san.append(x509.IPAddress(ipaddress.ip_address(cand_ip)))
                    seen_ips.add(cand_ip)
                except ValueError:
                    pass
            srv_cert = (
                x509.CertificateBuilder()
                .subject_name(srv_name)
                .issuer_name(ca_cert.subject)
                .public_key(srv_key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(days=1))
                .not_valid_after(now + timedelta(days=397))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(
                    x509.KeyUsage(
                        digital_signature=True, content_commitment=False, key_encipherment=True,
                        data_encipherment=False, key_agreement=False, key_cert_sign=False,
                        crl_sign=False, encipher_only=False, decipher_only=False,
                    ),
                    critical=True,
                )
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .add_extension(x509.SubjectAlternativeName(san), critical=False)
                .add_extension(
                    x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
                    critical=False,
                )
                .sign(ca_key, hashes.SHA256())
            )
            key_path.write_bytes(
                srv_key.private_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PrivateFormat.TraditionalOpenSSL,
                    encryption_algorithm=serialization.NoEncryption(),
                )
            )
            cert_path.write_bytes(srv_cert.public_bytes(serialization.Encoding.PEM))
        return cert_path, key_path
    except Exception:
        return None


HTML_PAGE = """<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<meta name="theme-color" content="#0b1120">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<link rel="manifest" href="/manifest.json">
<link rel="apple-touch-icon" href="/icon-192.png">
<meta name="mobile-web-app-capable" content="yes">
<title>AmperePOS - Skaner</title>
<script defer src="https://unpkg.com/@zxing/library@0.21.3/umd/index.min.js"></script>
<style>
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; touch-action: manipulation; }
  body { margin: 0; font-family: system-ui, -apple-system, Segoe UI, sans-serif; background: #0b1120; color: #f8fafc; padding: 12px 12px 96px; max-width: 500px; margin-left: auto; margin-right: auto; }
  h1 { font-size: 18px; margin: 0 0 10px; color: #38bdf8; display: flex; justify-content: space-between; align-items: center; }
  .badge { font-size: 11px; padding: 3px 8px; border-radius: 999px; background: #052e16; color: #4ade80; border: 1px solid #166534; font-weight: 700; }
  .card { background: #131c31; border: 1px solid #263449; border-radius: 14px; padding: 12px; margin-bottom: 10px; box-shadow: 0 6px 20px rgba(0,0,0,0.28); }
  .row { display: flex; gap: 8px; }
  input[type="text"], input:not([type]) { flex: 1; padding: 11px 12px; border-radius: 10px; border: 1px solid #334155; background: #0b1120; color: #f8fafc; font-size: 15px; outline: none; }
  input:focus { border-color: #38bdf8; }
  button { border: 1px solid rgba(255,255,255,0.12); border-radius: 12px; padding: 12px 14px; color: #fff; font-weight: 700; font-size: 14px; cursor: pointer; transition: transform 0.08s ease, filter 0.12s ease; }
  button:active { filter: brightness(0.88); transform: scale(0.96); }
  .seg { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; margin-bottom: 12px; }
  .seg button { background: #0f172a; color: #cbd5e1; padding: 13px 8px; font-size: 14px; border: 1px solid #334155; }
  .seg button.active { background: #0ea5e9; color: #fff; border-color: #38bdf8; }
  .qty-row { display: flex; gap: 8px; align-items: center; margin-bottom: 12px; font-size: 14px; color: #94a3b8; }
  .qty-row button { flex: 1; padding: 12px 6px; background: #1e293b; color: #e2e8f0; font-size: 14px; }
  .qty-row button.active { background: #22c55e; color: #052e16; }
  #scanBox { position: relative; width: 100%; max-width: 310px; aspect-ratio: 1 / 1; border-radius: 14px; overflow: hidden; margin: 10px auto 0; display: none; background: #000; border: 2px solid #263449; }
  #video { width: 100%; height: 100%; object-fit: cover; display: block; }
  .reticle { position: absolute; width: 68%; height: 68%; left: 16%; top: 16%; border: 3px solid #64748b; border-radius: 14px; box-shadow: 0 0 0 9999px rgba(0,0,0,0.48); pointer-events: none; transition: border-color 0.12s ease, box-shadow 0.12s ease; }
  .reticle::after { content: ""; position: absolute; left: 8%; right: 8%; top: 50%; height: 2px; background: #94a3b8; opacity: 0.45; transition: all 0.12s ease; }
  .reticle.armed { border-color: #22c55e; border-width: 4px; box-shadow: 0 0 0 9999px rgba(0,0,0,0.32), 0 0 22px rgba(34,197,94,0.55) inset; }
  .reticle.armed::after { height: 3px; background: #ef4444; box-shadow: 0 0 12px #ef4444; opacity: 1; }
  .mode-chip { font-size: 11px; padding: 3px 8px; border-radius: 999px; background: #1e293b; color: #38bdf8; border: 1px solid #334155; font-weight: 700; }
  .menu-backdrop { display: none; position: fixed; inset: 0; background: rgba(2,6,23,0.68); z-index: 40; }
  .menu-backdrop.open { display: block; }
  .menu-drawer { display: none; position: fixed; top: 0; left: 0; right: 0; max-width: 500px; margin: 0 auto; background: #131c31; border-bottom: 2px solid #263449; border-radius: 0 0 18px 18px; padding: 14px 14px 18px; z-index: 50; box-shadow: 0 18px 40px rgba(0,0,0,0.55); max-height: 88vh; overflow-y: auto; }
  .menu-drawer.open { display: block; }
  .menu-sec { font-size: 11px; color: #94a3b8; text-transform: uppercase; font-weight: 800; letter-spacing: 0.8px; margin: 12px 0 6px; }
  .menu-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .menu-link { display: block; text-align: center; text-decoration: none; background: #1e293b; color: #f8fafc; border: 1px solid #334155; padding: 12px 10px; border-radius: 12px; font-size: 13px; font-weight: 700; }
  #triggerBtn { flex: 3; height: 64px; background: #0ea5e9; color: #fff; font-size: 19px; letter-spacing: 1px; border-radius: 16px; }
  #triggerBtn.armed { background: #22c55e; color: #052e16; box-shadow: 0 0 20px rgba(34,197,94,0.45); }
  #torchBtn { flex: 1; height: 64px; background: #334155; font-size: 13px; border-radius: 16px; padding: 8px; }
  #status { font-size: 15px; color: #4ade80; min-height: 22px; margin-bottom: 10px; text-align: center; font-weight: 700; padding: 10px 12px; border-radius: 10px; background: #0b1120; border: 1px solid #1e293b; }
  #confirmBox { display: none; margin-top: 10px; padding: 12px; border-radius: 12px; background: #0f172a; border: 2px solid #f59e0b; text-align: center; }
  #confirmCode { font-family: monospace; font-size: 20px; font-weight: 700; color: #fbbf24; margin: 6px 0 12px; word-break: break-all; }
  .hist-title { font-size: 11px; color: #64748b; text-transform: uppercase; font-weight: 700; margin-bottom: 6px; }
  .hist-item { display: flex; justify-content: space-between; font-size: 13px; padding: 8px 4px; border-bottom: 1px solid #1e293b; gap: 8px; cursor: pointer; }
  .hist-item:active { background: #1e293b; border-radius: 6px; }
  .hist-item:last-child { border-bottom: none; }
  .dock { position: fixed; left: 0; right: 0; bottom: 0; background: rgba(11,17,32,0.96); backdrop-filter: blur(8px); border-top: 1px solid #263449; padding: 10px 12px calc(10px + env(safe-area-inset-bottom)); }
  .dock-inner { max-width: 500px; margin: 0 auto; display: flex; gap: 8px; }
  .ok { color: #4ade80; }
  .err { color: #f87171; }
  .warn { color: #fbbf24; }
</style>
</head>
<body>
  <h1>
    <span style="display:flex;gap:8px;align-items:center">AmperePOS <span class="mode-chip" id="modeChip">Do kasy</span></span>
    <span style="display:flex;gap:6px;align-items:center">
      <span class="badge" id="connBadge">ONLINE</span>
      <button id="menuBtn" onclick="toggleMenu(true)" style="padding:7px 12px;font-size:16px;background:#1e293b;border-radius:10px;border:1px solid #334155">☰</button>
    </span>
  </h1>

  <div class="menu-backdrop" id="menuBackdrop" onclick="toggleMenu(false)"></div>
  <div class="menu-drawer" id="menuDrawer">
    <div class="row" style="align-items:center;justify-content:space-between;margin-bottom:4px">
      <span style="font-size:16px;font-weight:800;color:#38bdf8">Menu skanera</span>
      <button onclick="toggleMenu(false)" style="padding:6px 12px;background:#334155;font-size:13px">✕</button>
    </div>

    <div class="menu-sec">Tryb pracy</div>
    <div class="seg" style="grid-template-columns:repeat(3,1fr);margin-bottom:6px">
      <button id="m_pos" class="active" onclick="setMode('pos');toggleMenu(false)">Do kasy</button>
      <button id="m_check" onclick="setMode('check');toggleMenu(false)">Sprawdź</button>
      <button id="m_kb" onclick="setMode('kb');toggleMenu(false)">Klawiatura</button>
    </div>

    <div id="qtyRow" class="qty-row" style="margin-top:6px;margin-bottom:4px">
      <span>Ilość:</span>
      <button id="q1" class="active" onclick="setQty(1)">x1</button>
      <button id="q2" onclick="setQty(2)">x2</button>
      <button id="q3" onclick="setQty(3)">x3</button>
      <button id="q5" onclick="setQty(5)">x5</button>
    </div>

    <div class="menu-sec">Kasa i terminal</div>
    <div class="card" style="margin-bottom:6px;padding:10px 12px;background:#0b1120">
      <div style="color:#94a3b8;font-size:11px;font-weight:700">PILOT KASY • <span id="scanCount">0</span> skanów</div>
      <div id="cartSummary" style="font-weight:800;color:#f8fafc;margin:2px 0 8px">Koszyk: 0 poz. • 0,00 zł</div>
      <div class="menu-grid">
        <button style="background:#22c55e;color:#052e16;padding:12px 8px" onclick="triggerPay();toggleMenu(false)">Płać (F5)</button>
        <a href="/terminal?from=scanner" class="menu-link" style="background:#0284c7;border-color:#38bdf8">Terminal płatniczy</a>
      </div>
    </div>

    <div class="menu-sec">Więcej</div>
    <div class="menu-grid">
      <button style="background:#1e293b;border:1px solid #334155" onclick="toggleHistory();toggleMenu(false)">Historia skanów</button>
      <a href="/ca.crt" class="menu-link">Certyfikat CA</a>
      <button id="installBtn" onclick="installPwa();toggleMenu(false)" style="display:none;background:#0284c7">Zainstaluj aplikację</button>
      <button style="background:#7f1d1d;color:#fee2e2;border-color:#991b1b" onclick="unpair();toggleMenu(false)">Rozparuj</button>
    </div>
  </div>

  <div class="card" id="pairCard" style="display:none;text-align:center">
    <div style="font-size:16px;font-weight:700;color:#38bdf8;margin-bottom:6px">Parowanie skanera</div>
    <div style="font-size:13px;color:#94a3b8;margin-bottom:12px">Wpisz 6-cyfrowy kod parowania z zakładki Ustawienia w AmperePOS:</div>
    <input id="pairPin" type="text" inputmode="numeric" maxlength="10" placeholder="np. 482910" style="text-align:center;font-size:22px;letter-spacing:4px;font-family:monospace;width:100%;margin-bottom:10px" onkeydown="if(event.key==='Enter')doPair()">
    <button style="width:100%;background:#22c55e;color:#052e16;padding:14px;font-size:16px" onclick="doPair()">Sparuj urządzenie</button>
    <div id="pairErr" style="color:#f87171;font-size:13px;margin-top:8px;min-height:18px"></div>
    <div style="margin-top:8px"><a href="/ca.crt" style="font-size:12px;color:#38bdf8;text-decoration:none">Pobierz certyfikat CA (tryb aplikacji w Brave)</a></div>
  </div>

  <div class="card" id="mainCard">
    <div id="status">Naciśnij SKANUJ, aby zeskanować kod</div>
    <div id="serialBanner" style="display:none;background:#0c4a6e;color:#e0f2fe;border:1px solid #38bdf8;border-radius:10px;padding:8px 10px;font-size:13px;font-weight:700;text-align:center;margin-bottom:8px"></div>
    <div id="bulkBar" style="display:none;gap:8px;align-items:center;justify-content:space-between;background:#0f172a;border:1px solid #334155;border-radius:10px;padding:8px 10px;margin-bottom:8px">
      <div id="bulkInfo" style="font-size:12px;font-weight:700;color:#cbd5e1">Dostawa • masowe WYŁ.</div>
      <button id="bulkToggleBtn" style="padding:7px 12px;font-size:12px;background:#1e293b;border-color:#38bdf8" onclick="toggleBulkRestock()">Włącz masowe</button>
    </div>

    <div class="row" style="margin-bottom:8px">
      <button id="camMainBtn" style="flex:1;padding:10px 12px;font-size:13px;background:#1e293b;border-color:#38bdf8" onclick="toggleCamera()">📷 Włącz kamerę</button>
    </div>

    <div id="scanBox">
      <video id="video" playsinline muted autoplay></video>
      <div class="reticle" id="reticle"></div>
    </div>

    <div class="row" style="margin-top:10px">
      <input id="code" type="text" placeholder="Wpisz kod produktu / EAN / SKU..." onkeydown="if(event.key==='Enter')sendManual()">
      <button style="background:#22c55e;color:#052e16" onclick="sendManual()">OK</button>
    </div>

    <div id="confirmBox">
      <div style="font-size:13px;color:#94a3b8">Zatwierdź wpisanie kodu na PC:</div>
      <div id="confirmCode"></div>
      <div class="row">
        <button style="flex:1;background:#22c55e;color:#052e16" onclick="confirmSend()">Zatwierdź</button>
        <button style="flex:1;background:#475569" onclick="cancelSend()">Odrzuć</button>
      </div>
    </div>
  </div>

  <div class="card" id="histCard" style="display:none">
    <div class="hist-title">Ostatnie skany (dotknij, aby wysłać ponownie)</div>
    <div id="histList"></div>
  </div>

  <div class="dock">
    <div class="dock-inner">
      <button id="undoBtn" style="flex:1;height:64px;background:#334155;font-size:13px;border-radius:16px;padding:8px;opacity:0.45" onclick="undoLastScan()" disabled>↩ Cofnij</button>
      <button id="triggerBtn" onclick="pullTrigger()">SKANUJ</button>
      <button id="torchBtn" onclick="toggleTorch()">Latarka</button>
    </div>
  </div>

<script>
let stream = null;
let zxingReader = null;
let scanTimer = null;
let scanning = false;
let pendingCode = null;
let lastCode = '';
let lastTs = 0;
let torchOn = false;
let mode = 'pos';
let qty = 1;
const SCAN_COOLDOWN_MS = 2500;
const historyItems = [];

let scannerPin = localStorage.getItem('rtvpos_scanner_pin') || '';

function applyPairState(paired) {
  document.getElementById('pairCard').style.display = paired ? 'none' : 'block';
  document.getElementById('mainCard').style.display = paired ? 'block' : 'none';
  document.querySelector('.dock').style.display = paired ? 'block' : 'none';
  if (!paired) {
    stopScan();
    document.getElementById('histCard').style.display = 'none';
  }
}

async function doPair() {
  const code = document.getElementById('pairPin').value.trim();
  const errEl = document.getElementById('pairErr');
  errEl.textContent = '';
  if (!code) { errEl.textContent = 'Wpisz kod parowania'; return; }
  try {
    const r = await fetch('/api/pair', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({pin: code})
    });
    const d = await r.json();
    if (!r.ok || !d.ok) { errEl.textContent = d.error || 'Błędny kod parowania'; return; }
    scannerPin = code;
    localStorage.setItem('rtvpos_scanner_pin', code);
    document.getElementById('pairPin').value = '';
    applyPairState(true);
    setStatus('Urządzenie sparowane');
  } catch (e) {
    errEl.textContent = 'Błąd połączenia z kasą';
  }
}

function unpair() {
  scannerPin = '';
  localStorage.removeItem('rtvpos_scanner_pin');
  applyPairState(false);
}

if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(() => {});
}

(async function autoPairFromUrl() {
  const params = new URLSearchParams(location.search);
  const urlPin = (params.get('pin') || '').trim();
  if (urlPin) {
    try {
      const r = await fetch('/api/pair', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({pin: urlPin})
      });
      const d = await r.json();
      if (r.ok && d.ok) {
        scannerPin = urlPin;
        localStorage.setItem('rtvpos_scanner_pin', urlPin);
        try { history.replaceState({}, '', location.pathname); } catch (e) {}
        applyPairState(true);
        setStatus('Sparowano automatycznie z kodem QR');
        return;
      }
    } catch (e) {}
  }
  applyPairState(Boolean(scannerPin));
})();

let scanCounter = 0;
let serialModeActive = false;
let triggerArmed = false;
let bulkRestock = false;
let bulkCount = 0;
let bulkQty = 0;
let currentContext = 'pos';
let camTimeoutSec = 30;
let camIdleTimer = null;
const undoStack = [];

function resetCamIdleTimer() {
  if (camIdleTimer) { clearTimeout(camIdleTimer); camIdleTimer = null; }
  if (!scanning || !camTimeoutSec || camTimeoutSec <= 0) return;
  camIdleTimer = setTimeout(() => {
    if (scanning) {
      stopScan();
      setStatus(`Kamera wyłączona po ${camTimeoutSec} s bezczynności`);
    }
  }, camTimeoutSec * 1000);
}

function updateUndoBtn() {
  const b = document.getElementById('undoBtn');
  if (!b) return;
  const has = undoStack.length > 0;
  b.disabled = !has;
  b.style.opacity = has ? '1' : '0.45';
  b.style.background = has ? '#92400e' : '#334155';
  b.textContent = has ? `↩ Cofnij (${undoStack.length})` : '↩ Cofnij';
}

function updateBulkUI() {
  const bar = document.getElementById('bulkBar');
  const tbtn = document.getElementById('bulkToggleBtn');
  const info = document.getElementById('bulkInfo');
  const isDelivery = (currentContext === 'delivery');
  if (bar) bar.style.display = isDelivery ? 'flex' : 'none';
  if (tbtn) {
    tbtn.textContent = bulkRestock ? 'Wyłącz masowe' : 'Włącz masowe';
    tbtn.style.background = bulkRestock ? '#065f46' : '#1e293b';
    tbtn.style.borderColor = bulkRestock ? '#22c55e' : '#38bdf8';
  }
  if (info) {
    info.textContent = bulkRestock
      ? `MASOWE WŁ. • ${bulkCount} sk. / ${bulkQty} szt.`
      : 'Dostawa • pojedynczy skan';
  }
}

function toggleBulkRestock() {
  bulkRestock = !bulkRestock;
  if (bulkRestock) {
    bulkCount = 0;
    bulkQty = 0;
    setStatus('Tryb masowy dostawy WŁ. - naciśnij SKANUJ');
  } else {
    setStatus('Tryb masowy dostawy WYŁ.');
    if (triggerArmed) setArmed(false);
  }
  updateBulkUI();
}

function toggleMenu(open) {
  document.getElementById('menuBackdrop').classList.toggle('open', open);
  document.getElementById('menuDrawer').classList.toggle('open', open);
  if (open) pollCart();
}

function toggleHistory() {
  const hc = document.getElementById('histCard');
  hc.style.display = (hc.style.display === 'none') ? 'block' : 'none';
}

function setArmed(armed) {
  triggerArmed = armed;
  const ret = document.getElementById('reticle');
  const btn = document.getElementById('triggerBtn');
  if (ret) ret.classList.toggle('armed', armed);
  if (btn) {
    btn.classList.toggle('armed', armed);
    if (armed && currentContext === 'delivery' && bulkRestock) {
      btn.textContent = 'STOP MASOWE';
    } else {
      btn.textContent = armed ? 'CELUJ W KOD…' : 'SKANUJ';
    }
  }
}

function setMode(m) {
  mode = m;
  ['pos', 'check', 'kb'].forEach(k => {
    const el = document.getElementById('m_' + k);
    if (el) el.classList.toggle('active', k === m);
  });
  const chipNames = { pos: 'Do kasy', check: 'Sprawdź', kb: 'Klawiatura' };
  const chip = document.getElementById('modeChip');
  if (chip) chip.textContent = chipNames[m] || m;
  document.getElementById('qtyRow').style.display = (m === 'pos') ? 'flex' : 'none';
  const labels = {
    pos: 'Tryb: dodawanie do kasy',
    check: 'Tryb: sprawdzanie ceny i stanu',
    kb: 'Tryb: klawiatura PC (wymaga zatwierdzenia)',
  };
  setStatus(labels[m] || 'Gotowy');
}

async function pollCart() {
  if (!scannerPin) return;
  try {
    const r = await fetch('/api/cart', {headers: {'X-Scanner-Pin': scannerPin}});
    if (!r.ok) return;
    const d = await r.json();
    if (typeof d.cam_timeout_sec === 'number') camTimeoutSec = Math.max(0, d.cam_timeout_sec);
    const cs = document.getElementById('cartSummary');
    if (cs) cs.textContent = `Koszyk: ${d.lines || 0} poz. • ${d.total || '0,00 zł'}`;
    const sb = document.getElementById('serialBanner');
    serialModeActive = Boolean(d.serial_mode);
    const ctx = d.scan_context || (serialModeActive ? 'serial' : 'pos');
    const ctxLbl = d.scan_context_label || (serialModeActive ? `TRYB S/N: zeskanuj numer dla ${d.serial_target || 'produktu'}` : '');
    if (ctx !== currentContext) {
      currentContext = ctx;
      if (ctx !== 'delivery') bulkRestock = false;
      updateBulkUI();
      const chip = document.getElementById('modeChip');
      if (chip) {
        const ctxChip = { delivery: 'Dostawa +', order: 'Zamówienie', claim: 'Reklamacja', product: 'Produkt', customer_picker: 'Klient', sale_picker: 'Dokument', serial: 'S/N', search: 'Szukaj' };
        chip.textContent = ctxChip[ctx] || ({ pos: 'Do kasy', check: 'Sprawdź', kb: 'Klawiatura' }[mode] || 'Do kasy');
      }
    }
    if (ctx !== 'pos' && ctxLbl) {
      const palettes = {
        serial: ['#0c4a6e', '#e0f2fe', '#38bdf8'],
        delivery: ['#064e3b', '#d1fae5', '#22c55e'],
        order: ['#064e3b', '#d1fae5', '#22c55e'],
        claim: ['#78350f', '#fef3c7', '#f59e0b'],
        product: ['#3b0764', '#f3e8ff', '#a855f7'],
        customer_picker: ['#164e63', '#cffafe', '#22d3ee'],
        sale_picker: ['#1e3a8a', '#dbeafe', '#60a5fa'],
        search: ['#1e293b', '#e2e8f0', '#38bdf8'],
      };
      const pal = palettes[ctx] || palettes.serial;
      sb.style.display = 'block';
      sb.style.background = pal[0];
      sb.style.color = pal[1];
      sb.style.borderColor = pal[2];
      sb.textContent = ctxLbl;
    } else {
      sb.style.display = 'none';
    }
  } catch (e) {}
}
setInterval(pollCart, 1500);

async function triggerPay() {
  try {
    const r = await fetch('/api/send', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Scanner-Pin': scannerPin},
      body: JSON.stringify({type: 'pay'})
    });
    if (r.ok) {
      beep(true);
      setStatus('Otwarto płatność (F5) na kasie');
    }
  } catch (e) {
    beep(false);
    setStatus('Błąd wywołania płatności', true);
  }
}

function setQty(q) {
  qty = q;
  [1, 2, 3, 5].forEach(n => document.getElementById('q' + n).classList.toggle('active', n === q));
}

function addHistory(code, msg, cls) {
  historyItems.unshift({code, msg, cls});
  if (historyItems.length > 8) historyItems.pop();
  document.getElementById('histCard').style.display = 'block';
  document.getElementById('histList').innerHTML = historyItems.map(h =>
    `<div class="hist-item" onclick="handleCode('${h.code.replace(/'/g, '')}')"><span style="font-family:monospace">${h.code}</span><span class="${h.cls}">${h.msg}</span></div>`
  ).join('');
}

function setStatus(msg, isErr=false) {
  const el = document.getElementById('status');
  el.style.color = isErr ? '#f87171' : '#4ade80';
  el.textContent = msg;
}

function beep(ok=true) {
  try {
    if (navigator.vibrate) navigator.vibrate(ok ? 40 : [60, 40, 60]);
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const o = ctx.createOscillator();
    const g = ctx.createGain();
    o.type = ok ? 'sine' : 'square';
    o.frequency.value = ok ? 1200 : 320;
    g.gain.value = 0.08;
    o.connect(g); g.connect(ctx.destination);
    o.start(); o.stop(ctx.currentTime + (ok ? 0.08 : 0.18));
  } catch (e) {}
}

async function sendToServer(code, kbMode, checkOnly, restockMode=false) {
  try {
    const r = await fetch('/api/send', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Scanner-Pin': scannerPin},
      body: JSON.stringify({type: 'code', value: code, qty: qty, kb_mode: kbMode, check_only: checkOnly, restock_mode: restockMode})
    });
    if (r.status === 401) {
      unpair();
      document.getElementById('pairErr').textContent = 'Kod parowania wygasł - wpisz nowy.';
      return;
    }
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || ('HTTP ' + r.status));
    scanCounter += 1;
    const scEl = document.getElementById('scanCount');
    if (scEl) scEl.textContent = String(scanCounter);
    if (data.context_accepted) {
      beep(true);
      const ctxNames = { delivery: 'Dostawa +', order: 'Zamówienie', claim: 'Reklamacja', product: 'Produkt EAN', customer_picker: 'Klient', sale_picker: 'Dokument', serial: 'S/N -> kasa', search: 'Szukaj' };
      const lbl = ctxNames[data.context_kind] || 'Aktywne okno';
      const disp = data.name || code;
      const priceTxt = data.price ? ` (${data.price})` : '';
      setStatus(`${lbl}: ${disp}${priceTxt}`);
      addHistory(code, `${lbl}${priceTxt}`, 'ok');
      if (data.context_kind === 'delivery') {
        undoStack.push({code, name: disp, qty, mode: 'restock'});
        updateUndoBtn();
        if (bulkRestock) {
          bulkCount += 1;
          bulkQty += qty;
          updateBulkUI();
        }
      }
      pollCart();
    } else if (data.serial_accepted) {
      beep(true);
      setStatus('Wpisano numer seryjny: ' + code);
      addHistory(code, 'S/N -> kasa', 'ok');
      pollCart();
    } else if (kbMode) {
      beep(true);
      setStatus('Wpisano na PC: ' + code);
      addHistory(code, 'Wpisano na PC', 'ok');
    } else if (data.found) {
      if (data.kind === 'receipt') {
        beep(true);
        setStatus('Otwarto paragon na PC: ' + code);
        addHistory(code, 'Paragon', 'ok');
      } else if (data.kind === 'customer') {
        beep(true);
        const info = checkOnly
          ? `Karta: ${data.name} (${data.points} pkt)`
          : `Przypisano klienta: ${data.name} (${data.points} pkt)`;
        setStatus(info);
        addHistory(code, `Klient: ${data.name}`, 'ok');
      } else if (restockMode) {
        beep(true);
        const newSt = (typeof data.stock === 'number') ? data.stock + qty : '?';
        setStatus(`Dostawa +${qty}: ${data.name} (stan: ${newSt})`);
        addHistory(code, `Stan +${qty} -> ${newSt}`, 'ok');
        undoStack.push({code, name: data.name, qty, mode: 'restock'});
        updateUndoBtn();
        if (bulkRestock) {
          bulkCount += 1;
          bulkQty += qty;
          updateBulkUI();
        }
      } else if (checkOnly) {
        beep(true);
        const info = `${data.name} • ${data.price} (stan: ${data.stock})`;
        setStatus(info);
        addHistory(code, `${data.price} [stan ${data.stock}]`, data.stock > 0 ? 'ok' : 'warn');
      } else if (typeof data.stock === 'number' && data.stock <= 0) {
        beep(false);
        setStatus('Brak na stanie (0 szt.): ' + data.name, true);
        addHistory(code, 'Brak na stanie', 'warn');
      } else if (!data.name) {
        beep(true);
        setStatus(`Przekazano kod: ${code}`);
        addHistory(code, 'Wysłano', 'ok');
        pollCart();
      } else {
        beep(true);
        const priceTxt = data.price ? ` (${data.price})` : '';
        setStatus(`Dodano x${qty}: ${data.name}${priceTxt}`);
        addHistory(code, `Dodano x${qty}`, 'ok');
        undoStack.push({code, name: data.name, qty, mode: 'pos'});
        updateUndoBtn();
        pollCart();
      }
    } else {
      beep(false);
      setStatus('Nie znaleziono produktu: ' + code, true);
      addHistory(code, 'Nie znaleziono', 'err');
    }
  } catch (e) {
    beep(false);
    setStatus('Błąd połączenia z kasą', true);
  }
}

function handleCode(code) {
  const clean = (code || '').trim();
  if (!clean) return;
  if (mode === 'kb') {
    pendingCode = clean;
    document.getElementById('confirmCode').textContent = clean;
    document.getElementById('confirmBox').style.display = 'block';
    beep(true);
    setStatus('Oczekuje na zatwierdzenie...');
  } else {
    sendToServer(clean, false, mode === 'check', mode === 'restock');
  }
}

function confirmSend() {
  if (!pendingCode) return;
  const code = pendingCode;
  pendingCode = null;
  document.getElementById('confirmBox').style.display = 'none';
  sendToServer(code, true, false);
}

function cancelSend() {
  pendingCode = null;
  document.getElementById('confirmBox').style.display = 'none';
  setStatus('Odrzucono');
}

function sendManual() {
  const inp = document.getElementById('code');
  const v = inp.value.trim();
  if (!v) return;
  inp.value = '';
  handleCode(v);
}

async function undoLastScan() {
  if (!undoStack.length) return;
  const item = undoStack.pop();
  updateUndoBtn();
  try {
    const r = await fetch('/api/send', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Scanner-Pin': scannerPin},
      body: JSON.stringify({type: 'undo', value: item.code, qty: item.qty, restock_mode: item.mode === 'restock'})
    });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    beep(true);
    scanCounter = Math.max(0, scanCounter - 1);
    const scEl = document.getElementById('scanCount');
    if (scEl) scEl.textContent = String(scanCounter);
    if (item.mode === 'restock' && bulkRestock) {
      bulkCount = Math.max(0, bulkCount - 1);
      bulkQty = Math.max(0, bulkQty - item.qty);
      updateBulkUI();
    }
    const label = item.mode === 'restock' ? 'dostawę' : 'pozycję';
    setStatus(`Cofnięto ${label}: ${item.name} (-${item.qty})`);
    addHistory(item.code, `Cofnięto -${item.qty}`, 'warn');
    pollCart();
  } catch (e) {
    undoStack.push(item);
    updateUndoBtn();
    beep(false);
    setStatus('Błąd cofania skanu', true);
  }
}

function onDecoded(code) {
  const clean = (code || '').trim();
  if (!clean || pendingCode !== null || !triggerArmed) return;
  const now = Date.now();
  const isBulk = (currentContext === 'delivery' && bulkRestock);
  if (isBulk) {
    if (clean === lastCode && now - lastTs < 1400) return;
    if (now - lastTs < 700) return;
  } else {
    if (now - lastTs < 600) return;
  }
  lastCode = clean;
  lastTs = now;
  resetCamIdleTimer();
  if (!isBulk) {
    // Rozbrajamy skan, ale kamera zostaje włączona ręcznie do wycelowania w kolejny kod
    setArmed(false);
  }
  handleCode(clean);
}

async function pullTrigger() {
  if (!scanning) {
    await startCamera();
    if (!scanning) return;
    // Pierwsze naciśnięcie tylko uruchamia kamerę bez wyzwalania skanu
    setArmed(false);
    setStatus('Kamera włączona - wyceluj w kod i naciśnij SKANUJ');
    return;
  }
  if (triggerArmed) {
    setArmed(false);
    setStatus((currentContext === 'delivery' && bulkRestock) ? 'Zatrzymano skanowanie masowe (kamera włączona)' : 'Anulowano skan (kamera włączona)');
  } else {
    setArmed(true);
    setStatus((currentContext === 'delivery' && bulkRestock) ? 'Skanowanie masowe aktywne - kieruj na kolejne kody…' : 'Skanowanie aktywne - trzymaj kod w celowniku…');
  }
  resetCamIdleTimer();
}

async function toggleCamera() {
  if (scanning) { stopScan(); setStatus('Kamera wyłączona'); }
  else { await startCamera(); }
}

async function toggleTorch() {
  if (!stream) return setStatus('Najpierw uruchom kamerę.', true);
  const track = stream.getVideoTracks()[0];
  if (!track || !track.getCapabilities) return setStatus('Latarka nieobsługiwana na tym urządzeniu.', true);
  const caps = track.getCapabilities();
  if (!caps.torch) return setStatus('Ten obiektyw nie ma latarki.', true);
  try {
    torchOn = !torchOn;
    await track.applyConstraints({ advanced: [{ torch: torchOn }] });
    const btn = document.getElementById('torchBtn');
    btn.style.background = torchOn ? '#f59e0b' : '#334155';
    btn.style.color = torchOn ? '#0f172a' : '#ffffff';
    setStatus(torchOn ? 'Latarka włączona' : 'Latarka wyłączona');
  } catch (e) {
    setStatus('Nie udało się przełączyć latarki.', true);
  }
}

function stopScan() {
  scanning = false;
  setArmed(false);
  torchOn = false;
  const tbtn = document.getElementById('torchBtn');
  if (tbtn) { tbtn.style.background = '#334155'; tbtn.style.color = '#ffffff'; }
  if (scanTimer) { clearInterval(scanTimer); scanTimer = null; }
  if (camIdleTimer) { clearTimeout(camIdleTimer); camIdleTimer = null; }
  if (zxingReader) { try { zxingReader.reset(); } catch (e) {} zxingReader = null; }
  if (stream) { stream.getTracks().forEach(t => t.stop()); stream = null; }
  document.getElementById('scanBox').style.display = 'none';
  const cbtn = document.getElementById('camToggleBtn');
  if (cbtn) cbtn.textContent = 'Włącz kamerę';
  const mbtn = document.getElementById('camMainBtn');
  if (mbtn) { mbtn.textContent = '📷 Włącz kamerę'; mbtn.style.background = '#1e293b'; mbtn.style.borderColor = '#38bdf8'; }
}

let reticleCanvas = null;

function grabReticleCanvas(video) {
  const vw = video.videoWidth;
  const vh = video.videoHeight;
  if (!vw || !vh) return null;
  // #scanBox ma proporcje 1:1 (object-fit: cover), a .reticle to wewnętrzne 68% kwadratu
  const coverSide = Math.min(vw, vh);
  const cropSide = Math.max(1, Math.round(coverSide * 0.68));
  const sx = Math.round((vw - cropSide) / 2);
  const sy = Math.round((vh - cropSide) / 2);
  if (!reticleCanvas) reticleCanvas = document.createElement('canvas');
  if (reticleCanvas.width !== cropSide || reticleCanvas.height !== cropSide) {
    reticleCanvas.width = cropSide;
    reticleCanvas.height = cropSide;
  }
  const ctx = reticleCanvas.getContext('2d', { willReadFrequently: true });
  ctx.drawImage(video, sx, sy, cropSide, cropSide, 0, 0, cropSide, cropSide);
  return reticleCanvas;
}

async function startCamera() {
  if (scanning) return;
  const box = document.getElementById('scanBox');
  const video = document.getElementById('video');
  const cbtn = document.getElementById('camToggleBtn');
  const mbtn = document.getElementById('camMainBtn');
  const _setCamOnUi = () => {
    if (cbtn) cbtn.textContent = 'Wyłącz kamerę';
    if (mbtn) { mbtn.textContent = '📷 Wyłącz kamerę'; mbtn.style.background = '#065f46'; mbtn.style.borderColor = '#22c55e'; }
  };

  try {
    if ('BarcodeDetector' in window) {
      const formats = await BarcodeDetector.getSupportedFormats();
      if (formats && formats.length) {
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } }
        });
        video.srcObject = stream;
        await video.play();
        const detector = new BarcodeDetector({ formats });
        box.style.display = 'block';
        scanning = true;
        _setCamOnUi();
        resetCamIdleTimer();
        setStatus('Kamera gotowa - naciśnij SKANUJ');
        scanTimer = setInterval(async () => {
          if (!scanning || !triggerArmed || video.readyState < 2) return;
          try {
            const crop = grabReticleCanvas(video);
            if (!crop) return;
            const codes = await detector.detect(crop);
            if (codes && codes.length) onDecoded(codes[0].rawValue);
          } catch (e) {}
        }, 120);
        return;
      }
    }

    if (typeof ZXing !== 'undefined') {
      stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } }
      });
      video.srcObject = stream;
      await video.play();
      box.style.display = 'block';
      scanning = true;
      _setCamOnUi();
      resetCamIdleTimer();
      zxingReader = new ZXing.BrowserMultiFormatReader();
      setStatus('Kamera gotowa - naciśnij SKANUJ');
      scanTimer = setInterval(async () => {
        if (!scanning || !triggerArmed || video.readyState < 2) return;
        try {
          const crop = grabReticleCanvas(video);
          if (!crop) return;
          const result = zxingReader.decodeFromCanvas(crop);
          if (result && result.getText) onDecoded(result.getText());
        } catch (e) {}
      }, 150);
      return;
    }

    setStatus('Brak obsługi skanera w tej przeglądarce - użyj pola tekstowego.', true);
  } catch (e) {
    stopScan();
    setStatus('Brak dostępu do kamery (sprawdź uprawnienia lub HTTPS).', true);
  }
}

// Instalacja PWA (Brave / Chrome)
let deferredPrompt = null;
window.addEventListener('beforeinstallprompt', e => {
  e.preventDefault();
  deferredPrompt = e;
  const b = document.getElementById('installBtn');
  if (b) b.style.display = 'inline-block';
});
async function installPwa() {
  if (!deferredPrompt) return;
  deferredPrompt.prompt();
  await deferredPrompt.userChoice;
  deferredPrompt = null;
  const b = document.getElementById('installBtn');
  if (b) b.style.display = 'none';
}
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(() => {});
}

// Automatyczne przełączenie ze skanera na terminal, gdy kasa wyśle płatność kartą/BLIK
setInterval(async () => {
  if (!scannerPin || pendingCode !== null) return;
  try {
    const r = await fetch('/api/terminal/status', { headers: { 'X-Scanner-Pin': scannerPin } });
    if (!r.ok) return;
    const st = await r.json();
    if (st && (st.status === 'waiting' || st.status === 'blik_confirm' || st.status === 'processing')) {
      stopScan();
      window.location.href = '/terminal?from=scanner';
    }
  } catch (e) {}
}, 1000);
</script>
</body>
</html>
"""


def _make_pwa_png(size: int, accent: tuple[int, int, int] = (56, 189, 248)) -> bytes:
    """Generuje prawidłowy plik PNG (192x192 / 512x512) dla PWA w Brave/Chrome."""
    import struct
    import zlib

    ar, ag, ab = accent
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        ny = y / (size - 1)
        for x in range(size):
            nx = x / (size - 1)
            r_in = 0.18
            dx = max(0.0, r_in - nx, nx - (1.0 - r_in))
            dy = max(0.0, r_in - ny, ny - (1.0 - r_in))
            if dx * dx + dy * dy > r_in * r_in:
                rows.extend((11, 17, 32, 255))
            elif nx < 0.11 or nx > 0.89 or ny < 0.11 or ny > 0.89:
                rows.extend((ar, ag, ab, 255))
            elif 0.28 <= nx <= 0.72 and 0.28 <= ny <= 0.72:
                rows.extend((ar, ag, ab, 255))
            else:
                rows.extend((15, 23, 42, 255))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(rows), 6)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


_PNG_CACHE: dict[int, bytes] = {}


def _get_pwa_png(size: int) -> bytes:
    if size not in _PNG_CACHE:
        _PNG_CACHE[size] = _make_pwa_png(size)
    return _PNG_CACHE[size]


MANIFEST_JSON = json.dumps({
    "id": "/",
    "name": "AmperePOS - Skaner i Terminal",
    "short_name": "AmperePOS",
    "start_url": "/",
    "scope": "/",
    "display": "standalone",
    "orientation": "portrait",
    "background_color": "#0b1120",
    "theme_color": "#0b1120",
    "icons": [
        {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
        {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
    ],
}, ensure_ascii=False)

MANIFEST_TERMINAL_JSON = json.dumps({
    "id": "/terminal",
    "name": "AmperePOS - Terminal płatniczy",
    "short_name": "Ampere Term",
    "start_url": "/terminal",
    "scope": "/",
    "display": "standalone",
    "orientation": "portrait",
    "background_color": "#14171c",
    "theme_color": "#14171c",
    "icons": [
        {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
        {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
    ],
}, ensure_ascii=False)

SW_JS = """
self.addEventListener('install', e => { self.skipWaiting(); });
self.addEventListener('activate', e => { e.waitUntil(self.clients.claim()); });
self.addEventListener('fetch', e => {
  if (e.request.method !== 'GET') return;
  e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
});
"""


def start_keypad_server(on_event, on_lookup=None, get_pin=None, port: int = 8765, terminal=None, get_cart_state=None, force_regen_cert: bool = False) -> tuple[ThreadingHTTPServer | None, str]:
    """Uruchamia serwer HTTPS (fallback HTTP) mobilnego skanera i emulatora terminala."""
    from .terminal import TERMINAL_HTML

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _json(self, code: int, obj):
            data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/" or self.path.startswith("/?"):
                data = HTML_PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif self.path == "/terminal" or self.path.startswith("/terminal?"):
                data = TERMINAL_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif self.path == "/api/cart":
                expected_pin = get_pin() if get_pin else ""
                if expected_pin and self.headers.get("X-Scanner-Pin", "").strip() != expected_pin:
                    return self._json(401, {"error": "Wymagane parowanie"})
                state = get_cart_state() if get_cart_state else {"lines": 0, "qty": 0, "total": "0,00 zł", "serial_mode": False, "serial_target": ""}
                return self._json(200, state)
            elif self.path == "/api/terminal/status":
                expected_pin = get_pin() if get_pin else ""
                if expected_pin and self.headers.get("X-Scanner-Pin", "").strip() != expected_pin:
                    return self._json(401, {"ok": False, "error": "Wymagane parowanie"})
                if terminal is None:
                    return self._json(503, {"error": "Terminal niedostępny"})
                return self._json(200, terminal.get_state())
            elif self.path == "/manifest.json":
                data = MANIFEST_JSON.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/manifest+json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif self.path == "/manifest-terminal.json":
                data = MANIFEST_TERMINAL_JSON.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/manifest+json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif self.path == "/icon-192.png":
                data = _get_pwa_png(192)
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Cache-Control", "public, max-age=86400")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif self.path == "/icon-512.png":
                data = _get_pwa_png(512)
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Cache-Control", "public, max-age=86400")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif self.path == "/sw.js":
                data = SW_JS.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/javascript; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif self.path == "/ca.crt":
                ca_path = public_ca_path()
                if ca_path.exists():
                    data = ca_path.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/x-x509-ca-cert")
                    self.send_header("Content-Disposition", 'attachment; filename="amperepos-ca.crt"')
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                self._json(404, {"error": "CA not found"})
            elif self.path == "/icon.ico":
                for base in (Path(getattr(sys, "_MEIPASS", "")), app_dir()):
                    ico = base / "amperepos.ico"
                    if ico.exists():
                        data = ico.read_bytes()
                        self.send_response(200)
                        self.send_header("Content-Type", "image/x-icon")
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                        return
                self._json(404, {"error": "not found"})
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length) if length else b"{}"
            try:
                payload = json.loads(body.decode("utf-8"))
            except Exception:
                return self._json(400, {"error": "bad json"})
            expected_pin = get_pin() if get_pin else ""
            if self.path == "/api/pair" and isinstance(payload, dict):
                given = str(payload.get("pin", "")).strip()
                if expected_pin and given != expected_pin:
                    return self._json(401, {"ok": False, "error": "Nieprawidłowy kod parowania"})
                return self._json(200, {"ok": True})
            if self.path == "/api/send" and isinstance(payload, dict):
                if expected_pin and self.headers.get("X-Scanner-Pin", "").strip() != expected_pin:
                    return self._json(401, {"ok": False, "error": "Wymagane parowanie"})
                if payload.get("type") == "pay":
                    on_event({"type": "pay"})
                    return self._json(200, {"ok": True})
                if payload.get("type") == "undo":
                    on_event(payload)
                    return self._json(200, {"ok": True, "undone": True})
                val = str(payload.get("value", "")).strip()
                if payload.get("kb_mode"):
                    type_text_windows(val, press_enter=False)
                    return self._json(200, {"ok": True})
                # Jeśli na PC otwarte jest okno kontekstowe (S/N, Zamówienie, Reklamacja, Produkt, Wybór), przekaż skan bezpośrednio
                if get_cart_state and not payload.get("check_only") and not payload.get("restock_mode"):
                    st = get_cart_state()
                    ctx = (st.get("scan_context") if st else "") or ""
                    if st and st.get("serial_mode"):
                        on_event({"type": "serial", "value": val})
                        return self._json(200, {"ok": True, "found": True, "serial_accepted": True, "kind": "serial", "name": f"S/N {val}", "price": "okno S/N"})
                    if ctx and ctx != "pos":
                        info = on_lookup(val) if on_lookup else None
                        disp_name = (info.get("name") if info and info.get("name") else val)
                        disp_price = (info.get("price") if info and info.get("price") else "")
                        on_event({"type": "context_scan", "value": val, "qty": payload.get("qty", 1)})
                        return self._json(200, {
                            "ok": True,
                            "found": True,
                            "context_accepted": True,
                            "context_kind": ctx,
                            "kind": (info.get("kind") if info and info.get("kind") else ctx),
                            "name": disp_name,
                            "price": disp_price,
                        })
                # Rozpoznawanie kodu paragonu / faktury
                if val.upper().startswith(("PAR/", "FV/")) and not payload.get("check_only"):
                    on_event({"type": "receipt", "value": val.upper()})
                    return self._json(200, {"ok": True, "found": True, "kind": "receipt", "doc": val.upper()})
                if on_lookup:
                    info = on_lookup(val)
                    if not info:
                        return self._json(200, {"ok": True, "found": False})
                    if not payload.get("check_only"):
                        on_event(payload)
                    return self._json(200, {"ok": True, "found": True, **info})
                if not payload.get("check_only"):
                    on_event(payload)
                return self._json(200, {"ok": True, "found": True})
            if self.path == "/api/terminal/action" and isinstance(payload, dict):
                if expected_pin and self.headers.get("X-Scanner-Pin", "").strip() != expected_pin:
                    return self._json(401, {"ok": False, "error": "Wymagane parowanie"})
                if terminal is None:
                    return self._json(503, {"error": "Terminal niedostępny"})
                action = str(payload.get("action", "")).strip()
                return self._json(200, terminal.handle_action(action, payload))
            self._json(404, {"error": "not found"})

    class _LanServer(ThreadingHTTPServer):
        allow_reuse_address = True

    ip = local_ip()
    srv = None
    chosen_port = port
    for candidate in range(port, port + 15):
        try:
            srv = _LanServer(("0.0.0.0", candidate), Handler)
            chosen_port = candidate
            break
        except OSError:
            continue
    if srv is None:
        return None, ""
    certs = ensure_cert(ip, force_regen=force_regen_cert)
    scheme = "http"
    if certs:
        try:
            cert_path, key_path = certs
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
            srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
            scheme = "https"
        except Exception:
            scheme = "http"
    url = f"{scheme}://{ip}:{chosen_port}"
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, url
