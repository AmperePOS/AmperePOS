"""Emulator terminala płatniczego na telefon (styl Ingenico Lane/3000 + symulowany BLIK)."""
from __future__ import annotations
import random
import threading
import time
from .pricing import fmt


class TerminalState:
    """Wątkowo bezpieczny stan aktywnej transakcji na emulatorze terminala."""

    def __init__(self):
        self._lock = threading.Lock()
        self._tx_seq = 0
        self._state = self._idle_dict()

    def _idle_dict(self) -> dict:
        return {
            "tx_id": 0,
            "status": "idle",        # idle | waiting | processing | blik_confirm | approved | declined | cancelled
            "method": "",            # "karta" | "BLIK"
            "amount": 0,             # grosze
            "amount_fmt": "0,00 zł",
            "description": "",
            "auth_code": "",
            "card_mask": "",
            "blik_code": "",
            "message": "",
            "updated_at": time.time(),
        }

    def start_payment(self, amount: int, method: str, description: str = "Zakupy RTV POS") -> dict:
        clean_method = "BLIK" if method.upper() == "BLIK" else "karta"
        with self._lock:
            self._tx_seq += 1
            self._state = {
                "tx_id": self._tx_seq,
                "status": "waiting",
                "method": clean_method,
                "amount": max(0, int(amount)),
                "amount_fmt": fmt(max(0, int(amount))),
                "description": description,
                "auth_code": "",
                "card_mask": "",
                "blik_code": "",
                "message": "Zbliż kartę" if clean_method == "karta" else "Wpisz kod BLIK",
                "updated_at": time.time(),
            }
            return dict(self._state)

    def get_state(self) -> dict:
        with self._lock:
            return dict(self._state)

    def cancel(self, message: str = "Transakcja anulowana") -> dict:
        with self._lock:
            if self._state["status"] in ("waiting", "processing", "blik_confirm"):
                self._state["status"] = "cancelled"
                self._state["message"] = message
                self._state["updated_at"] = time.time()
            return dict(self._state)

    def reset(self) -> dict:
        with self._lock:
            self._state = self._idle_dict()
            return dict(self._state)

    def _approve(self, method: str, card_mask: str = "", blik_code: str = ""):
        self._state["status"] = "approved"
        self._state["auth_code"] = f"{random.randint(100000, 999999)}"
        self._state["card_mask"] = card_mask
        self._state["blik_code"] = blik_code
        self._state["message"] = f"ZATWIERDZONO ({method}) - aut.: {self._state['auth_code']}"
        self._state["updated_at"] = time.time()

    def _decline(self, reason: str):
        self._state["status"] = "declined"
        self._state["message"] = reason
        self._state["updated_at"] = time.time()

    def _schedule_finish(self, tx_id: int, delay: float, fn):
        def worker():
            time.sleep(delay)
            with self._lock:
                if self._state["tx_id"] == tx_id and self._state["status"] == "processing":
                    fn()
        threading.Thread(target=worker, daemon=True).start()

    def handle_action(self, action: str, payload: dict) -> dict:
        with self._lock:
            st = self._state["status"]
            tx_id = self._state["tx_id"]
            if action == "reset":
                self._state = self._idle_dict()
                return dict(self._state)
            if action == "cancel":
                if st in ("waiting", "processing", "blik_confirm"):
                    self._state["status"] = "cancelled"
                    self._state["message"] = "Anulowano na terminalu"
                    self._state["updated_at"] = time.time()
                return dict(self._state)
            if action == "decline":
                if st in ("waiting", "processing", "blik_confirm"):
                    self._decline(str(payload.get("reason") or "Odrzucono przez bank (demo)"))
                return dict(self._state)
            if action == "card_pay" and st == "waiting":
                pin = str(payload.get("pin", "")).strip()
                need_pin = self._state["amount"] > 10000
                if need_pin and len(pin) < 4:
                    return {**dict(self._state), "error": "Wpisz 4-cyfrowy PIN karty"}
                self._state["status"] = "processing"
                self._state["message"] = "Łączenie z centrum autoryzacji..."
                self._state["updated_at"] = time.time()
                if need_pin and pin == "0000":
                    self._schedule_finish(tx_id, 1.0, lambda: self._decline("Błędny PIN karty (demo)"))
                else:
                    last4 = random.choice(["4821", "9034", "1176", "6520"])
                    self._schedule_finish(tx_id, 1.0, lambda: self._approve("karta", card_mask=f"•••• {last4}"))
                return dict(self._state)
            if action == "blik_submit" and st == "waiting":
                code = "".join(ch for ch in str(payload.get("code", "")) if ch.isdigit())
                if len(code) != 6:
                    return {**dict(self._state), "error": "Kod BLIK: 6 cyfr"}
                self._state["status"] = "processing"
                self._state["blik_code"] = code
                self._state["message"] = "Weryfikacja kodu BLIK..."
                self._state["updated_at"] = time.time()
                if code == "000000":
                    self._schedule_finish(tx_id, 0.9, lambda: self._decline("Kod BLIK odrzucony (demo)"))
                else:
                    def to_confirm():
                        self._state["status"] = "blik_confirm"
                        self._state["message"] = "Potwierdź w aplikacji banku"
                        self._state["updated_at"] = time.time()
                    self._schedule_finish(tx_id, 0.9, to_confirm)
                return dict(self._state)
            if action == "blik_confirm" and st == "blik_confirm":
                self._state["status"] = "processing"
                self._state["message"] = "Autoryzacja w banku..."
                self._state["updated_at"] = time.time()
                code = self._state["blik_code"]
                self._schedule_finish(tx_id, 0.8, lambda: self._approve("BLIK", blik_code=code))
                return dict(self._state)
            return dict(self._state)


