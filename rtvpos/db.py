"""Warstwa danych (SQLite)."""
from __future__ import annotations
import csv
import hashlib
import hmac
import secrets
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from .pricing import Cart, EARN_PER_PLN
from .corrections import CorrectionLineInput, compute_correction
from .config import app_install_dir, backups_dir, migrate_legacy_file, user_data_dir


def hash_pin(pin: str) -> str:
    """Haszuje PIN przy użyciu PBKDF2-HMAC-SHA256 z losową solą."""
    raw = (pin or "").strip()
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", raw.encode("utf-8"), bytes.fromhex(salt), 120_000).hex()
    return f"pbkdf2${salt}${dk}"


def verify_pin(pin: str, stored: str) -> bool:
    """Porównuje PIN z haszem PBKDF2 (lub starym tekstem jawnym dla kompatybilności wstecznej)."""
    raw = (pin or "").strip()
    st = (stored or "").strip()
    if not raw or not st:
        return False
    if st.startswith("pbkdf2$"):
        parts = st.split("$")
        if len(parts) != 3:
            return False
        _, salt, expected = parts
        try:
            dk = hashlib.pbkdf2_hmac("sha256", raw.encode("utf-8"), bytes.fromhex(salt), 120_000).hex()
        except ValueError:
            return False
        return hmac.compare_digest(dk, expected)
    return hmac.compare_digest(raw, st)


def default_db_path() -> Path:
    data = user_data_dir()
    target_db = data / "amperepos.db"
    if target_db.exists():
        return target_db

    # Automatyczna migracja ze starej lokalizacji obok programu (.exe / repo)
    install = app_install_dir()
    for legacy_name in ("amperepos.db", "rtvpos.db"):
        legacy_db = install / legacy_name
        if legacy_db.exists() and legacy_db.resolve() != target_db.resolve():
            try:
                migrate_legacy_file(legacy_db, target_db)
                for suf in ("-wal", "-shm"):
                    side_src = Path(str(legacy_db) + suf)
                    side_dst = Path(str(target_db) + suf)
                    migrate_legacy_file(side_src, side_dst)
            except Exception:
                return legacy_db
            return target_db

    # Sprawdź także stary plik rtvpos.db w katalogu danych użytkownika
    legacy_user_db = data / "rtvpos.db"
    if legacy_user_db.exists():
        try:
            migrate_legacy_file(legacy_user_db, target_db)
        except Exception:
            return legacy_user_db
    return target_db

SCHEMA = """
CREATE TABLE IF NOT EXISTS products(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT DEFAULT '',
  ean TEXT UNIQUE, sku TEXT, price INTEGER NOT NULL, vat INTEGER DEFAULT 23,
  stock INTEGER DEFAULT 0, min_stock INTEGER DEFAULT 2, warranty_months INTEGER DEFAULT 24);
CREATE TABLE IF NOT EXISTS customers(
  id INTEGER PRIMARY KEY, card TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
  phone TEXT DEFAULT '', nip TEXT DEFAULT '', address TEXT DEFAULT '', points INTEGER DEFAULT 0,
  spent INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS sales(
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, customer_id INTEGER, total INTEGER,
  savings INTEGER, method TEXT, paid INTEGER, points_used INTEGER, points_earned INTEGER,
  cart_discount TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS sale_items(
  id INTEGER PRIMARY KEY, sale_id INTEGER, product_id INTEGER, name TEXT, qty INTEGER,
  price INTEGER, vat INTEGER, discount TEXT DEFAULT '', final INTEGER);
CREATE TABLE IF NOT EXISTS settings(
  key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS orders(
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, product_id INTEGER, product_name TEXT NOT NULL,
  qty INTEGER DEFAULT 1, customer_id INTEGER, customer_name TEXT DEFAULT '',
  phone TEXT DEFAULT '', status TEXT DEFAULT 'oczekuje', note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS order_items(
  id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL, product_id INTEGER,
  product_name TEXT NOT NULL, qty INTEGER DEFAULT 1,
  FOREIGN KEY(order_id) REFERENCES orders(id));
CREATE TABLE IF NOT EXISTS returns(
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, sale_id INTEGER NOT NULL,
  refund_total INTEGER NOT NULL, reason TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS return_items(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  return_id INTEGER NOT NULL,
  sale_id INTEGER NOT NULL,
  sale_item_id INTEGER,
  product_id INTEGER,
  name TEXT,
  qty INTEGER NOT NULL,
  amount INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS invoice_corrections(
  id INTEGER PRIMARY KEY,
  number TEXT UNIQUE NOT NULL,
  ts TEXT NOT NULL,
  sale_id INTEGER NOT NULL,
  parent_correction_id INTEGER,
  reason TEXT NOT NULL,
  settlement_mode TEXT DEFAULT 'zwrot',
  settlement_method TEXT DEFAULT '',
  actor TEXT DEFAULT '',
  before_net INTEGER DEFAULT 0,
  before_vat INTEGER DEFAULT 0,
  before_gross INTEGER DEFAULT 0,
  after_net INTEGER DEFAULT 0,
  after_vat INTEGER DEFAULT 0,
  after_gross INTEGER DEFAULT 0,
  delta_net INTEGER DEFAULT 0,
  delta_vat INTEGER DEFAULT 0,
  delta_gross INTEGER DEFAULT 0,
  note TEXT DEFAULT '',
  FOREIGN KEY(sale_id) REFERENCES sales(id),
  FOREIGN KEY(parent_correction_id) REFERENCES invoice_corrections(id));
CREATE TABLE IF NOT EXISTS invoice_correction_items(
  id INTEGER PRIMARY KEY,
  correction_id INTEGER NOT NULL,
  sale_item_id INTEGER,
  product_id INTEGER,
  name TEXT NOT NULL,
  old_qty INTEGER NOT NULL,
  new_qty INTEGER NOT NULL,
  delta_qty INTEGER NOT NULL,
  old_price INTEGER NOT NULL,
  new_price INTEGER NOT NULL,
  old_vat INTEGER NOT NULL,
  new_vat INTEGER NOT NULL,
  old_final INTEGER NOT NULL,
  new_final INTEGER NOT NULL,
  delta_gross INTEGER NOT NULL,
  restock INTEGER DEFAULT 0,
  FOREIGN KEY(correction_id) REFERENCES invoice_corrections(id));
CREATE TABLE IF NOT EXISTS claims(
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, sale_id INTEGER,
  product_id INTEGER, product_name TEXT NOT NULL, qty INTEGER DEFAULT 1,
  customer_id INTEGER, customer_name TEXT DEFAULT '', phone TEXT DEFAULT '',
  damaged INTEGER DEFAULT 1, return_to_stock INTEGER DEFAULT 0,
  resolution TEXT NOT NULL, refund_amount INTEGER DEFAULT 0,
  status TEXT DEFAULT 'przyjęta', reason TEXT DEFAULT '', note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, actor TEXT DEFAULT '',
  action TEXT NOT NULL, details TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS employees(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  login TEXT UNIQUE NOT NULL,
  pin TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'sprzedawca',
  active INTEGER DEFAULT 1,
  theme TEXT DEFAULT '',
  created_at TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS promo_codes(
  id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL, kind TEXT NOT NULL,
  value INTEGER NOT NULL, active INTEGER DEFAULT 1,
  expires_at TEXT DEFAULT '', max_uses INTEGER DEFAULT 0, uses_count INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS shifts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  opened_at TEXT NOT NULL,
  opened_by TEXT DEFAULT '',
  opening_float INTEGER NOT NULL DEFAULT 0,
  closed_at TEXT DEFAULT '',
  closed_by TEXT DEFAULT '',
  expected_cash INTEGER DEFAULT 0,
  counted_cash INTEGER DEFAULT 0,
  diff_cash INTEGER DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'open',
  note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS cash_ops(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  shift_id INTEGER,
  ts TEXT NOT NULL,
  kind TEXT NOT NULL,
  amount INTEGER NOT NULL,
  reason TEXT DEFAULT '',
  order_id INTEGER,
  actor TEXT DEFAULT '',
  role TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS parked_carts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  label TEXT DEFAULT '',
  customer_id INTEGER,
  total INTEGER DEFAULT 0,
  items_count INTEGER DEFAULT 0,
  payload_json TEXT NOT NULL,
  created_by TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS stock_movements(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  product_id INTEGER NOT NULL,
  product_name TEXT DEFAULT '',
  delta INTEGER NOT NULL,
  new_stock INTEGER NOT NULL,
  reason TEXT DEFAULT '',
  ref_type TEXT DEFAULT '',
  ref_id INTEGER,
  actor TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS pz_docs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  number TEXT UNIQUE NOT NULL,
  ts TEXT NOT NULL,
  supplier TEXT DEFAULT '',
  invoice_ref TEXT DEFAULT '',
  note TEXT DEFAULT '',
  actor TEXT DEFAULT '',
  total_cost INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS pz_items(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pz_id INTEGER NOT NULL,
  product_id INTEGER NOT NULL,
  product_name TEXT NOT NULL,
  qty INTEGER NOT NULL,
  unit_cost INTEGER DEFAULT 0,
  line_cost INTEGER DEFAULT 0);
"""

DEFAULT_SETTINGS = {
    "admin_pin": "1234",
    "cashier_pin": "0000",
    "seller_name": "RTV Elektronik Sp. z o.o.",
    "seller_nip": "123-456-78-90",
    "seller_address": "ul. Przykładowa 1, 00-001 Warszawa",
    "auto_print_docs": "1",
    "setup_completed": "0",
    "scanner_cam_timeout_sec": "30",
}

DEMO = [
    ("Telewizor LG OLED 55\" C4", "TV", "5901000000011", 579900, 23, 5, 24),
    ("Telewizor Samsung 43\" Crystal", "TV", "5901000000028", 189900, 23, 8, 24),
    ("Soundbar Sony HT-S400", "Audio", "5901000000035", 79900, 23, 6, 24),
    ("Słuchawki Sony WH-1000XM5", "Audio", "5901000000042", 129900, 23, 10, 24),
    ("Smartfon Samsung Galaxy S24", "Telefony", "5901000000059", 349900, 23, 7, 24),
    ("Laptop Lenovo IdeaPad 15", "Komputery", "5901000000066", 239900, 23, 4, 24),
    ("Kabel HDMI 2.1 2m", "Akcesoria", "5901000000073", 4999, 23, 50, 12),
    ("Pilot uniwersalny", "Akcesoria", "5901000000080", 6900, 23, 30, 12),
    ("Głośnik JBL Flip 6", "Audio", "5901000000097", 44900, 23, 12, 24),
    ("Konsola PlayStation 5", "Gaming", "5901000000103", 229900, 23, 3, 24),
]


class DB:
    def __init__(self, path: str | Path | None = None):
        if path is None:
            path = default_db_path()
        self.path = Path(path) if str(path) != ":memory:" else None
        self.c = sqlite3.connect(str(path))
        self.c.row_factory = sqlite3.Row
        self._run_migrations()

    def _run_migrations(self):
        self.c.executescript(SCHEMA)
        for col_sql in (
            "ALTER TABLE products ADD COLUMN min_stock INTEGER DEFAULT 3",
            "ALTER TABLE products ADD COLUMN warranty_months INTEGER DEFAULT 24",
            "ALTER TABLE products ADD COLUMN track_serial INTEGER DEFAULT 0",
            "ALTER TABLE sale_items ADD COLUMN serial_number TEXT DEFAULT ''",
            "ALTER TABLE employees ADD COLUMN theme TEXT DEFAULT ''",
            "ALTER TABLE customers ADD COLUMN nip TEXT DEFAULT ''",
            "ALTER TABLE customers ADD COLUMN phone TEXT DEFAULT ''",
            "ALTER TABLE customers ADD COLUMN address TEXT DEFAULT ''",
            "ALTER TABLE customers ADD COLUMN customer_type TEXT DEFAULT 'prywatny'",
            "ALTER TABLE orders ADD COLUMN email TEXT DEFAULT ''",
            "ALTER TABLE promo_codes ADD COLUMN expires_at TEXT DEFAULT ''",
            "ALTER TABLE promo_codes ADD COLUMN max_uses INTEGER DEFAULT 0",
            "ALTER TABLE promo_codes ADD COLUMN uses_count INTEGER DEFAULT 0",
            "ALTER TABLE sales ADD COLUMN doc_number TEXT DEFAULT ''",
            "ALTER TABLE sales ADD COLUMN doc_type TEXT DEFAULT 'PAR'",
            "ALTER TABLE sales ADD COLUMN note TEXT DEFAULT ''",
            "ALTER TABLE sales ADD COLUMN cashier_name TEXT DEFAULT ''",
        ):
            try:
                self.c.execute(col_sql)
            except sqlite3.OperationalError:
                pass
        # Uzupełnij customer_type dla starych baz na podstawie NIP
        self.c.execute(
            "UPDATE customers SET customer_type='firma' "
            "WHERE (customer_type IS NULL OR customer_type='' OR customer_type='prywatny') "
            "AND TRIM(COALESCE(nip,''))!=''"
        )
        # Migracja statusu odebrane -> zakończone/rozliczone
        self.c.execute("UPDATE orders SET status='zakończone/rozliczone' WHERE status='odebrane'")
        # Uzupełnij brakujące domyślne ustawienia bez nadpisywania istniejących
        for k, v in DEFAULT_SETTINGS.items():
            self.c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        # Istniejące bazy z danymi traktujemy jako już skonfigurowane (kreator nie wyskakuje po aktualizacji)
        prod_cnt = self.c.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        sale_cnt = self.c.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
        if prod_cnt > 0 or sale_cnt > 0:
            self.c.execute("UPDATE settings SET value='1' WHERE key='setup_completed' AND value='0'")
        # Domyślni pracownicy na bazie istniejących PIN-ów
        emp_cnt = self.c.execute("SELECT COUNT(*) FROM employees").fetchone()[0]
        if emp_cnt == 0:
            now_ts = datetime.now().isoformat(timespec="seconds")
            a_pin = self.get_setting("admin_pin", "1234")
            c_pin = self.get_setting("cashier_pin", "0000")
            self.c.execute(
                "INSERT OR IGNORE INTO employees(name,login,pin,role,active,created_at) VALUES(?,?,?,?,1,?)",
                ("Administrator", "ADMIN", hash_pin(a_pin), "menadzer", now_ts),
            )
            self.c.execute(
                "INSERT OR IGNORE INTO employees(name,login,pin,role,active,created_at) VALUES(?,?,?,?,1,?)",
                ("Sprzedawca", "KASA1", hash_pin(c_pin), "sprzedawca", now_ts),
            )
        else:
            # Automatyczna migracja istniejących jawnych PIN-ów do hasza PBKDF2
            plain_emps = self.c.execute(
                "SELECT id, pin FROM employees WHERE pin NOT LIKE 'pbkdf2$%'"
            ).fetchall()
            for pe in plain_emps:
                if pe["pin"]:
                    self.c.execute("UPDATE employees SET pin=? WHERE id=?", (hash_pin(pe["pin"]), pe["id"]))
        self._backfill_sale_numbers()
        self._backfill_order_items()
        self.c.commit()

    def restore_from_file(self, src: str | Path, actor: str = "menadzer") -> dict:
        import shutil
        src_path = Path(src)
        if not src_path.exists() or not src_path.is_file():
            raise FileNotFoundError("Wybrany plik bazy danych nie istnieje.")
        if self.path is None:
            raise ValueError("Przywracanie z pliku nie jest dostępne dla bazy w pamięci.")
        # Walidacja spójności i struktury pliku źródłowego
        test_conn = sqlite3.connect(str(src_path))
        try:
            chk = test_conn.execute("PRAGMA integrity_check").fetchone()
            if not chk or str(chk[0]).lower() != "ok":
                raise ValueError("Wybrany plik nie jest poprawną bazą SQLite (błąd spójności).")
            tables = {
                str(r[0]) for r in test_conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if not (tables & {"products", "sales", "customers"}):
                raise ValueError("Wybrany plik nie zawiera tabel AmperePOS / RTV-POS.")
        finally:
            test_conn.close()

        # Automatyczna kopia bezpieczeństwa przed nadpisaniem
        self.c.commit()
        bak_path = None
        if self.path.exists():
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            bak_path = self.path.with_name(f"{self.path.stem}.bak_{stamp}{self.path.suffix}")
            shutil.copy2(self.path, bak_path)

        # Podmiana pliku i uruchomienie migracji kompatybilności
        self.c.close()
        for suf in ("-wal", "-shm"):
            side = Path(str(self.path) + suf)
            if side.exists():
                try:
                    side.unlink()
                except OSError:
                    pass
        shutil.copy2(src_path, self.path)
        self.c = sqlite3.connect(str(self.path))
        self.c.row_factory = sqlite3.Row
        self._run_migrations()
        self.log_audit("RESTORE", f"Przywrócono bazę z pliku: {src_path.name}", actor=actor)
        return {
            "backup": str(bak_path) if bak_path else "",
            "products": self.c.execute("SELECT COUNT(*) FROM products").fetchone()[0],
            "customers": self.c.execute("SELECT COUNT(*) FROM customers").fetchone()[0],
            "sales": self.c.execute("SELECT COUNT(*) FROM sales").fetchone()[0],
            "orders": self.c.execute("SELECT COUNT(*) FROM orders").fetchone()[0],
        }

    def _backfill_order_items(self):
        rows = self.c.execute(
            "SELECT id, product_id, product_name, qty FROM orders o "
            "WHERE NOT EXISTS (SELECT 1 FROM order_items oi WHERE oi.order_id = o.id)"
        ).fetchall()
        for r in rows:
            self.c.execute(
                "INSERT INTO order_items(order_id,product_id,product_name,qty) VALUES(?,?,?,?)",
                (r["id"], r["product_id"], r["product_name"], max(1, int(r["qty"] or 1))),
            )

    def _backfill_sale_numbers(self):
        rows = self.c.execute(
            "SELECT s.id, s.ts, s.customer_id, c.nip, c.customer_type "
            "FROM sales s LEFT JOIN customers c ON c.id=s.customer_id "
            "WHERE s.doc_number IS NULL OR s.doc_number='' ORDER BY s.id ASC"
        ).fetchall()
        counters: dict[tuple[str, str, str], int] = {}
        for r in self.c.execute(
            "SELECT doc_type, doc_number FROM sales WHERE doc_number IS NOT NULL AND doc_number!=''"
        ).fetchall():
            parts = str(r["doc_number"]).split("/")
            if len(parts) == 4:
                key = (parts[0], parts[1], parts[2])
                try:
                    counters[key] = max(counters.get(key, 0), int(parts[3]))
                except ValueError:
                    pass
        for r in rows:
            ts = str(r["ts"] or datetime.now().isoformat())
            yr = ts[:4]
            mo = ts[5:7] if len(ts) >= 7 else "01"
            is_firm = bool(
                r["customer_id"]
                and ((r["nip"] or "").strip() or (r["customer_type"] or "") == "firma")
            )
            dtype = "FV" if is_firm else "PAR"
            key = (dtype, yr, mo)
            counters[key] = counters.get(key, 0) + 1
            num = f"{dtype}/{yr}/{mo}/{counters[key]:04d}"
            self.c.execute("UPDATE sales SET doc_type=?, doc_number=? WHERE id=?", (dtype, num, r["id"]))

    def next_doc_number(self, doc_type: str = "PAR", ts: str | None = None) -> str:
        t = ts or datetime.now().isoformat(timespec="seconds")
        yr = t[:4]
        mo = t[5:7] if len(t) >= 7 else "01"
        prefix = f"{doc_type}/{yr}/{mo}/"
        rows = self.c.execute(
            "SELECT doc_number FROM sales WHERE doc_number LIKE ?", (prefix + "%",)
        ).fetchall()
        max_seq = 0
        for r in rows:
            try:
                seq = int(str(r["doc_number"]).rsplit("/", 1)[1])
                if seq > max_seq:
                    max_seq = seq
            except (IndexError, ValueError):
                continue
        return f"{prefix}{max_seq + 1:04d}"

    def seed_demo(self):
        for k, v in DEFAULT_SETTINGS.items():
            self.c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        # Istniejące bazy z danymi traktujemy jako już skonfigurowane (kreator nie wyskakuje po aktualizacji)
        prod_cnt = self.c.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        sale_cnt = self.c.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
        if prod_cnt > 0 or sale_cnt > 0:
            self.c.execute("UPDATE settings SET value='1' WHERE key='setup_completed' AND value='0'")
        self.c.commit()
        if self.c.execute("SELECT COUNT(*) FROM products").fetchone()[0]:
            return
        for n, cat, ean, price, vat, stock, w in DEMO:
            self.c.execute("INSERT INTO products(name,category,ean,price,vat,stock,warranty_months)"
                           " VALUES(?,?,?,?,?,?,?)", (n, cat, ean, price, vat, stock, w))
        self.add_customer("K0001", "Jan Kowalski", "500100200")
        self.add_customer("K0002", "Anna Nowak", "600300400")
        self.c.commit()

    # --- produkty
    def find_product(self, q: str):
        q = q.strip()
        r = self.c.execute("SELECT * FROM products WHERE ean=? OR sku=? OR CAST(id AS TEXT)=?",
                           (q, q, q)).fetchone()
        return r

    def search_products(self, q: str = ""):
        return self.c.execute("SELECT * FROM products WHERE name LIKE ? OR category LIKE ? "
                              "OR ean LIKE ? ORDER BY name", (f"%{q}%",) * 3).fetchall()

    def add_product(self, name, category, ean, price, vat=23, stock=0, warranty=24, sku="", min_stock=2, track_serial=0):
        self.c.execute("INSERT INTO products(name,category,ean,sku,price,vat,stock,min_stock,warranty_months,track_serial)"
                       " VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (name, category, ean or None, sku or None, price, vat, stock, min_stock, warranty, 1 if track_serial else 0))
        self.c.commit()

    def update_product(self, pid, name, category, ean, price, vat=23, stock=0, warranty=24, sku="", min_stock=2, track_serial=0):
        self.c.execute(
            "UPDATE products SET name=?,category=?,ean=?,sku=?,price=?,vat=?,stock=?,min_stock=?,warranty_months=?,track_serial=?"
            " WHERE id=?",
            (name, category, ean or None, sku or None, price, vat, stock, min_stock, warranty, 1 if track_serial else 0, pid))
        self.c.commit()

    def generate_serial(self, length: int = 12) -> str:
        import secrets
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        for _ in range(50):
            cand = "".join(secrets.choice(alphabet) for _ in range(length))
            exists = self.c.execute(
                "SELECT 1 FROM sale_items WHERE UPPER(serial_number) LIKE ? LIMIT 1",
                (f"%{cand}%",),
            ).fetchone()
            if not exists:
                return cand
        return "".join(secrets.choice(alphabet) for _ in range(length))

    def delete_product(self, pid: int):
        self.c.execute("DELETE FROM products WHERE id=?", (pid,))
        self.c.commit()

    def adjust_stock(self, pid: int, delta: int, reason: str = "Korekta stanu", ref_type: str = "", ref_id: int | None = None, actor: str = ""):
        self.c.execute("UPDATE products SET stock=stock+? WHERE id=?", (delta, pid))
        prow = self.c.execute("SELECT name, stock FROM products WHERE id=?", (pid,)).fetchone()
        if prow and int(delta or 0) != 0:
            self.c.execute(
                "INSERT INTO stock_movements(ts, product_id, product_name, delta, new_stock, reason, ref_type, ref_id, actor)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    datetime.now().isoformat(timespec="seconds"),
                    int(pid),
                    str(prow["name"] or ""),
                    int(delta),
                    int(prow["stock"] or 0),
                    (reason or "Korekta stanu").strip(),
                    (ref_type or "").strip(),
                    ref_id,
                    (actor or "").strip(),
                ),
            )
        self.c.commit()

    def stock_movements_list(self, product_id: int | None = None, limit: int = 200):
        if product_id is not None:
            return self.c.execute(
                "SELECT * FROM stock_movements WHERE product_id=? ORDER BY id DESC LIMIT ?",
                (int(product_id), int(limit)),
            ).fetchall()
        return self.c.execute(
            "SELECT * FROM stock_movements ORDER BY id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()

    def _next_pz_number(self, ts: str) -> str:
        ym = ts[:7].replace("-", "/")
        prefix = f"PZ/{ym}/"
        row = self.c.execute(
            "SELECT COUNT(*) FROM pz_docs WHERE number LIKE ?", (prefix + "%",)
        ).fetchone()
        seq = int(row[0] or 0) + 1
        while self.c.execute("SELECT 1 FROM pz_docs WHERE number=?", (f"{prefix}{seq:04d}",)).fetchone():
            seq += 1
        return f"{prefix}{seq:04d}"

    def create_pz(self, supplier: str, invoice_ref: str, items: list[dict], actor: str = "", note: str = "") -> int:
        if not items:
            raise ValueError("Dokument PZ musi mieć co najmniej jedną pozycję.")
        ts = datetime.now().isoformat(timespec="seconds")
        number = self._next_pz_number(ts)
        total_cost = 0
        norm_items = []
        for it in items:
            pid = int(it["product_id"])
            qty = max(1, int(it["qty"]))
            unit_cost = max(0, int(it.get("unit_cost", 0) or 0))
            line_cost = qty * unit_cost
            total_cost += line_cost
            norm_items.append((pid, str(it["product_name"]), qty, unit_cost, line_cost))

        cur = self.c.execute(
            "INSERT INTO pz_docs(number, ts, supplier, invoice_ref, note, actor, total_cost) VALUES(?,?,?,?,?,?,?)",
            (number, ts, (supplier or "").strip(), (invoice_ref or "").strip(), (note or "").strip(), (actor or "").strip(), total_cost),
        )
        pz_id = int(cur.lastrowid)
        for pid, pname, qty, unit_cost, line_cost in norm_items:
            self.c.execute(
                "INSERT INTO pz_items(pz_id, product_id, product_name, qty, unit_cost, line_cost) VALUES(?,?,?,?,?,?)",
                (pz_id, pid, pname, qty, unit_cost, line_cost),
            )
            self.c.execute("UPDATE products SET stock=stock+? WHERE id=?", (qty, pid))
            new_stock = int(self.c.execute("SELECT stock FROM products WHERE id=?", (pid,)).fetchone()[0])
            self.c.execute(
                "INSERT INTO stock_movements(ts, product_id, product_name, delta, new_stock, reason, ref_type, ref_id, actor)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (ts, pid, pname, qty, new_stock, f"Przyjęcie {number}", "PZ", pz_id, (actor or "").strip()),
            )
        self.log_audit("PZ", f"{number}: dostawca={supplier or '-'}, poz.={len(norm_items)}, suma={total_cost} gr", actor=actor)
        self.c.commit()
        return pz_id

    def pz_list(self, limit: int = 100):
        return self.c.execute("SELECT * FROM pz_docs ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()

    def get_pz(self, pz_id: int):
        return self.c.execute("SELECT * FROM pz_docs WHERE id=?", (int(pz_id),)).fetchone()

    def pz_items(self, pz_id: int):
        return self.c.execute("SELECT * FROM pz_items WHERE pz_id=? ORDER BY id", (int(pz_id),)).fetchall()

    def import_products_csv(self, csv_path: str | Path, actor: str = "") -> tuple[int, int, int]:
        """Importuje lub aktualizuje produkty z CSV (rozdzielacz ';' lub ','). Zwraca (dodane, zaktualizowane, pominięte)."""
        p = Path(csv_path)
        text = p.read_text(encoding="utf-8-sig")
        sample = text[:2048]
        delim = ";" if sample.count(";") >= sample.count(",") else ","
        reader = csv.DictReader(text.splitlines(), delimiter=delim)
        if not reader.fieldnames:
            raise ValueError("Plik CSV nie zawiera nagłówków.")

        def _pick(row_l: dict, *keys: str) -> str:
            for k in keys:
                if k in row_l and row_l[k] is not None:
                    return str(row_l[k]).strip()
            return ""

        added = updated = skipped = 0
        for raw in reader:
            row_l = {(k or "").strip().lower(): v for k, v in raw.items()}
            name = _pick(row_l, "name", "nazwa", "produkt")
            price_s = _pick(row_l, "price", "cena", "cena_brutto", "cena brutto").replace(" ", "").replace("zł", "").replace(",", ".")
            if not name or not price_s:
                skipped += 1
                continue
            try:
                price_gr = int(round(float(price_s) * 100))
            except ValueError:
                skipped += 1
                continue
            cat = _pick(row_l, "category", "kategoria")
            ean = _pick(row_l, "ean", "kod", "barcode")
            sku = _pick(row_l, "sku")
            try:
                vat = int(_pick(row_l, "vat", "stawka_vat") or "23")
            except ValueError:
                vat = 23
            try:
                stock = int(_pick(row_l, "stock", "stan", "ilosc", "ilość") or "0")
            except ValueError:
                stock = 0
            try:
                min_s = int(_pick(row_l, "min_stock", "min", "stan_min") or "2")
            except ValueError:
                min_s = 2
            try:
                war = int(_pick(row_l, "warranty_months", "gwarancja", "gwar") or "24")
            except ValueError:
                war = 24
            sn_raw = _pick(row_l, "track_serial", "sn", "s/n").lower()
            track_sn = 1 if sn_raw in ("1", "tak", "true", "yes", "y", "t") else 0

            existing = self.c.execute("SELECT id, stock FROM products WHERE ean=?", (ean,)).fetchone() if ean else None
            if existing:
                old_stock = int(existing["stock"] or 0)
                self.update_product(existing["id"], name, cat, ean, price_gr, vat, stock, war, sku, min_s, track_serial=track_sn)
                if stock != old_stock:
                    self.c.execute(
                        "INSERT INTO stock_movements(ts, product_id, product_name, delta, new_stock, reason, ref_type, actor)"
                        " VALUES(?,?,?,?,?,?,?,?)",
                        (datetime.now().isoformat(timespec="seconds"), existing["id"], name, stock - old_stock, stock, "Import CSV", "CSV", actor),
                    )
                updated += 1
            else:
                self.add_product(name, cat, ean, price_gr, vat, stock, war, sku, min_s, track_serial=track_sn)
                new_id = self.c.execute("SELECT last_insert_rowid()").fetchone()[0]
                if stock != 0:
                    self.c.execute(
                        "INSERT INTO stock_movements(ts, product_id, product_name, delta, new_stock, reason, ref_type, actor)"
                        " VALUES(?,?,?,?,?,?,?,?)",
                        (datetime.now().isoformat(timespec="seconds"), new_id, name, stock, stock, "Import CSV", "CSV", actor),
                    )
                added += 1
        self.log_audit("IMPORT_CSV", f"dodane={added}, zaktualizowane={updated}, pominięte={skipped}", actor=actor)
        self.c.commit()
        return added, updated, skipped

    # --- klienci
    def add_customer(self, card, name, phone="", nip="", address="", customer_type=""):
        ctype = customer_type if customer_type in ("prywatny", "firma") else ("firma" if nip.strip() else "prywatny")
        self.c.execute("INSERT INTO customers(card,name,phone,nip,address,customer_type) VALUES(?,?,?,?,?,?)",
                       (card, name, phone, nip, address, ctype))
        self.c.commit()

    def update_customer(self, cid, card, name, phone="", nip="", points=0, address="", customer_type=""):
        ctype = customer_type if customer_type in ("prywatny", "firma") else ("firma" if nip.strip() else "prywatny")
        self.c.execute("UPDATE customers SET card=?,name=?,phone=?,nip=?,address=?,points=?,customer_type=? WHERE id=?",
                       (card, name, phone, nip, address, points, ctype, cid))
        self.c.commit()

    def delete_customer(self, cid: int):
        self.c.execute("DELETE FROM customers WHERE id=?", (cid,))
        self.c.commit()

    def find_customer(self, q: str):
        q = q.strip()
        return self.c.execute("SELECT * FROM customers WHERE card=? OR phone=? OR name LIKE ? "
                              "ORDER BY name LIMIT 1", (q, q, f"%{q}%")).fetchone()

    def customers(self, q: str = ""):
        if q:
            return self.c.execute("SELECT * FROM customers WHERE name LIKE ? OR card LIKE ? OR phone LIKE ? "
                                  "OR nip LIKE ? ORDER BY name", (f"%{q}%",) * 4).fetchall()
        return self.c.execute("SELECT * FROM customers ORDER BY name").fetchall()

    def sales_list(self, limit: int = 100):
        return self.c.execute(
            "SELECT s.*, c.name AS customer_name, c.nip AS customer_nip, c.phone AS customer_phone "
            "FROM sales s LEFT JOIN customers c ON c.id = s.customer_id "
            "ORDER BY s.id DESC LIMIT ?", (limit,)).fetchall()

    def search_sales(
        self,
        query: str = "",
        sale_type: str = "",
        method: str = "",
        date_from: str = "",
        date_to: str = "",
        limit: int = 300,
    ):
        sql = (
            "SELECT s.*, c.name AS customer_name, c.nip AS customer_nip, "
            "c.phone AS customer_phone, c.customer_type AS customer_type "
            "FROM sales s LEFT JOIN customers c ON c.id = s.customer_id WHERE 1=1"
        )
        params: list = []
        q = (query or "").strip()
        if q:
            like = f"%{q}%"
            sql += (
                " AND (COALESCE(s.doc_number,'') LIKE ? OR CAST(s.id AS TEXT)=? "
                "OR COALESCE(c.name,'') LIKE ? OR COALESCE(c.phone,'') LIKE ? "
                "OR COALESCE(c.nip,'') LIKE ? OR COALESCE(c.card,'') LIKE ? "
                "OR COALESCE(s.note,'') LIKE ? "
                "OR EXISTS (SELECT 1 FROM sale_items si "
                "LEFT JOIN products p ON p.id=si.product_id "
                "WHERE si.sale_id=s.id AND (si.name LIKE ? OR COALESCE(p.ean,'') LIKE ? "
                "OR COALESCE(p.sku,'') LIKE ? OR COALESCE(si.serial_number,'') LIKE ?)))"
            )
            params.extend([like, q.lstrip("#"), like, like, like, like, like, like, like, like, like])
        if sale_type == "Detaliczne":
            sql += " AND COALESCE(s.doc_type,'PAR')='PAR'"
        elif sale_type == "Na firmę":
            sql += " AND COALESCE(s.doc_type,'PAR')='FV'"
        if method and method != "Wszystkie metody":
            if method == "mieszana":
                sql += " AND s.method LIKE 'mieszana%'"
            else:
                sql += " AND (s.method=? OR s.method LIKE ?)"
                params.extend([method, f"%{method}%"])
        if date_from.strip():
            sql += " AND substr(s.ts,1,10) >= ?"
            params.append(date_from.strip())
        if date_to.strip():
            sql += " AND substr(s.ts,1,10) <= ?"
            params.append(date_to.strip())
        sql += " ORDER BY s.id DESC LIMIT ?"
        params.append(limit)
        return self.c.execute(sql, params).fetchall()

    def sale_items(self, sale_id: int):
        return self.c.execute("SELECT * FROM sale_items WHERE sale_id=? ORDER BY id", (sale_id,)).fetchall()

    def get_sale(self, sale_id: int):
        return self.c.execute(
            "SELECT s.*, c.name AS customer_name, c.nip AS customer_nip, "
            "c.address AS customer_address, c.card AS customer_card "
            "FROM sales s LEFT JOIN customers c ON c.id = s.customer_id WHERE s.id=?",
            (sale_id,),
        ).fetchone()

    def convert_sale_to_invoice(
        self,
        sale_id: int,
        buyer: dict | None = None,
        customer_id: int | None = None,
        actor: str = "",
    ) -> str:
        """Zamienia paragon (PAR) na fakturę VAT (FV), gdy podano dane firmy / NIP."""
        sale = self.get_sale(sale_id)
        if not sale:
            raise ValueError(f"Nie znaleziono sprzedaży #{sale_id}")
        cur_type = (sale["doc_type"] if "doc_type" in sale.keys() else "") or "PAR"
        cur_no = (sale["doc_number"] if "doc_number" in sale.keys() else "") or f"PAR #{sale_id:04d}"
        nip = str((buyer or {}).get("nip") or "").strip()
        is_firm = bool(nip)
        if not is_firm and customer_id:
            cu = self.c.execute("SELECT nip, customer_type FROM customers WHERE id=?", (customer_id,)).fetchone()
            if cu and ((cu["nip"] or "").strip() or (cu["customer_type"] if "customer_type" in cu.keys() else "") == "firma"):
                is_firm = True

        if cur_type == "FV":
            if customer_id and not sale["customer_id"]:
                self.c.execute("UPDATE sales SET customer_id=? WHERE id=?", (customer_id, sale_id))
                self.c.commit()
            return cur_no
        if not is_firm:
            return cur_no

        new_no = self.next_doc_number("FV", str(sale["ts"] or datetime.now().isoformat(timespec="seconds")))
        old_note = (sale["note"] if "note" in sale.keys() else "") or ""
        ref = f"Zamiana z {cur_no}"
        new_note = f"{old_note} | {ref}".strip(" |") if ref not in old_note else old_note
        target_cid = customer_id if customer_id is not None else sale["customer_id"]
        self.c.execute(
            "UPDATE sales SET doc_type='FV', doc_number=?, customer_id=?, note=? WHERE id=?",
            (new_no, target_cid, new_note, sale_id),
        )
        self.log_audit("ZAMIANA_PAR_NA_FV", f"{cur_no} -> {new_no} (sprzedaż #{sale_id})", actor=actor)
        self.c.commit()
        return new_no

    # --- ustawienia
    def get_setting(self, key: str, default: str = "") -> str:
        row = self.c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else DEFAULT_SETTINGS.get(key, default)

    def set_setting(self, key: str, value: str):
        self.c.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                       "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        self.c.commit()

    def is_first_run(self) -> bool:
        return self.get_setting("setup_completed", "0") != "1"

    # --- zamówienia (brak na stanie, wiele pozycji)
    @staticmethod
    def _order_summary(items: list[dict]) -> tuple[int | None, str, int]:
        total_qty = sum(max(1, int(it.get("qty", 1) or 1)) for it in items)
        first = items[0]
        extra = len(items) - 1
        name = str(first.get("product_name", "")).strip()
        if extra > 0:
            name = f"{name} (+{extra} poz.)"
        return first.get("product_id"), name, total_qty

    def add_order(
        self,
        product_id,
        product_name: str,
        qty: int = 1,
        customer_id=None,
        customer_name: str = "",
        phone: str = "",
        note: str = "",
        email: str = "",
        items: list[dict] | None = None,
    ) -> int:
        norm_items = (
            [
                {
                    "product_id": it.get("product_id"),
                    "product_name": str(it.get("product_name", "")).strip(),
                    "qty": max(1, int(it.get("qty", 1) or 1)),
                }
                for it in items
                if str(it.get("product_name", "")).strip()
            ]
            if items
            else [{"product_id": product_id, "product_name": product_name.strip(), "qty": max(1, int(qty or 1))}]
        )
        if not norm_items:
            raise ValueError("Zamówienie musi zawierać co najmniej jedną pozycję.")
        sum_pid, sum_name, sum_qty = self._order_summary(norm_items)
        cur = self.c.execute(
            "INSERT INTO orders(ts,product_id,product_name,qty,customer_id,customer_name,phone,status,note,email)"
            " VALUES(?,?,?,?,?,?,?,'oczekuje',?,?)",
            (datetime.now().isoformat(timespec="seconds"), sum_pid, sum_name,
             sum_qty, customer_id, customer_name, phone, note, email),
        )
        oid = cur.lastrowid
        for it in norm_items:
            self.c.execute(
                "INSERT INTO order_items(order_id,product_id,product_name,qty) VALUES(?,?,?,?)",
                (oid, it["product_id"], it["product_name"], it["qty"]),
            )
        self.c.commit()
        return oid

    def order_items_list(self, order_id: int):
        return self.c.execute(
            "SELECT * FROM order_items WHERE order_id=? ORDER BY id ASC", (order_id,)
        ).fetchall()

    def get_order(self, order_id: int):
        return self.c.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()

    def update_order(
        self,
        order_id: int,
        customer_name: str,
        phone: str,
        email: str,
        status: str,
        note: str,
        items: list[dict],
        customer_id=None,
    ):
        norm_items = [
            {
                "product_id": it.get("product_id"),
                "product_name": str(it.get("product_name", "")).strip(),
                "qty": max(1, int(it.get("qty", 1) or 1)),
            }
            for it in items
            if str(it.get("product_name", "")).strip()
        ]
        if not norm_items:
            raise ValueError("Zamówienie musi zawierać co najmniej jedną pozycję.")
        sum_pid, sum_name, sum_qty = self._order_summary(norm_items)
        try:
            self.c.execute("BEGIN")
            self.c.execute(
                "UPDATE orders SET product_id=?,product_name=?,qty=?,customer_id=?,customer_name=?,"
                "phone=?,status=?,note=?,email=? WHERE id=?",
                (sum_pid, sum_name, sum_qty, customer_id, customer_name, phone, status, note, email, order_id),
            )
            self.c.execute("DELETE FROM order_items WHERE order_id=?", (order_id,))
            for it in norm_items:
                self.c.execute(
                    "INSERT INTO order_items(order_id,product_id,product_name,qty) VALUES(?,?,?,?)",
                    (order_id, it["product_id"], it["product_name"], it["qty"]),
                )
            self.c.commit()
        except Exception:
            self.c.rollback()
            raise

    def orders_list(self, status: str = ""):
        if status:
            return self.c.execute(
                "SELECT * FROM orders WHERE status=? ORDER BY id DESC", (status,)
            ).fetchall()
        return self.c.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()

    def update_order_status(self, oid: int, status: str):
        self.c.execute("UPDATE orders SET status=? WHERE id=?", (status, oid))
        self.c.commit()

    def delete_order(self, oid: int):
        self.c.execute("DELETE FROM order_items WHERE order_id=?", (oid,))
        self.c.execute("DELETE FROM orders WHERE id=?", (oid,))
        self.c.commit()

    # --- zwroty (cały paragon lub pojedyncze pozycje / ilości)
    def returned_qty_by_item(self, sale_id: int) -> dict[int, int]:
        items = self.sale_items(sale_id)
        rows = self.c.execute(
            "SELECT sale_item_id, SUM(qty) FROM return_items WHERE sale_id=? GROUP BY sale_item_id",
            (sale_id,),
        ).fetchall()
        if rows:
            return {int(r[0]): int(r[1] or 0) for r in rows if r[0] is not None}
        # Starszy pełny zwrot bez wierszy w return_items
        legacy = self.c.execute("SELECT 1 FROM returns WHERE sale_id=? LIMIT 1", (sale_id,)).fetchone()
        if legacy:
            return {int(it["id"]): int(it["qty"]) for it in items}
        return {}

    def process_return(
        self,
        sale_id: int,
        reason: str = "",
        actor: str = "",
        restock: bool = True,
        selected_items: list[dict] | None = None,
    ) -> int:
        sale = self.get_sale(sale_id)
        if not sale:
            raise ValueError(f"Nie znaleziono paragonu #{sale_id}")
        items = self.sale_items(sale_id)
        by_id = {int(it["id"]): it for it in items}
        already = self.returned_qty_by_item(sale_id)

        to_return: list[tuple] = []
        if selected_items is None:
            for it in items:
                rem = int(it["qty"]) - already.get(int(it["id"]), 0)
                if rem > 0:
                    amt = int(it["final"]) if rem == int(it["qty"]) else round(int(it["final"]) * rem / max(1, int(it["qty"])))
                    to_return.append((it, rem, amt))
        else:
            for sel in selected_items:
                sid_item = int(sel["sale_item_id"])
                qty = int(sel["qty"])
                if sid_item not in by_id:
                    raise ValueError(f"Nie znaleziono pozycji sprzedaży #{sid_item}.")
                it = by_id[sid_item]
                rem = int(it["qty"]) - already.get(sid_item, 0)
                if qty < 1 or qty > rem:
                    raise ValueError(f"Nieprawidłowa ilość do zwrotu dla „{it['name']}” (dostępne: {rem} szt.).")
                amt = int(it["final"]) if qty == int(it["qty"]) else round(int(it["final"]) * qty / max(1, int(it["qty"])))
                to_return.append((it, qty, amt))

        if not to_return:
            raise ValueError("Brak pozycji dostępnych do zwrotu (dokument został już w pełni zwrócony).")

        refund_total = sum(amt for _, _, amt in to_return)
        if restock:
            for it, qty, _ in to_return:
                if it["product_id"]:
                    self.c.execute("UPDATE products SET stock=stock+? WHERE id=?", (qty, it["product_id"]))

        if sale["customer_id"] and refund_total > 0:
            sale_tot = max(1, int(sale["total"] or 0))
            pts_earn_rev = round(int(sale["points_earned"] or 0) * refund_total / sale_tot)
            pts_used_rev = round(int(sale["points_used"] or 0) * refund_total / sale_tot)
            self.c.execute(
                "UPDATE customers SET points=MAX(0, points-?+?), spent=MAX(0, spent-?) WHERE id=?",
                (pts_earn_rev, pts_used_rev, refund_total, sale["customer_id"]),
            )

        ts = datetime.now().isoformat(timespec="seconds")
        cur = self.c.execute(
            "INSERT INTO returns(ts,sale_id,refund_total,reason) VALUES(?,?,?,?)",
            (ts, sale_id, refund_total, reason),
        )
        rid = cur.lastrowid
        for it, qty, amt in to_return:
            self.c.execute(
                "INSERT INTO return_items(return_id,sale_id,sale_item_id,product_id,name,qty,amount)"
                " VALUES(?,?,?,?,?,?,?)",
                (rid, sale_id, int(it["id"]), it["product_id"], it["name"], qty, amt),
            )
        is_partial = (len(to_return) < len(items)) or any(qty < int(it["qty"]) for it, qty, _ in to_return)
        stock_note = "powrót na magazyn" if restock else "BEZ powrotu na magazyn (uszkodzony)"
        items_desc = ", ".join(f"{qty}x {it['name']}" for it, qty, _ in to_return)
        self.c.execute(
            "INSERT INTO audit_log(ts,actor,action,details) VALUES(?,?,?,?)",
            (
                ts,
                actor,
                "ZWROT_CZĘŚCIOWY" if is_partial else "ZWROT",
                f"Dokument #{sale_id} ({items_desc}), kwota {refund_total/100:.2f} zł, {stock_note}, powód: {reason or '-'}",
            ),
        )
        self.c.commit()
        return rid

    def returns_list(self, limit: int = 100):
        return self.c.execute("SELECT * FROM returns ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    # --- korekty faktur / paragonów (częściowe, pełne, cenowe, VAT, wielokrotne)
    def next_correction_number(self, year: str | None = None) -> str:
        yr = year or datetime.now().strftime("%Y")
        prefix = f"FK/{yr}/"
        rows = self.c.execute(
            "SELECT number FROM invoice_corrections WHERE number LIKE ?", (prefix + "%",)
        ).fetchall()
        max_seq = 0
        for r in rows:
            try:
                seq = int(str(r["number"]).rsplit("/", 1)[1])
                if seq > max_seq:
                    max_seq = seq
            except (IndexError, ValueError):
                continue
        return f"{prefix}{max_seq + 1:04d}"

    def current_sale_state(self, sale_id: int) -> list[dict]:
        """Zwraca bieżący stan każdej pozycji sprzedaży po zastosowaniu dotychczasowych korekt."""
        items = self.sale_items(sale_id)
        if not items:
            return []
        corr_rows = self.c.execute(
            "SELECT ci.* FROM invoice_correction_items ci "
            "JOIN invoice_corrections c ON c.id = ci.correction_id "
            "WHERE c.sale_id=? ORDER BY c.id ASC, ci.id ASC",
            (sale_id,),
        ).fetchall()
        last_by_item: dict[int, sqlite3.Row] = {}
        for cr in corr_rows:
            if cr["sale_item_id"] is not None:
                last_by_item[cr["sale_item_id"]] = cr

        state: list[dict] = []
        for it in items:
            last = last_by_item.get(it["id"])
            if last is not None:
                cur_qty = last["new_qty"]
                cur_price = last["new_price"]
                cur_vat = last["new_vat"]
                cur_final = last["new_final"]
            else:
                cur_qty = it["qty"]
                cur_price = round(it["final"] / it["qty"]) if it["qty"] else it["price"]
                cur_vat = it["vat"]
                cur_final = it["final"]
            state.append({
                "sale_item_id": it["id"],
                "product_id": it["product_id"],
                "name": it["name"],
                "orig_qty": it["qty"],
                "orig_price": it["price"],
                "orig_vat": it["vat"],
                "orig_final": it["final"],
                "current_qty": cur_qty,
                "current_price": cur_price,
                "current_vat": cur_vat,
                "current_final": cur_final,
            })
        return state

    def create_correction(
        self,
        sale_id: int,
        changes: list[dict],
        reason: str,
        settlement_method: str = "",
        actor: str = "",
        note: str = "",
        parent_correction_id: int | None = None,
        _fail_hook=None,
    ) -> int:
        """Tworzy korektę w jednej transakcji atomowej (rollback przy błędzie)."""
        sale = self.get_sale(sale_id)
        if not sale:
            raise ValueError(f"Nie znaleziono dokumentu sprzedaży #{sale_id}.")
        existing_ret = self.c.execute("SELECT id FROM returns WHERE sale_id=?", (sale_id,)).fetchone()
        if existing_ret:
            raise ValueError(f"Dla dokumentu #{sale_id} wykonano już pełny zwrot (#{existing_ret[0]}).")

        state = self.current_sale_state(sale_id)
        if not state:
            raise ValueError(f"Dokument #{sale_id} nie posiada pozycji do korekty.")
        state_by_id = {s["sale_item_id"]: s for s in state}
        changes_by_id = {int(ch["sale_item_id"]): ch for ch in changes if ch.get("sale_item_id") is not None}

        line_inputs: list[CorrectionLineInput] = []
        max_reducible: dict[int, int] = {}
        for s in state:
            sid_item = s["sale_item_id"]
            max_reducible[sid_item] = s["current_qty"]
            ch = changes_by_id.get(sid_item)
            if ch is not None:
                new_qty = int(ch.get("new_qty", s["current_qty"]))
                new_price = int(ch.get("new_price", s["current_price"]))
                new_vat = int(ch.get("new_vat", s["current_vat"]))
                restock = bool(ch.get("restock", False))
            else:
                new_qty = s["current_qty"]
                new_price = s["current_price"]
                new_vat = s["current_vat"]
                restock = False
            line_inputs.append(
                CorrectionLineInput(
                    sale_item_id=sid_item,
                    product_id=s["product_id"],
                    name=s["name"],
                    old_qty=s["current_qty"],
                    old_price=s["current_price"],
                    old_vat=s["current_vat"],
                    old_final=s["current_final"],
                    new_qty=new_qty,
                    new_price=new_price,
                    new_vat=new_vat,
                    restock=restock,
                )
            )

        plan = compute_correction(line_inputs, reason=reason, max_reducible_by_item=max_reducible)

        if parent_correction_id is None:
            last_corr = self.c.execute(
                "SELECT id FROM invoice_corrections WHERE sale_id=? ORDER BY id DESC LIMIT 1",
                (sale_id,),
            ).fetchone()
            parent_correction_id = last_corr["id"] if last_corr else None

        ts = datetime.now().isoformat(timespec="seconds")
        number = self.next_correction_number(ts[:4])
        method = (settlement_method or sale["method"] or "gotówka").strip()

        try:
            self.c.execute("BEGIN")
            cur = self.c.execute(
                "INSERT INTO invoice_corrections("
                "number,ts,sale_id,parent_correction_id,reason,settlement_mode,settlement_method,actor,"
                "before_net,before_vat,before_gross,after_net,after_vat,after_gross,"
                "delta_net,delta_vat,delta_gross,note)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    number, ts, sale_id, parent_correction_id, reason.strip(),
                    plan.settlement_mode, method, actor,
                    plan.before_net, plan.before_vat, plan.before_gross,
                    plan.after_net, plan.after_vat, plan.after_gross,
                    plan.delta_net, plan.delta_vat, plan.delta_gross, note.strip(),
                ),
            )
            corr_id = cur.lastrowid

            for ln in plan.lines:
                self.c.execute(
                    "INSERT INTO invoice_correction_items("
                    "correction_id,sale_item_id,product_id,name,old_qty,new_qty,delta_qty,"
                    "old_price,new_price,old_vat,new_vat,old_final,new_final,delta_gross,restock)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        corr_id, ln.sale_item_id, ln.product_id, ln.name,
                        ln.old_qty, ln.new_qty, ln.delta_qty,
                        ln.old_price, ln.new_price, ln.old_vat, ln.new_vat,
                        ln.old_final, ln.new_final, ln.delta_gross,
                        1 if ln.restock else 0,
                    ),
                )
                if ln.product_id:
                    if ln.delta_qty < 0 and ln.restock:
                        self.c.execute(
                            "UPDATE products SET stock=stock+? WHERE id=?",
                            (-ln.delta_qty, ln.product_id),
                        )
                    elif ln.delta_qty > 0:
                        row = self.c.execute("SELECT stock FROM products WHERE id=?", (ln.product_id,)).fetchone()
                        if row and row[0] < ln.delta_qty:
                            raise ValueError(
                                f"Brak wystarczającego stanu dla '{ln.name}' do zwiększenia ilości "
                                f"(dostępne: {row[0]} szt., potrzeba: {ln.delta_qty} szt.)."
                            )
                        self.c.execute(
                            "UPDATE products SET stock=stock-? WHERE id=?",
                            (ln.delta_qty, ln.product_id),
                        )

            if sale["customer_id"] and plan.delta_gross != 0:
                pts_delta = (abs(plan.delta_gross) // 100) * EARN_PER_PLN
                if plan.delta_gross < 0:
                    pts_delta = -pts_delta
                self.c.execute(
                    "UPDATE customers SET points=MAX(0, points+?), spent=MAX(0, spent+?) WHERE id=?",
                    (pts_delta, plan.delta_gross, sale["customer_id"]),
                )

            if _fail_hook is not None:
                _fail_hook()

            self.c.execute(
                "INSERT INTO audit_log(ts,actor,action,details) VALUES(?,?,?,?)",
                (
                    ts, actor, "KOREKTA_FV",
                    f"{number} do #{sale_id} | {plan.settlement_mode} ({method}) | "
                    f"różnica {plan.delta_gross/100:+.2f} zł | powód: {reason.strip()}",
                ),
            )
            self.c.commit()
            return corr_id
        except Exception:
            self.c.rollback()
            raise

    def corrections_list(self, sale_id: int | None = None, start_date: str | None = None, end_date: str | None = None):
        sql = "SELECT * FROM invoice_corrections WHERE 1=1"
        params: list = []
        if sale_id is not None:
            sql += " AND sale_id=?"
            params.append(sale_id)
        if start_date and end_date:
            sql += " AND substr(ts,1,10) BETWEEN ? AND ?"
            params.extend([start_date, end_date])
        sql += " ORDER BY id DESC"
        return self.c.execute(sql, params).fetchall()

    def get_correction(self, correction_id: int):
        return self.c.execute("SELECT * FROM invoice_corrections WHERE id=?", (correction_id,)).fetchone()

    def correction_items(self, correction_id: int):
        return self.c.execute(
            "SELECT * FROM invoice_correction_items WHERE correction_id=? ORDER BY id ASC",
            (correction_id,),
        ).fetchall()

    def correction_summary_by_sale(self) -> dict[int, tuple[int, int]]:
        rows = self.c.execute(
            "SELECT sale_id, COUNT(*) cnt, COALESCE(SUM(delta_gross),0) dg "
            "FROM invoice_corrections GROUP BY sale_id"
        ).fetchall()
        return {r["sale_id"]: (r["cnt"], r["dg"]) for r in rows}

    # --- reklamacje (zwrot pieniędzy / wymiana / naprawa-serwis)
    def add_claim(
        self,
        sale_id,
        product_id,
        product_name: str,
        qty: int = 1,
        customer_id=None,
        customer_name: str = "",
        phone: str = "",
        damaged: bool = True,
        return_to_stock: bool = False,
        resolution: str = "naprawa",
        refund_amount: int = 0,
        reason: str = "",
        note: str = "",
        actor: str = "",
    ) -> int:
        if resolution not in ("zwrot", "wymiana", "naprawa"):
            raise ValueError(f"Nieznany sposób rozpatrzenia reklamacji: {resolution}")
        qty = max(1, int(qty))
        effective_restock = bool(return_to_stock) and not bool(damaged) and resolution == "zwrot"
        if resolution == "wymiana" and product_id:
            row = self.c.execute("SELECT stock FROM products WHERE id=?", (product_id,)).fetchone()
            if not row or row[0] < qty:
                avail = row[0] if row else 0
                raise ValueError(f"Brak wystarczającej ilości na stanie do wymiany (dostępne: {avail} szt.).")
            self.c.execute("UPDATE products SET stock=stock-? WHERE id=?", (qty, product_id))
        elif effective_restock and product_id:
            self.c.execute("UPDATE products SET stock=stock+? WHERE id=?", (qty, product_id))
        if resolution == "zwrot" and customer_id and refund_amount > 0:
            self.c.execute("UPDATE customers SET spent=MAX(0, spent-?) WHERE id=?", (refund_amount, customer_id))
        status = "przyjęta" if resolution == "naprawa" else "zakończona"
        cur = self.c.execute(
            "INSERT INTO claims(ts,sale_id,product_id,product_name,qty,customer_id,customer_name,phone,"
            "damaged,return_to_stock,resolution,refund_amount,status,reason,note)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                datetime.now().isoformat(timespec="seconds"),
                sale_id, product_id, product_name, qty, customer_id, customer_name, phone,
                1 if damaged else 0, 1 if effective_restock else 0, resolution,
                max(0, int(refund_amount)), status, reason, note,
            ),
        )
        cid = cur.lastrowid
        res_labels = {"zwrot": "zwrot pieniędzy", "wymiana": "wymiana towaru", "naprawa": "naprawa/serwis"}
        stock_info = "wrócił na magazyn" if effective_restock else ("wydano nową sztukę z magazynu" if resolution == "wymiana" else "NIE wrócił na magazyn")
        self.log_audit(
            "REKLAMACJA",
            f"#{cid} {product_name} x{qty} | {res_labels[resolution]} | {stock_info}"
            + (f" | kwota {refund_amount/100:.2f} zł" if resolution == "zwrot" else "")
            + (f" | powód: {reason}" if reason else ""),
            actor,
        )
        self.c.commit()
        return cid

    def claims_list(self, status: str = "", resolution: str = ""):
        sql = (
            "SELECT c.*, COALESCE(s.doc_number, '') AS doc_number, "
            "COALESCE(s.doc_type, '') AS doc_type, "
            "COALESCE(s.ts, '') AS sale_ts, "
            "COALESCE(s.total, 0) AS sale_total "
            "FROM claims c LEFT JOIN sales s ON s.id = c.sale_id WHERE 1=1"
        )
        params: list = []
        if status:
            sql += " AND c.status=?"
            params.append(status)
        if resolution:
            sql += " AND c.resolution=?"
            params.append(resolution)
        sql += " ORDER BY c.id DESC"
        return self.c.execute(sql, params).fetchall()

    def update_claim_status(self, cid: int, status: str, actor: str = ""):
        self.c.execute("UPDATE claims SET status=? WHERE id=?", (status, cid))
        self.log_audit("REKLAMACJA", f"Zmiana statusu reklamacji #{cid} na: {status}", actor)
        self.c.commit()

    def delete_claim(self, cid: int):
        self.c.execute("DELETE FROM claims WHERE id=?", (cid,))
        self.c.commit()

    # --- pracownicy (wielu użytkowników z własnym loginem i rolą)
    def employees_list(self, include_inactive: bool = True):
        if include_inactive:
            return self.c.execute("SELECT id, name, login, role, active, theme, created_at FROM employees ORDER BY role DESC, name ASC").fetchall()
        return self.c.execute("SELECT id, name, login, role, active, theme, created_at FROM employees WHERE active=1 ORDER BY role DESC, name ASC").fetchall()

    def get_employee(self, emp_id: int):
        return self.c.execute("SELECT id, name, login, role, active, theme, created_at FROM employees WHERE id=?", (emp_id,)).fetchone()

    def set_employee_theme(self, emp_id: int, mode: str):
        val = "light" if (mode or "").lower() == "light" else "dark"
        self.c.execute("UPDATE employees SET theme=? WHERE id=?", (val, emp_id))
        self.c.commit()

    def add_employee(self, name: str, login: str, pin: str, role: str = "sprzedawca") -> int:
        nm = name.strip()
        lg = login.strip().upper()
        pn = pin.strip()
        rl = role if role in ("sprzedawca", "menadzer") else "sprzedawca"
        if not nm or not lg:
            raise ValueError("Imię i nazwisko oraz login są wymagane.")
        if not pn.isdigit() or not (4 <= len(pn) <= 8):
            raise ValueError("PIN musi składać się z 4-8 cyfr.")
        if self.c.execute("SELECT 1 FROM employees WHERE UPPER(login)=?", (lg,)).fetchone():
            raise ValueError(f"Login „{lg}” jest już zajęty.")
        cur = self.c.execute(
            "INSERT INTO employees(name,login,pin,role,active,created_at) VALUES(?,?,?,?,1,?)",
            (nm, lg, hash_pin(pn), rl, datetime.now().isoformat(timespec="seconds")),
        )
        self.c.commit()
        return cur.lastrowid

    def update_employee(self, emp_id: int, name: str, login: str, role: str, pin: str | None = None, active: int = 1):
        nm = name.strip()
        lg = login.strip().upper()
        rl = role if role in ("sprzedawca", "menadzer") else "sprzedawca"
        if not nm or not lg:
            raise ValueError("Imię i nazwisko oraz login są wymagane.")
        if self.c.execute("SELECT 1 FROM employees WHERE UPPER(login)=? AND id!=?", (lg, emp_id)).fetchone():
            raise ValueError(f"Login „{lg}” jest już zajęty.")
        if not active or rl != "menadzer":
            other_mgr = self.c.execute(
                "SELECT COUNT(*) FROM employees WHERE role='menadzer' AND active=1 AND id!=?",
                (emp_id,),
            ).fetchone()[0]
            if other_mgr == 0:
                raise ValueError("W systemie musi pozostać co najmniej jeden aktywny menadżer.")
        if pin is not None and pin.strip() != "":
            pn = pin.strip()
            if not pn.isdigit() or not (4 <= len(pn) <= 8):
                raise ValueError("PIN musi składać się z 4-8 cyfr.")
            self.c.execute(
                "UPDATE employees SET name=?, login=?, role=?, pin=?, active=? WHERE id=?",
                (nm, lg, rl, hash_pin(pn), 1 if active else 0, emp_id),
            )
        else:
            self.c.execute(
                "UPDATE employees SET name=?, login=?, role=?, active=? WHERE id=?",
                (nm, lg, rl, 1 if active else 0, emp_id),
            )
        self.c.commit()

    def delete_employee(self, emp_id: int):
        row = self.c.execute("SELECT role, active FROM employees WHERE id=?", (emp_id,)).fetchone()
        if not row:
            return
        if row["role"] == "menadzer" and row["active"]:
            other_mgr = self.c.execute(
                "SELECT COUNT(*) FROM employees WHERE role='menadzer' AND active=1 AND id!=?",
                (emp_id,),
            ).fetchone()[0]
            if other_mgr == 0:
                raise ValueError("Nie można usunąć ostatniego aktywnego menadżera.")
        self.c.execute("DELETE FROM employees WHERE id=?", (emp_id,))
        self.c.commit()

    def auth_employee(self, login: str, pin: str):
        lg = (login or "").strip().upper()
        pn = (pin or "").strip()
        if not lg or not pn:
            return None
        row = self.c.execute(
            "SELECT id, name, login, pin, role, active, theme FROM employees WHERE UPPER(login)=? AND active=1",
            (lg,),
        ).fetchone()
        if row and verify_pin(pn, row["pin"]):
            return self.c.execute(
                "SELECT id, name, login, role, active, theme FROM employees WHERE id=?",
                (row["id"],),
            ).fetchone()
        return None

    def auth_by_pin(self, pin: str):
        pn = (pin or "").strip()
        if not pn:
            return None
        rows = self.c.execute(
            "SELECT id, name, login, pin, role, active, theme FROM employees WHERE active=1 ORDER BY CASE WHEN role='menadzer' THEN 0 ELSE 1 END"
        ).fetchall()
        for row in rows:
            if verify_pin(pn, row["pin"]):
                return self.c.execute(
                    "SELECT id, name, login, role, active, theme FROM employees WHERE id=?",
                    (row["id"],),
                ).fetchone()
        return None

    # --- dziennik zdarzeń (audyt)
    def log_audit(self, action: str, details: str = "", actor: str = ""):
        self.c.execute(
            "INSERT INTO audit_log(ts,actor,action,details) VALUES(?,?,?,?)",
            (datetime.now().isoformat(timespec="seconds"), actor, action, details),
        )
        self.c.commit()

    def audit_list(self, limit: int = 100):
        return self.c.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def auto_backup(self, keep: int = 7) -> str:
        """Automatyczna kopia zapasowa do backups/amperepos_YYYYMMDD.db z rotacją ostatnich `keep` dni."""
        import shutil
        if self.path is None or not self.path.exists():
            return ""
        self.c.commit()
        try:
            in_user_dir = self.path.resolve().parent == user_data_dir().resolve()
        except Exception:
            in_user_dir = False
        bdir = backups_dir() if in_user_dir else (self.path.parent / "backups")
        bdir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d")
        dst = bdir / f"{self.path.stem}_{stamp}{self.path.suffix}"
        shutil.copy2(self.path, dst)
        files = sorted(bdir.glob(f"{self.path.stem}_*{self.path.suffix}"), key=lambda p: p.name, reverse=True)
        for old in files[max(1, int(keep)):]:
            try:
                old.unlink()
            except OSError:
                pass
        return str(dst)

    def clear_data(self, seed_demo: bool = False):
        """Czyści dane biznesowe (zachowuje ustawienia i kody PIN). Opcjonalnie wgrywa dane demo."""
        for tbl in (
            "invoice_correction_items", "invoice_corrections",
            "return_items", "returns", "sale_items", "sales", "claims", "order_items", "orders",
            "promo_codes", "products", "customers", "audit_log",
        ):
            self.c.execute(f"DELETE FROM {tbl}")
        self.c.commit()
        if seed_demo:
            self.seed_demo()

    # --- kody rabatowe (kupony)
    def add_promo(self, code: str, kind: str, value: int, expires_at: str = "", max_uses: int = 0):
        self.c.execute(
            "INSERT INTO promo_codes(code,kind,value,active,expires_at,max_uses,uses_count)"
            " VALUES(?,?,?,1,?,?,0)",
            (code.strip().upper(), kind, value, expires_at.strip(), max(0, int(max_uses or 0))),
        )
        self.c.commit()

    def find_promo(self, code: str):
        row = self.c.execute(
            "SELECT * FROM promo_codes WHERE code=? AND active=1",
            (code.strip().upper(),),
        ).fetchone()
        if not row:
            return None
        today = datetime.now().strftime("%Y-%m-%d")
        if row["expires_at"] and row["expires_at"] < today:
            return None
        if row["max_uses"] and row["uses_count"] >= row["max_uses"]:
            return None
        return row

    def use_promo(self, code: str):
        self.c.execute("UPDATE promo_codes SET uses_count=uses_count+1 WHERE code=?", (code.strip().upper(),))
        self.c.commit()

    def promos_list(self):
        return self.c.execute("SELECT * FROM promo_codes ORDER BY code").fetchall()

    def delete_promo(self, pid: int):
        self.c.execute("DELETE FROM promo_codes WHERE id=?", (pid,))
        self.c.commit()

    def next_card(self, customer_type: str = "prywatny") -> str:
        import random
        prefix = "FR" if customer_type == "firma" else "KL"
        for _ in range(100):
            cand = f"{prefix}-{random.randint(10000000, 99999999)}"
            if not self.c.execute("SELECT 1 FROM customers WHERE card=?", (cand,)).fetchone():
                return cand
        n = self.c.execute("SELECT COUNT(*) FROM customers").fetchone()[0] + 1
        return f"{prefix}-{n:08d}"

    def find_customer_by_card(self, code: str):
        q = code.strip().upper()
        if not q:
            return None
        return self.c.execute("SELECT * FROM customers WHERE UPPER(card)=?", (q,)).fetchone()

    # --- sprzedaż
    def finalize_sale(self, cart: Cart, customer_id, method: str, paid: int, note: str = "", serials_map: dict[int, list[str]] | None = None, cashier_name: str = "") -> int:
        earned = cart.points_earned if customer_id else 0
        used = cart.points_used if customer_id else 0
        ts = datetime.now().isoformat(timespec="seconds")
        doc_type = "PAR"
        if customer_id:
            cu = self.c.execute("SELECT nip, customer_type FROM customers WHERE id=?", (customer_id,)).fetchone()
            if cu and ((cu["nip"] or "").strip() or (cu["customer_type"] if "customer_type" in cu.keys() else "") == "firma"):
                doc_type = "FV"
        doc_number = self.next_doc_number(doc_type, ts)
        cur = self.c.execute(
            "INSERT INTO sales(ts,customer_id,total,savings,method,paid,points_used,points_earned,cart_discount,doc_type,doc_number,note,cashier_name)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ts, customer_id, cart.total,
             cart.total_savings, method, paid, used, earned,
             cart.discount.label() if cart.discount else "",
             doc_type, doc_number, note.strip(), cashier_name.strip()))
        sid = cur.lastrowid
        used_serials: set[str] = set()
        for idx, (l, final) in enumerate(zip(cart.lines, cart.line_finals())):
            serial_txt = ""
            if serials_map is not None and idx in serials_map:
                vals = [str(s).strip() for s in serials_map[idx] if str(s).strip()]
                serial_txt = ", ".join(vals)
            else:
                prow = self.c.execute("SELECT track_serial FROM products WHERE id=?", (l.product_id,)).fetchone()
                if prow and prow[0]:
                    gen_list: list[str] = []
                    for _ in range(max(1, int(l.qty))):
                        sn = self.generate_serial()
                        while sn in used_serials:
                            sn = self.generate_serial()
                        used_serials.add(sn)
                        gen_list.append(sn)
                    serial_txt = ", ".join(gen_list)
            self.c.execute("INSERT INTO sale_items(sale_id,product_id,name,qty,price,vat,discount,final,serial_number)"
                           " VALUES(?,?,?,?,?,?,?,?,?)",
                           (sid, l.product_id, l.name, l.qty, l.price, l.vat,
                            l.discount.label() if l.discount else "", final, serial_txt))
            self.c.execute("UPDATE products SET stock=stock-? WHERE id=?", (l.qty, l.product_id))
        if customer_id:
            self.c.execute("UPDATE customers SET points=points-?+?, spent=spent+? WHERE id=?",
                           (used, earned, cart.total, customer_id))
        self.c.commit()
        return sid

    def daily_report(self, day: str | None = None):
        day = day or datetime.now().strftime("%Y-%m-%d")
        s = self.c.execute("SELECT COUNT(*) n, COALESCE(SUM(total),0) t, COALESCE(SUM(savings),0) d "
                           "FROM sales WHERE ts LIKE ?", (day + "%",)).fetchone()
        by = self.c.execute("SELECT method, COUNT(*) n, SUM(total) t FROM sales WHERE ts LIKE ? "
                            "GROUP BY method", (day + "%",)).fetchall()
        top = self.c.execute("SELECT i.name, SUM(i.qty) q, SUM(i.final) t FROM sale_items i "
                             "JOIN sales s ON s.id=i.sale_id WHERE s.ts LIKE ? GROUP BY i.name "
                             "ORDER BY t DESC LIMIT 5", (day + "%",)).fetchall()
        return day, s, by, top

    # ---------- ZMIANY KASOWE, KP/KW, ZALICZKI I ODŁOŻONE KOSZYKI (ETAP 2)
    def current_shift(self):
        return self.c.execute("SELECT * FROM shifts WHERE status='open' ORDER BY id DESC LIMIT 1").fetchone()

    def get_shift(self, shift_id: int):
        return self.c.execute("SELECT * FROM shifts WHERE id=?", (shift_id,)).fetchone()

    def shifts_list(self, limit: int = 50):
        return self.c.execute("SELECT * FROM shifts ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def open_shift(self, opening_float: int, actor: str, note: str = "") -> int:
        existing = self.current_shift()
        if existing:
            return int(existing["id"])
        ts = datetime.now().isoformat(timespec="seconds")
        cur = self.c.execute(
            "INSERT INTO shifts(opened_at, opened_by, opening_float, status, note) VALUES(?,?,?,'open',?)",
            (ts, actor.strip(), max(0, int(opening_float or 0)), note.strip()),
        )
        sid = int(cur.lastrowid)
        self.log_audit("ZMIANA_OTWARCIE", f"Zmiana #{sid}, pogotowie: {opening_float} gr", actor=actor)
        self.c.commit()
        return sid

    def add_cash_op(
        self,
        kind: str,
        amount: int,
        reason: str,
        actor: str,
        role: str = "",
        shift_id: int | None = None,
        order_id: int | None = None,
    ) -> int:
        k = (kind or "").strip().upper()
        if k not in ("KP", "KW"):
            raise ValueError("Dozwolone typy operacji kasowych: KP lub KW.")
        amt = int(amount or 0)
        if amt <= 0:
            raise ValueError("Kwota musi być większa od 0.")
        if shift_id is None:
            sh = self.current_shift()
            shift_id = int(sh["id"]) if sh else None
        ts = datetime.now().isoformat(timespec="seconds")
        cur = self.c.execute(
            "INSERT INTO cash_ops(shift_id, ts, kind, amount, reason, order_id, actor, role) VALUES(?,?,?,?,?,?,?,?)",
            (shift_id, ts, k, amt, (reason or "").strip(), order_id, (actor or "").strip(), (role or "").strip()),
        )
        op_id = int(cur.lastrowid)
        ord_info = f" (zaliczka do zam. #{order_id})" if order_id else ""
        self.log_audit(k, f"{k} #{op_id}: {amt} gr{ord_info} | {(reason or '').strip()}", actor=actor or role)
        self.c.commit()
        return op_id

    def cash_ops_list(self, shift_id: int | None = None, limit: int = 100):
        if shift_id is not None:
            return self.c.execute(
                "SELECT * FROM cash_ops WHERE shift_id=? ORDER BY id DESC LIMIT ?", (shift_id, limit)
            ).fetchall()
        return self.c.execute("SELECT * FROM cash_ops ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def get_cash_op(self, op_id: int):
        return self.c.execute("SELECT * FROM cash_ops WHERE id=?", (op_id,)).fetchone()

    def order_deposit_total(self, order_id: int) -> int:
        row = self.c.execute(
            "SELECT COALESCE(SUM(amount),0) FROM cash_ops WHERE kind='KP' AND order_id=?",
            (order_id,),
        ).fetchone()
        return int(row[0] or 0)

    def _cash_from_method(self, method: str, total: int) -> int:
        """Wyciąga część gotówkową z nazwy metody płatności (obsługuje płatności mieszane)."""
        import re
        m = (method or "").strip().lower()
        if m == "gotówka" or m == "gotowka":
            return int(total or 0)
        if "got" in m:
            mt = re.search(r"got\.?\s*([0-9]+(?:[.,][0-9]{1,2})?)", m)
            if mt:
                try:
                    return int(round(float(mt.group(1).replace(",", ".")) * 100))
                except ValueError:
                    pass
        return 0

    def shift_summary(self, shift_id: int) -> dict:
        sh = self.get_shift(shift_id)
        if not sh:
            raise ValueError("Nie znaleziono zmiany.")
        t_start = sh["opened_at"]
        t_end = sh["closed_at"] or "9999-12-31T23:59:59"

        sales_rows = self.c.execute(
            "SELECT id, ts, total, method FROM sales WHERE ts>=? AND ts<=? ORDER BY id",
            (t_start, t_end),
        ).fetchall()
        sales_count = len(sales_rows)
        sales_total = sum(int(r["total"] or 0) for r in sales_rows)
        cash_sales = sum(self._cash_from_method(r["method"], int(r["total"] or 0)) for r in sales_rows)
        card_sales = sum(int(r["total"] or 0) for r in sales_rows if (r["method"] or "").lower() == "karta")
        blik_sales = sum(int(r["total"] or 0) for r in sales_rows if (r["method"] or "").lower() == "blik")
        mixed_sales = sum(int(r["total"] or 0) for r in sales_rows if "mieszan" in (r["method"] or "").lower())

        # Zwroty gotówkowe w oknie zmiany
        ret_row = self.c.execute(
            "SELECT COALESCE(SUM(refund_total),0) FROM returns WHERE ts>=? AND ts<=?",
            (t_start, t_end),
        ).fetchone()
        returns_total = int(ret_row[0] or 0)

        # Korekty FV rozliczane gotówką (ujemne zmniejszają stan, dodatnie zwiększają)
        corr_rows = self.c.execute(
            "SELECT delta_gross, settlement_method FROM invoice_corrections WHERE ts>=? AND ts<=?",
            (t_start, t_end),
        ).fetchall()
        corr_cash_delta = sum(
            int(r["delta_gross"] or 0)
            for r in corr_rows
            if "got" in (r["settlement_method"] or "").lower()
        )

        ops = self.c.execute(
            "SELECT * FROM cash_ops WHERE shift_id=? OR (shift_id IS NULL AND ts>=? AND ts<=?) ORDER BY id",
            (shift_id, t_start, t_end),
        ).fetchall()
        kp_total = sum(int(o["amount"] or 0) for o in ops if o["kind"] == "KP")
        kw_total = sum(int(o["amount"] or 0) for o in ops if o["kind"] == "KW")

        opening = int(sh["opening_float"] or 0)
        expected_cash = opening + cash_sales + kp_total - kw_total - returns_total + corr_cash_delta
        return {
            "shift": dict(sh),
            "sales_count": sales_count,
            "sales_total": sales_total,
            "cash_sales": cash_sales,
            "card_sales": card_sales,
            "blik_sales": blik_sales,
            "mixed_sales": mixed_sales,
            "returns_total": returns_total,
            "corr_cash_delta": corr_cash_delta,
            "kp_total": kp_total,
            "kw_total": kw_total,
            "expected_cash": expected_cash,
            "ops": [dict(o) for o in ops],
        }

    def close_shift(self, shift_id: int, counted_cash: int, actor: str, note: str = "") -> dict:
        sh = self.get_shift(shift_id)
        if not sh:
            raise ValueError("Nie znaleziono zmiany.")
        if sh["status"] == "closed":
            return self.shift_summary(shift_id)
        ts = datetime.now().isoformat(timespec="seconds")
        summary = self.shift_summary(shift_id)
        expected = int(summary["expected_cash"])
        counted = max(0, int(counted_cash or 0))
        diff = counted - expected
        new_note = ((sh["note"] or "") + (" | " if sh["note"] and note.strip() else "") + note.strip()).strip()
        self.c.execute(
            "UPDATE shifts SET closed_at=?, closed_by=?, expected_cash=?, counted_cash=?, diff_cash=?, status='closed', note=? WHERE id=?",
            (ts, actor.strip(), expected, counted, diff, new_note, shift_id),
        )
        self.log_audit(
            "ZMIANA_ZAMKNIECIE",
            f"Raport Z zmiana #{shift_id}: oczekiwana={expected} gr, policzona={counted} gr, różnica={diff} gr",
            actor=actor,
        )
        self.c.commit()
        return self.shift_summary(shift_id)

    def park_cart_save(
        self,
        label: str,
        payload_json: str,
        customer_id: int | None,
        total: int,
        items_count: int,
        created_by: str,
    ) -> int:
        ts = datetime.now().isoformat(timespec="seconds")
        cur = self.c.execute(
            "INSERT INTO parked_carts(ts, label, customer_id, total, items_count, payload_json, created_by) VALUES(?,?,?,?,?,?,?)",
            (ts, (label or "").strip(), customer_id, int(total or 0), int(items_count or 0), payload_json, (created_by or "").strip()),
        )
        pid = int(cur.lastrowid)
        self.c.commit()
        return pid

    def parked_carts_list(self):
        return self.c.execute(
            "SELECT p.*, c.name AS customer_name FROM parked_carts p "
            "LEFT JOIN customers c ON c.id=p.customer_id ORDER BY p.id DESC"
        ).fetchall()

    def parked_cart_count(self) -> int:
        row = self.c.execute("SELECT COUNT(*) FROM parked_carts").fetchone()
        return int(row[0] or 0)

    def parked_cart_pop(self, parked_id: int):
        row = self.c.execute("SELECT * FROM parked_carts WHERE id=?", (parked_id,)).fetchone()
        if row:
            self.c.execute("DELETE FROM parked_carts WHERE id=?", (parked_id,))
            self.c.commit()
        return row

    def parked_cart_delete(self, parked_id: int):
        self.c.execute("DELETE FROM parked_carts WHERE id=?", (parked_id,))
        self.c.commit()