TERMINAL_HTML = r"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<meta name="theme-color" content="#111317">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<link rel="manifest" href="/manifest-terminal.json">
<link rel="apple-touch-icon" href="/icon-192.png">
<title>AmperePOS - Terminal</title>
<style>
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; user-select: none; touch-action: manipulation; }
  html, body {
    margin: 0; padding: 0; height: 100%; background: #14171c; color: #f3f4f6;
    font-family: -apple-system, Segoe UI, Roboto, Arial, sans-serif;
  }
  body {
    display: flex; flex-direction: column; max-width: 480px; margin: 0 auto;
    padding: 8px 10px calc(10px + env(safe-area-inset-bottom));
    gap: 8px;
  }
  .hdr {
    display: flex; justify-content: space-between; align-items: center;
    font-size: 12px; color: #9ca3af; padding: 2px 2px 0;
  }
  .hdr a { color: #cbd5e1; text-decoration: none; font-weight: 700; padding: 4px 8px; background: #232730; border-radius: 6px; }
  .nfc {
    display: flex; justify-content: center; align-items: center; gap: 10px;
    padding: 4px 0 2px; color: #e5e7eb; font-size: 12px; letter-spacing: 0.5px;
  }
  .nfc svg { width: 34px; height: 22px; }
  .brand-row {
    display: flex; justify-content: space-between; align-items: baseline;
    padding: 0 4px; font-size: 12px; color: #9ca3af; font-weight: 600;
  }
  /* Jasny ekran LCD jak w Ingenico Lane/3000 */
  .lcd {
    background: #eef2f5; color: #111827; border-radius: 6px;
    flex: 1 1 auto; min-height: 195px; padding: 14px 16px;
    display: flex; flex-direction: column; justify-content: space-between; align-items: center;
    text-align: center; box-shadow: inset 0 2px 6px rgba(0,0,0,0.18);
  }
  .lcd-top { width: 100%; display: flex; justify-content: space-between; font-size: 11px; color: #475569; font-weight: 700; text-transform: uppercase; }
  .lcd-main { flex: 1; display: flex; flex-direction: column; justify-content: center; align-items: center; width: 100%; gap: 6px; }
  .lcd-logo { font-size: 28px; font-weight: 900; letter-spacing: 2px; color: #1e293b; }
  .lcd-logo span { color: #0284c7; }
  .lcd-amt { font-size: 38px; font-weight: 900; color: #0f172a; line-height: 1.05; }
  .lcd-msg { font-size: 15px; font-weight: 700; color: #1e293b; }
  .lcd-sub { font-size: 12px; color: #475569; }
  .lcd-err { font-size: 12px; font-weight: 700; color: #dc2626; min-height: 16px; }
  .lcd-dots {
    font-family: ui-monospace, monospace; font-size: 28px; letter-spacing: 8px;
    font-weight: 800; color: #0f172a; padding: 4px 10px;
    border-bottom: 2px solid #94a3b8; min-width: 210px;
  }
  .lcd-ok { color: #15803d; font-size: 24px; font-weight: 900; }
  .lcd-bad { color: #b91c1c; font-size: 24px; font-weight: 900; }
  .lcd-warn { color: #b45309; font-size: 22px; font-weight: 900; }
  .lcd-tap-btn {
    background: #0284c7; color: #fff; border: none; border-radius: 6px;
    padding: 8px 18px; font-size: 13px; font-weight: 700; cursor: pointer; margin-top: 2px;
  }
  .spinner {
    width: 34px; height: 34px; border: 4px solid #cbd5e1; border-top-color: #0284c7;
    border-radius: 50%; animation: spin 0.8s linear infinite;
  }
  @keyframes spin { to { transform: rotate(360deg); } }
  .tap-ring {
    width: 48px; height: 48px; border-radius: 50%;
    border: 3px solid #0284c7; background: rgba(2,132,199,0.12);
    display: flex; align-items: center; justify-content: center;
    font-size: 20px; font-weight: 900; color: #0284c7;
    animation: pulse-ring 1.3s ease-out infinite;
    margin-bottom: 4px;
  }
  @keyframes pulse-ring {
    0% { box-shadow: 0 0 0 0 rgba(2,132,199,0.55); transform: scale(0.96); }
    70% { box-shadow: 0 0 0 14px rgba(2,132,199,0); transform: scale(1.04); }
    100% { box-shadow: 0 0 0 0 rgba(2,132,199,0); transform: scale(0.96); }
  }
  .prog-wrap {
    width: 82%; height: 8px; background: #cbd5e1; border-radius: 999px; overflow: hidden; margin-top: 6px;
  }
  .prog-bar {
    height: 100%; width: 42%; background: #0284c7; border-radius: 999px;
    animation: auth-prog 1.1s ease-in-out infinite alternate;
  }
  @keyframes auth-prog {
    from { margin-left: 0%; width: 35%; }
    to { margin-left: 60%; width: 40%; }
  }
  .lcd-summary {
    width: 92%; background: #f0fdf4; border: 1px solid #86efac;
    border-radius: 6px; padding: 8px 10px; font-size: 12px; color: #14532d;
  }

  /* 4 przyciski funkcyjne pod LCD */
  .fn-row { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; }
  .fn-btn {
    background: #262a33; color: #e5e7eb; border: 1px solid #353b47;
    border-radius: 4px; height: 34px; font-size: 14px; font-weight: 700; cursor: pointer;
  }
  .fn-btn:active { background: #3b4252; }

  /* Klasyczna klawiatura 3x4 */
  .pad { display: grid; grid-template-columns: repeat(3, 1fr); gap: 7px; }
  .kbtn {
    background: #22262e; color: #f9fafb; border: 1px solid #343a46;
    border-radius: 6px; height: 54px; display: flex; align-items: center;
    justify-content: center; gap: 8px; cursor: pointer;
    box-shadow: 0 2px 0 #0d0f13;
  }
  .kbtn:active { transform: translateY(1px); background: #2f3542; }
  .kbtn .num { font-size: 24px; font-weight: 700; line-height: 1; }
  .kbtn .sub { font-size: 10px; font-weight: 600; color: #9ca3af; letter-spacing: 0.5px; }

  /* Wiersz akcji: czerwony X, żółty <, zielone O */
  .act-row { display: grid; grid-template-columns: repeat(3, 1fr); gap: 7px; }
  .abtn {
    background: #22262e; border: 1px solid #343a46; border-radius: 6px;
    height: 54px; display: flex; align-items: center; justify-content: center;
    cursor: pointer; box-shadow: 0 2px 0 #0d0f13; font-size: 26px; font-weight: 900;
  }
  .abtn:active { transform: translateY(1px); }
  .abtn-cancel { color: #ef4444; }
  .abtn-clear { color: #eab308; }
  .abtn-ok { color: #22c55e; }
  .ring {
    width: 24px; height: 24px; border: 3px solid #22c55e; border-radius: 50%;
    display: inline-block;
  }
  .lcd-tap-zone {
    border: 2px dashed #0284c7; background: rgba(2,132,199,0.08);
    border-radius: 10px; padding: 10px 18px; margin-top: 4px;
    cursor: pointer; width: 100%; max-width: 240px;
  }
  .lcd-tap-zone:active { background: rgba(2,132,199,0.2); }
  .pair-inp {
    width: 190px; font-size: 24px; letter-spacing: 6px; text-align: center;
    border: 2px solid #94a3b8; border-radius: 6px; padding: 6px; background: #fff; color: #0f172a;
  }
  .hidden { display: none !important; }
</style>
</head>
<body>
  <div class="hdr">
    <a href="/">← Skaner</a>
    <a href="#" id="muteBtn" onclick="toggleMute();return false;">Dźwięk: ON</a>
    <a href="#" onclick="logout();return false;">Wyloguj</a>
  </div>

  <div class="nfc">
    <svg viewBox="0 0 40 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round">
      <path d="M12 7c2.5 3 2.5 7 0 10"/>
      <path d="M17 4.5c4 4.5 4 10.5 0 15"/>
      <path d="M22 2c5.5 6 5.5 14 0 20"/>
    </svg>
    <span>ZBLIŻENIOWO / BLIK</span>
  </div>
  <div class="brand-row">
    <span>Lane/3000 • DEMO</span>
    <span>AmperePOS</span>
  </div>

  <div class="lcd" id="lcd" onclick="onLcdTap()">
    <div class="lcd-top">
      <span id="lcdMode">TERMINAL</span>
      <span id="lcdTime">--:--</span>
    </div>
    <div class="lcd-main" id="lcdMain"></div>
    <div class="lcd-err" id="lcdErr"></div>
  </div>

  <div class="fn-row">
    <button class="fn-btn" onclick="fnDecline()" title="Symuluj odrzucenie">—</button>
    <button class="fn-btn" onclick="noop()" title="Góra">▲</button>
    <button class="fn-btn" onclick="noop()" title="Dół">▼</button>
    <button class="fn-btn" onclick="goScanner()" title="Skaner">—</button>
  </div>

  <div class="pad" id="numPad"></div>

  <div class="act-row">
    <button class="abtn abtn-cancel" onclick="onRed()" aria-label="Anuluj">✕</button>
    <button class="abtn abtn-clear" onclick="onYellow()" aria-label="Cofnij">‹</button>
    <button class="abtn abtn-ok" onclick="onGreen()" aria-label="Zatwierdź"><span class="ring"></span></button>
  </div>

<script>
const params = new URLSearchParams(window.location.search);
const cameFromScanner = params.get('from') === 'scanner';
let pin = localStorage.getItem('rtvpos_scanner_pin') || localStorage.getItem('scanner_pin') || '';
let state = { status: 'idle', tx_id: 0, method: '', amount: 0, amount_fmt: '0,00 zł' };
let lastTxId = 0;
let lastStatus = '';
let cardStep = 'tap'; // 'tap' | 'pin'
let inputBuf = '';
let pollTimer = null;
let autoResetTimer = null;
let audioCtx = null;

let soundOn = localStorage.getItem('amperepos_sound') !== '0';

function toggleMute() {
  soundOn = !soundOn;
  localStorage.setItem('amperepos_sound', soundOn ? '1' : '0');
  const b = document.getElementById('muteBtn');
  if (b) b.textContent = soundOn ? 'Dźwięk: ON' : 'Dźwięk: OFF';
}

function getAudio() {
  if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  if (audioCtx.state === 'suspended') audioCtx.resume().catch(() => {});
  return audioCtx;
}

function keyBeep(kind='key') {
  if (!soundOn) return;
  try {
    if (navigator.vibrate) navigator.vibrate(kind === 'tap' ? 35 : 15);
    const ctx = getAudio();
    const o = ctx.createOscillator(), g = ctx.createGain();
    const freqMap = { key: 1850, clear: 920, cancel: 520, ok: 1450, tap: 1320 };
    const durMap = { key: 0.045, clear: 0.06, cancel: 0.09, ok: 0.075, tap: 0.11 };
    o.type = kind === 'cancel' ? 'square' : 'sine';
    o.frequency.value = freqMap[kind] || 1800;
    g.gain.value = kind === 'cancel' ? 0.035 : 0.055;
    o.connect(g); g.connect(ctx.destination);
    o.start(); o.stop(ctx.currentTime + (durMap[kind] || 0.05));
  } catch (e) {}
}

function updateClock() {
  const d = new Date();
  document.getElementById('lcdTime').textContent =
    String(d.getHours()).padStart(2,'0') + ':' + String(d.getMinutes()).padStart(2,'0');
}
updateClock();
setInterval(updateClock, 15000);

function beep(ok=true) {
  try {
    if (navigator.vibrate) navigator.vibrate(ok ? [35, 30, 35] : [110, 50, 110]);
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const o = ctx.createOscillator(), g = ctx.createGain();
    o.type = ok ? 'sine' : 'square';
    o.frequency.value = ok ? 1100 : 300;
    g.gain.value = 0.06;
    o.connect(g); g.connect(ctx.destination);
    o.start(); o.stop(ctx.currentTime + (ok ? 0.11 : 0.22));
  } catch (e) {}
}

function beepApproved() {
  try {
    if (navigator.vibrate) navigator.vibrate([40, 40, 80]);
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const now = ctx.currentTime;
    [[880, 0, 0.09], [1320, 0.11, 0.16]].forEach(([freq, delay, dur]) => {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.type = 'sine'; o.frequency.value = freq; g.gain.value = 0.07;
      o.connect(g); g.connect(ctx.destination);
      o.start(now + delay); o.stop(now + delay + dur);
    });
  } catch (e) {}
}

function beepDeclined() {
  try {
    if (navigator.vibrate) navigator.vibrate([120, 60, 120]);
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const now = ctx.currentTime;
    [[280, 0, 0.13], [210, 0.16, 0.18]].forEach(([freq, delay, dur]) => {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.type = 'sawtooth'; o.frequency.value = freq; g.gain.value = 0.05;
      o.connect(g); g.connect(ctx.destination);
      o.start(now + delay); o.stop(now + delay + dur);
    });
  } catch (e) {}
}
let _lastFinalStatus = '';

function buildPad() {
  const keys = [
    ['1','QZ'], ['2','ABC'], ['3','DEF'],
    ['4','GHI'], ['5','JKL'], ['6','MNO'],
    ['7','PRS'], ['8','TUV'], ['9','WXY'],
    ['*','F'], ['0','␣'], ['.,','#'],
  ];
  const el = document.getElementById('numPad');
  el.innerHTML = '';
  keys.forEach(([n, s]) => {
    const b = document.createElement('button');
    b.className = 'kbtn';
    b.innerHTML = `<span class="num">${n}</span><span class="sub">${s}</span>`;
    b.onclick = () => onKey(n);
    el.appendChild(b);
  });
}
buildPad();

function setErr(msg) { document.getElementById('lcdErr').textContent = msg || ''; }
function noop() {}
function goScanner() { window.location.href = '/'; }

function onKey(k) {
  keyBeep('key');
  if (!pin) {
    if (/^\d$/.test(k) && inputBuf.length < 6) { inputBuf += k; renderLcd(); }
    return;
  }
  if (state.status !== 'waiting') return;
  if (!/^\d$/.test(k)) return;
  const maxLen = state.method === 'BLIK' ? 6 : ((state.amount > 10000 && cardStep === 'pin') ? 4 : 0);
  if (maxLen > 0 && inputBuf.length < maxLen) {
    inputBuf += k;
    setErr('');
    renderLcd();
  }
}

async function onLcdTap() {
  if (!pin || state.status !== 'waiting' || state.method !== 'karta' || cardStep !== 'tap') return;
  keyBeep('tap');
  if (state.amount > 10000) {
    cardStep = 'pin';
    inputBuf = '';
    setErr('');
    renderLcd();
  } else {
    const d = await postAction('card_pay', {pin: ''});
    if (d) { if (d.error) setErr(d.error); else applyState(d); }
  }
}

function onYellow() {
  keyBeep('clear');
  if (!pin || state.status === 'waiting') {
    inputBuf = inputBuf.slice(0, -1);
    setErr('');
    renderLcd();
  }
}

async function onRed() {
  keyBeep('cancel');
  if (!pin) { inputBuf = ''; renderLcd(); return; }
  if (state.status === 'waiting' || state.status === 'blik_confirm' || state.status === 'processing') {
    const d = await postAction('cancel');
    if (d) applyState(d);
  } else if (state.status === 'approved' || state.status === 'declined' || state.status === 'cancelled') {
    resetAndMaybeBack();
  }
}

async function fnDecline() {
  keyBeep('cancel');
  if (!pin) return;
  if (state.status === 'waiting' || state.status === 'blik_confirm') {
    const d = await postAction('decline', {reason: 'Odrzucono przez bank (demo)'});
    if (d) applyState(d);
  }
}

async function onGreen() {
  keyBeep('ok');
  if (!pin) {
    await doPair(inputBuf);
    return;
  }
  if (state.status === 'waiting') {
    if (state.method === 'BLIK') {
      if (inputBuf.length !== 6) { setErr('Wpisz 6-cyfrowy kod BLIK'); return; }
      const d = await postAction('blik_submit', {code: inputBuf});
      if (d) { if (d.error) setErr(d.error); else applyState(d); }
    } else {
      if (cardStep === 'tap') {
        await onLcdTap();
        return;
      }
      if (inputBuf.length < 4) { setErr('Wpisz 4-cyfrowy PIN karty'); return; }
      const d = await postAction('card_pay', {pin: inputBuf});
      if (d) { if (d.error) setErr(d.error); else applyState(d); }
    }
  } else if (state.status === 'blik_confirm') {
    const d = await postAction('blik_confirm');
    if (d) applyState(d);
  } else if (state.status === 'approved' || state.status === 'declined' || state.status === 'cancelled') {
    resetAndMaybeBack();
  }
}

async function resetAndMaybeBack() {
  if (autoResetTimer) { clearTimeout(autoResetTimer); autoResetTimer = null; }
  const d = await postAction('reset');
  if (d) applyState(d);
  if (cameFromScanner) window.location.href = '/';
}

function renderLcd() {
  const main = document.getElementById('lcdMain');
  const mode = document.getElementById('lcdMode');

  if (!pin) {
    mode.textContent = 'PAROWANIE';
    const dots = inputBuf.padEnd(6, '_');
    main.innerHTML =
      `<div class="lcd-msg">Wpisz kod parowania</div>` +
      `<div class="lcd-dots">${dots}</div>` +
      `<div class="lcd-sub">Zatwierdź zielonym przyciskiem O</div>`;
    return;
  }

  if (state.status === 'idle') {
    mode.textContent = 'GOTOWY';
    main.innerHTML =
      `<div class="lcd-logo"><span>&gt;</span> AmperePOS</div>` +
      `<div class="lcd-sub">Oczekiwanie na transakcję z kasy...</div>`;
  } else if (state.status === 'waiting') {
    if (state.method === 'BLIK') {
      mode.textContent = 'BLIK (DEMO)';
      main.innerHTML =
        `<div class="lcd-amt">${state.amount_fmt}</div>` +
        `<div class="lcd-msg">Wpisz kod BLIK</div>` +
        `<div class="lcd-dots">${inputBuf.padEnd(6, '_')}</div>` +
        `<div class="lcd-sub">Zielony O = wyślij (000000 = odrzuć)</div>`;
    } else {
      mode.textContent = 'KARTA (DEMO)';
      if (cardStep === 'tap') {
        main.innerHTML =
          `<div class="lcd-amt">${state.amount_fmt}</div>` +
          `<div class="lcd-tap-zone">` +
            `<div class="tap-ring">)))</div>` +
            `<div class="lcd-msg">Zbliż kartę (dotknij ekranu)</div>` +
            `<div class="lcd-sub">Tap to pay${state.amount > 10000 ? ' • powyżej 100 zł wymagany PIN' : ''}</div>` +
          `</div>`;
      } else {
        main.innerHTML =
          `<div class="lcd-amt">${state.amount_fmt}</div>` +
          `<div class="lcd-msg">Wpisz PIN i naciśnij O</div>` +
          `<div class="lcd-dots">${'•'.repeat(inputBuf.length).padEnd(4, '_')}</div>` +
          `<div class="lcd-sub">0000 = odrzuć • Lewy „—” = odrzuć</div>`;
      }
    }
  } else if (state.status === 'processing') {
    mode.textContent = 'AUTORYZACJA';
    main.innerHTML =
      `<div class="spinner"></div>` +
      `<div class="lcd-msg">${state.message || 'Łączenie z bankiem...'}</div>` +
      `<div class="prog-wrap"><div class="prog-bar"></div></div>`;
  } else if (state.status === 'blik_confirm') {
    mode.textContent = 'BLIK BANK';
    main.innerHTML =
      `<div class="lcd-amt">${state.amount_fmt}</div>` +
      `<div class="lcd-msg">Potwierdź w aplikacji banku</div>` +
      `<div class="lcd-sub">Kod: <b>${state.blik_code}</b> • O = Zatwierdź • X = Odrzuć</div>`;
  } else if (state.status === 'approved') {
    mode.textContent = 'WYNIK';
    if (_lastFinalStatus !== 'approved') { beepApproved(); _lastFinalStatus = 'approved'; }
    main.innerHTML =
      `<div class="lcd-ok">ZATWIERDZONO</div>` +
      `<div class="lcd-summary">` +
        `<div style="font-size:22px;font-weight:900;color:#14532d">${state.amount_fmt}</div>` +
        `<div>${state.method} ${state.card_mask || ''}</div>` +
        `<div>Kod autoryzacji: <b>${state.auth_code}</b></div>` +
      `</div>`;
  } else if (state.status === 'declined') {
    mode.textContent = 'WYNIK';
    if (_lastFinalStatus !== 'declined') { beepDeclined(); _lastFinalStatus = 'declined'; }
    main.innerHTML =
      `<div class="lcd-bad">ODRZUCONO</div>` +
      `<div class="lcd-sub">${state.message || 'Odrzucono przez bank (demo)'}</div>`;
  } else if (state.status === 'cancelled') {
    mode.textContent = 'WYNIK';
    _lastFinalStatus = 'cancelled';
    main.innerHTML =
      `<div class="lcd-warn">ANULOWANO</div>` +
      `<div class="lcd-sub">${state.message || 'Transakcja przerwana'}</div>`;
  }
  if (state.status === 'idle' || state.status === 'waiting') { _lastFinalStatus = ''; }
}

function applyState(st) {
  state = st;
  if (st.tx_id !== lastTxId) {
    lastTxId = st.tx_id;
    cardStep = 'tap';
    inputBuf = '';
    setErr('');
    if (autoResetTimer) { clearTimeout(autoResetTimer); autoResetTimer = null; }
  }
  if (st.status !== lastStatus) {
    if (st.status === 'approved') {
      beep(true);
      autoResetTimer = setTimeout(resetAndMaybeBack, 3500);
    } else if (st.status === 'declined' || st.status === 'cancelled') {
      beep(false);
      autoResetTimer = setTimeout(resetAndMaybeBack, 3500);
    }
    lastStatus = st.status;
  }
  renderLcd();
}

async function doPair(code) {
  const v = (code || '').trim();
  if (!v) { setErr('Wpisz kod parowania'); return; }
  try {
    const r = await fetch('/api/pair', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({pin: v})
    });
    const d = await r.json();
    if (!r.ok || !d.ok) { setErr(d.error || 'Błędny kod'); inputBuf = ''; renderLcd(); return; }
    pin = v;
    inputBuf = '';
    localStorage.setItem('rtvpos_scanner_pin', pin);
    setErr('');
    startPolling();
  } catch (e) { setErr('Brak połączenia z kasą'); }
}

function logout() {
  pin = ''; inputBuf = '';
  localStorage.removeItem('rtvpos_scanner_pin');
  localStorage.removeItem('scanner_pin');
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  renderLcd();
}

async function postAction(action, extra={}) {
  try {
    const r = await fetch('/api/terminal/action', {
      method: 'POST',
      headers: {'Content-Type':'application/json', 'X-Scanner-Pin': pin},
      body: JSON.stringify({action, ...extra})
    });
    if (r.status === 401) { logout(); return null; }
    return await r.json();
  } catch (e) { setErr('Błąd połączenia'); return null; }
}

async function pollOnce() {
  try {
    const r = await fetch('/api/terminal/status', { headers: {'X-Scanner-Pin': pin} });
    if (r.status === 401) { logout(); return; }
    applyState(await r.json());
  } catch (e) {}
}

function startPolling() {
  if (pollTimer) clearInterval(pollTimer);
  pollOnce();
  pollTimer = setInterval(pollOnce, 600);
}

const mbInit = document.getElementById('muteBtn');
if (mbInit) mbInit.textContent = soundOn ? 'Dźwięk: ON' : 'Dźwięk: OFF';
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(() => {});
}
if (pin) startPolling();
else renderLcd();
</script>
</body>
</html>
"""
