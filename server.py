"""Backend HTTP server for the Vietnam Gold & Stock Market Dashboard.

Supports multi-user accounts with SQLite storage (zero external dependencies),
live market data from SJC & SSI iBoard with offline simulated fallback.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import random
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = BASE_DIR / "data"
DB_FILE = DATA_DIR / "dashboard.db"
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

DB_LOCK = threading.Lock()
CACHE_LOCK = threading.Lock()
RATE_LOCK = threading.Lock()
MARKET_CACHE: dict[str, Any] = {"timestamp": 0.0, "data": None}
AUTH_RATE_BUCKETS: dict[str, list[float]] = {}
SESSION_TTL_SECONDS = 7 * 24 * 3600

MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}

BASE_STOCKS: list[dict[str, Any]] = [
    {"symbol": "VCB", "name": "Vietcombank", "exchange": "HOSE", "sector": "Ngân hàng", "ref": 92500, "volume": 1850000},
    {"symbol": "BID", "name": "BIDV", "exchange": "HOSE", "sector": "Ngân hàng", "ref": 48200, "volume": 2410000},
    {"symbol": "CTG", "name": "VietinBank", "exchange": "HOSE", "sector": "Ngân hàng", "ref": 36800, "volume": 5120000},
    {"symbol": "TCB", "name": "Techcombank", "exchange": "HOSE", "sector": "Ngân hàng", "ref": 24150, "volume": 9450000},
    {"symbol": "MBB", "name": "MB Bank", "exchange": "HOSE", "sector": "Ngân hàng", "ref": 25400, "volume": 11200000},
    {"symbol": "ACB", "name": "Á Châu (ACB)", "exchange": "HOSE", "sector": "Ngân hàng", "ref": 25800, "volume": 6340000},
    {"symbol": "FPT", "name": "FPT Corp", "exchange": "HOSE", "sector": "Công nghệ", "ref": 148500, "volume": 3890000},
    {"symbol": "CMG", "name": "CMC Corp", "exchange": "HOSE", "sector": "Công nghệ", "ref": 52400, "volume": 980000},
    {"symbol": "HPG", "name": "Hòa Phát", "exchange": "HOSE", "sector": "Thép", "ref": 27300, "volume": 18400000},
    {"symbol": "HSG", "name": "Hoa Sen", "exchange": "HOSE", "sector": "Thép", "ref": 20150, "volume": 6150000},
    {"symbol": "NKG", "name": "Nam Kim", "exchange": "HOSE", "sector": "Thép", "ref": 19800, "volume": 4820000},
    {"symbol": "VNM", "name": "Vinamilk", "exchange": "HOSE", "sector": "Tiêu dùng", "ref": 65800, "volume": 2750000},
    {"symbol": "MSN", "name": "Masan Group", "exchange": "HOSE", "sector": "Tiêu dùng", "ref": 72400, "volume": 3120000},
    {"symbol": "MWG", "name": "Thế Giới Di Động", "exchange": "HOSE", "sector": "Bán lẻ", "ref": 63200, "volume": 4950000},
    {"symbol": "PNJ", "name": "Vàng bạc PNJ", "exchange": "HOSE", "sector": "Bán lẻ", "ref": 96500, "volume": 1120000},
    {"symbol": "VIC", "name": "Vingroup", "exchange": "HOSE", "sector": "Bất động sản", "ref": 41200, "volume": 3450000},
    {"symbol": "VHM", "name": "Vinhomes", "exchange": "HOSE", "sector": "Bất động sản", "ref": 42800, "volume": 6720000},
    {"symbol": "SSI", "name": "Chứng khoán SSI", "exchange": "HOSE", "sector": "Chứng khoán", "ref": 26500, "volume": 13500000},
    {"symbol": "VND", "name": "VNDirect", "exchange": "HOSE", "sector": "Chứng khoán", "ref": 14600, "volume": 9800000},
    {"symbol": "GAS", "name": "PV Gas", "exchange": "HOSE", "sector": "Dầu khí", "ref": 69500, "volume": 890000},
    {"symbol": "PVS", "name": "PTSC", "exchange": "HNX", "sector": "Dầu khí", "ref": 36400, "volume": 3210000},
    {"symbol": "SHS", "name": "Chứng khoán SHS", "exchange": "HNX", "sector": "Chứng khoán", "ref": 14200, "volume": 11400000},
    {"symbol": "ACV", "name": "Cảng HK Việt Nam", "exchange": "UPCOM", "sector": "Hàng không", "ref": 124500, "volume": 420000},
    {"symbol": "VEA", "name": "VEAM Corp", "exchange": "UPCOM", "sector": "Công nghiệp", "ref": 41800, "volume": 610000},
]

BASE_GOLD: list[dict[str, Any]] = [
    {"id": "sjc_hcm", "category": "Vàng miếng", "brand": "SJC TP.HCM", "type": "Vàng miếng SJC 1L - 10L", "unit": "lượng", "buy": 82400000, "sell": 84400000},
    {"id": "sjc_hn", "category": "Vàng miếng", "brand": "SJC Hà Nội", "type": "Vàng miếng SJC 1L - 10L", "unit": "lượng", "buy": 82400000, "sell": 84420000},
    {"id": "doji_hn", "category": "Vàng miếng", "brand": "DOJI", "type": "Vàng miếng SJC - AVPL", "unit": "lượng", "buy": 82400000, "sell": 84400000},
    {"id": "pnj", "category": "Vàng miếng", "brand": "PNJ", "type": "Vàng miếng PNJ / SJC", "unit": "lượng", "buy": 83100000, "sell": 84300000},
    {"id": "nhan_9999", "category": "Vàng nhẫn trơn 9999", "brand": "Nhẫn trơn SJC 9999", "type": "Nhẫn SJC 99,99% (1 chỉ, 2 chỉ, 5 chỉ)", "unit": "lượng", "buy": 82400000, "sell": 84100000},
    {"id": "doji_nhan", "category": "Vàng nhẫn trơn 9999", "brand": "Nhẫn tròn DOJI 9999", "type": "Nhẫn tròn Hưng Thịnh Vượng (ép vỉ)", "unit": "lượng", "buy": 83350000, "sell": 84350000},
    {"id": "btmc", "category": "Vàng nhẫn trơn 9999", "brand": "Nhẫn tròn trơn BTMC", "type": "Vàng Rồng Thăng Long 999.9 (24K)", "unit": "lượng", "buy": 83280000, "sell": 84380000},
    {"id": "pnj_nhan", "category": "Vàng nhẫn trơn 9999", "brand": "Nhẫn trơn PNJ 9999", "type": "Nhẫn trơn PNJ 24K (999.9)", "unit": "lượng", "buy": 83200000, "sell": 84250000},
    {"id": "sjc_nu_trang_9999", "category": "Vàng trang sức", "brand": "Nữ trang SJC 9999", "type": "Vàng nữ trang 24K (99,99%)", "unit": "lượng", "buy": 82200000, "sell": 83800000},
    {"id": "sjc_nu_trang_750", "category": "Vàng trang sức", "brand": "Nữ trang 18K (750)", "type": "Vàng trang sức 18K (75%)", "unit": "lượng", "buy": 59800000, "sell": 62300000},
]

DEFAULT_WATCHLIST: list[str] = ["VCB", "FPT", "HPG", "TCB", "MWG", "SSI", "VNM", "PNJ"]


class _PGConnWrapper:
    """Thin adapter so PostgreSQL connections accept SQLite-style '?' placeholders."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> Any:
        return self._conn.execute(sql.replace("?", "%s"), params)

    def executemany(self, sql: str, seq: list[tuple[Any, ...]]) -> Any:
        pg_sql = sql.replace("?", "%s")
        with self._conn.cursor() as cur:
            cur.executemany(pg_sql, seq)
            return cur


@contextmanager
def get_db() -> Any:
    """Open a PostgreSQL (if DATABASE_URL is set) or SQLite connection."""
    if DATABASE_URL:
        import psycopg  # type: ignore[import-not-found]
        from psycopg.rows import dict_row  # type: ignore[import-not-found]

        conn = psycopg.connect(DATABASE_URL, row_factory=dict_row)
        try:
            yield _PGConnWrapper(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return

    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Initialize database tables in PostgreSQL or SQLite."""
    if not DATABASE_URL:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
    id_col = "SERIAL PRIMARY KEY" if DATABASE_URL else "INTEGER PRIMARY KEY AUTOINCREMENT"
    num_type = "DOUBLE PRECISION" if DATABASE_URL else "REAL"
    ddl_statements = [
        f"""
        CREATE TABLE IF NOT EXISTS users (
            id {id_col},
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at {num_type} NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at {num_type} NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS portfolio (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            asset_type TEXT NOT NULL,
            symbol TEXT NOT NULL,
            name TEXT NOT NULL,
            quantity {num_type} NOT NULL,
            unit TEXT NOT NULL,
            avg_price {num_type} NOT NULL,
            note TEXT NOT NULL DEFAULT ''
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS alerts (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            asset_type TEXT NOT NULL,
            symbol TEXT NOT NULL,
            label TEXT NOT NULL,
            condition TEXT NOT NULL,
            target_price {num_type} NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS watchlist (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            symbol TEXT NOT NULL,
            PRIMARY KEY (user_id, symbol)
        )
        """,
    ]
    with DB_LOCK, get_db() as conn:
        for stmt in ddl_statements:
            conn.execute(stmt)


def hash_password(password: str, salt: str | None = None) -> str:
    """Hash a password with PBKDF2-HMAC-SHA256."""
    use_salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), use_salt.encode("utf-8"), 120_000)
    return f"{use_salt}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored salt$hash string."""
    salt, _, expected_hex = stored_hash.partition("$")
    if not salt or not expected_hex:
        return False
    candidate = hash_password(password, salt)
    return hmac.compare_digest(candidate, stored_hash)


def create_user(username: str, password: str) -> tuple[int | None, str | None]:
    """Create a new user account and seed their default watchlist."""
    clean_user = username.strip().lower()
    if len(clean_user) < 3 or len(clean_user) > 32 or not clean_user.replace("_", "").isalnum():
        return None, "Tên đăng nhập phải từ 3–32 ký tự (chữ, số hoặc _)"
    if len(password) < 4:
        return None, "Mật khẩu phải có ít nhất 4 ký tự"

    pw_hash = hash_password(password)
    with DB_LOCK, get_db() as conn:
        existing = conn.execute("SELECT id FROM users WHERE username = ?", (clean_user,)).fetchone()
        if existing:
            return None, "Tên đăng nhập đã tồn tại"
        row_created = conn.execute(
            "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?) RETURNING id",
            (clean_user, pw_hash, time.time()),
        ).fetchone()
        user_id = int(row_created["id"])
        conn.executemany(
            "INSERT INTO watchlist (user_id, symbol) VALUES (?, ?) ON CONFLICT (user_id, symbol) DO NOTHING",
            [(user_id, sym) for sym in DEFAULT_WATCHLIST],
        )
        return user_id, None


def authenticate_user(username: str, password: str) -> int | None:
    """Verify user credentials and return user_id if valid."""
    clean_user = username.strip().lower()
    with DB_LOCK, get_db() as conn:
        row = conn.execute("SELECT id, password_hash FROM users WHERE username = ?", (clean_user,)).fetchone()
    if not row or not verify_password(password, row["password_hash"]):
        return None
    return int(row["id"])


def create_session(user_id: int) -> str:
    """Create a session token for a user."""
    token = secrets.token_urlsafe(32)
    expires_at = time.time() + SESSION_TTL_SECONDS
    with DB_LOCK, get_db() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (time.time(),))
        conn.execute("INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)", (token, user_id, expires_at))
    return token


def get_session_user(token: str | None) -> dict[str, Any] | None:
    """Return user info for a valid session token."""
    if not token:
        return None
    with DB_LOCK, get_db() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.username, s.expires_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()
        if not row:
            return None
        if float(row["expires_at"]) < time.time():
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            return None
        return {"id": int(row["id"]), "username": str(row["username"])}


def delete_session(token: str | None) -> None:
    """Remove a session token."""
    if not token:
        return
    with DB_LOCK, get_db() as conn:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))


def get_user_portfolio(user_id: int) -> list[dict[str, Any]]:
    """Fetch portfolio items for a specific user."""
    with DB_LOCK, get_db() as conn:
        rows = conn.execute(
            "SELECT id, asset_type, symbol, name, quantity, unit, avg_price, note FROM portfolio WHERE user_id = ?",
            (user_id,),
        ).fetchall()
    return [
        {
            "id": r["id"],
            "assetType": r["asset_type"],
            "symbol": r["symbol"],
            "name": r["name"],
            "quantity": r["quantity"],
            "unit": r["unit"],
            "avgPrice": r["avg_price"],
            "note": r["note"],
        }
        for r in rows
    ]


def get_user_alerts(user_id: int) -> list[dict[str, Any]]:
    """Fetch price alerts for a specific user."""
    with DB_LOCK, get_db() as conn:
        rows = conn.execute(
            "SELECT id, asset_type, symbol, label, condition, target_price, enabled FROM alerts WHERE user_id = ?",
            (user_id,),
        ).fetchall()
    return [
        {
            "id": r["id"],
            "assetType": r["asset_type"],
            "symbol": r["symbol"],
            "label": r["label"],
            "condition": r["condition"],
            "targetPrice": r["target_price"],
            "enabled": bool(r["enabled"]),
        }
        for r in rows
    ]


def get_user_watchlist(user_id: int) -> list[str]:
    """Fetch watchlist symbols for a specific user."""
    with DB_LOCK, get_db() as conn:
        rows = conn.execute("SELECT symbol FROM watchlist WHERE user_id = ? ORDER BY symbol", (user_id,)).fetchall()
    return [str(r["symbol"]) for r in rows]


def _http_get_json(url: str, timeout: float = 4.0) -> Any:
    """Fetch and decode JSON from a public HTTP endpoint."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def try_fetch_sjc_gold() -> tuple[list[dict[str, Any]], str | None] | None:
    """Fetch live domestic gold prices from SJC's official JSON service."""
    url = "https://sjc.com.vn/GoldPrice/Services/PriceService.ashx"
    try:
        payload = _http_get_json(url, timeout=4.0)
        rows = payload.get("data", [])
        if not rows:
            return None

        items: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str]] = set()
        for row in rows:
            type_name = str(row.get("TypeName", "")).strip()
            branch = str(row.get("BranchName", "")).strip()
            buy_val = float(row.get("BuyValue") or 0)
            sell_val = float(row.get("SellValue") or 0)
            if not type_name or buy_val <= 0 or sell_val <= 0:
                continue

            key = (type_name, branch)
            if key in seen_keys:
                continue
            seen_keys.add(key)

            t_lower = type_name.lower()
            if "nhẫn" in t_lower:
                category = "Vàng nhẫn trơn 9999"
            elif "nữ trang" in t_lower:
                category = "Vàng trang sức"
            else:
                category = "Vàng miếng"

            if branch == "Hồ Chí Minh" and "1L" in type_name:
                item_id = "sjc_hcm"
            elif branch == "Hồ Chí Minh" and "nhẫn" in t_lower and "1 chỉ, 2 chỉ, 5 chỉ" in t_lower:
                item_id = "nhan_9999"
            else:
                item_id = f"sjc_{len(items)}"

            items.append({
                "id": item_id,
                "category": category,
                "brand": f"SJC {branch}" if branch else "SJC",
                "type": type_name,
                "unit": "lượng",
                "buy": int(round(buy_val)),
                "sell": int(round(sell_val)),
                "spread": int(round(sell_val - buy_val)),
                "change": 0,
            })

        items.sort(key=lambda x: (0 if "Hồ Chí Minh" in x["brand"] else 1, x["category"]))
        return (items[:16], payload.get("latestDate")) if items else None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError, OSError):
        return None


def try_fetch_ssi_indices() -> list[dict[str, Any]] | None:
    """Fetch live Vietnam market indices from SSI iBoard API."""
    targets = [
        ("VNINDEX", "VN-Index"),
        ("VN30", "VN30"),
        ("HNXIndex", "HNX-Index"),
        ("HNXUpcomIndex", "UPCOM-Index"),
    ]

    def fetch_one(code: str, name: str) -> dict[str, Any] | None:
        try:
            payload = _http_get_json(f"https://iboard-query.ssi.com.vn/exchange-index/{code}", timeout=4.0)
            d = payload.get("data") or {}
            val = float(d.get("indexValue") or 0)
            if val <= 0:
                return None
            prev = float(d.get("prevIndexValue") or val)
            change = round(val - prev, 2)
            pct = round((change / prev) * 100.0, 2) if prev > 0 else 0.0
            total_val = float(d.get("allValue") or d.get("totalValue") or 0)
            total_vol = int(float(d.get("allQty") or d.get("totalQtty") or 0))
            return {
                "code": code,
                "name": name,
                "value": round(val, 2),
                "change": change,
                "changePct": pct,
                "volume": total_vol,
                "valueBil": round(total_val / 1e9, 1) if total_val > 0 else 0.0,
            }
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError, OSError):
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda item: fetch_one(*item), targets))
    indices = [r for r in results if r is not None]
    return indices if indices else None


def try_fetch_ssi_stocks() -> list[dict[str, Any]] | None:
    """Fetch live stock quotes across HOSE, HNX, UPCOM from SSI iBoard."""
    sector_map = {s["symbol"]: s["sector"] for s in BASE_STOCKS}
    wanted = {s["symbol"] for s in BASE_STOCKS} | set(DEFAULT_WATCHLIST)

    def fetch_exchange(ex: str) -> list[dict[str, Any]]:
        try:
            payload = _http_get_json(f"https://iboard-query.ssi.com.vn/stock/exchange/{ex}", timeout=5.0)
            return payload.get("data") or []
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError, OSError):
            return []

    with ThreadPoolExecutor(max_workers=3) as pool:
        batches = list(pool.map(fetch_exchange, ["hose", "hnx", "upcom"]))

    all_rows = [row for batch in batches for row in batch]
    if not all_rows:
        return None

    stocks: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in all_rows:
        sym = str(row.get("stockSymbol") or "").upper().strip()
        if not sym or sym in seen or len(sym) > 4:
            continue
        vol = int(float(row.get("nmTotalTradedQty") or 0))
        if sym not in wanted and (len(stocks) >= 80 or vol < 500_000):
            continue
        ref = int(float(row.get("refPrice") or 0))
        if ref <= 0:
            continue
        seen.add(sym)
        ceiling = int(float(row.get("ceiling") or ref))
        floor = int(float(row.get("floor") or ref))
        matched = row.get("matchedPrice")
        price = int(float(matched)) if matched else ref
        change = int(float(row.get("priceChange") or (price - ref)))
        change_pct = round(float(row.get("priceChangePercent") or ((change / ref) * 100.0 if ref else 0.0)), 2)
        ex_name = str(row.get("exchange") or "HOSE").upper()

        stocks.append({
            "symbol": sym,
            "name": str(row.get("companyNameVi") or sym).replace("Công ty Cổ phần ", "CTCP "),
            "exchange": ex_name,
            "sector": sector_map.get(sym, "Khác"),
            "ref": ref,
            "ceiling": ceiling,
            "floor": floor,
            "price": price,
            "change": change,
            "changePct": change_pct,
            "volume": vol,
            "high": int(float(row.get("highest") or price)),
            "low": int(float(row.get("lowest") or price)),
        })

    stocks.sort(key=lambda s: (0 if s["symbol"] in wanted else 1, -s["volume"], s["symbol"]))
    return stocks if stocks else None


def round_tick(price: float, exchange: str) -> int:
    """Round stock price to valid Vietnam exchange tick size."""
    if exchange == "HOSE":
        step = 10 if price < 10000 else (50 if price < 50000 else 100)
    else:
        step = 100
    return int(round(price / step) * step)


def generate_simulated_market() -> dict[str, Any]:
    """Generate realistic Vietnam market data when offline."""
    now = time.time()
    phase = now / 12.0
    rng = random.Random(int(now // 3))

    base_indices = [
        {"code": "VNINDEX", "name": "VN-Index", "base": 1272.45, "vol": 685_400_000, "val": 16840.5},
        {"code": "VN30", "name": "VN30", "base": 1344.18, "vol": 265_100_000, "val": 8420.2},
        {"code": "HNX", "name": "HNX-Index", "base": 228.64, "vol": 58_300_000, "val": 1185.4},
        {"code": "UPCOM", "name": "UPCOM-Index", "base": 93.12, "vol": 41_200_000, "val": 740.8},
    ]

    indices = []
    for idx, item in enumerate(base_indices):
        delta_pct = math.sin(phase + idx * 1.1) * 0.45 + rng.uniform(-0.18, 0.25)
        change = round(item["base"] * delta_pct / 100.0, 2)
        val = round(item["base"] + change, 2)
        indices.append({
            "code": item["code"],
            "name": item["name"],
            "value": val,
            "change": change,
            "changePct": round(delta_pct, 2),
            "volume": int(item["vol"] * (1 + rng.uniform(-0.05, 0.08))),
            "valueBil": round(item["val"] * (1 + rng.uniform(-0.04, 0.07)), 1),
        })

    gold = []
    for idx, g in enumerate(BASE_GOLD):
        shift = int(round((math.sin(phase * 0.5 + idx) * 150000 + rng.randint(-1, 2) * 50000) / 50000) * 50000)
        buy = g["buy"] + shift
        sell = g["sell"] + shift
        gold.append({
            "id": g["id"],
            "category": g["category"],
            "brand": g["brand"],
            "type": g["type"],
            "unit": g["unit"],
            "buy": buy,
            "sell": sell,
            "spread": sell - buy,
            "change": shift,
        })

    xau_usd = round(2642.5 + math.sin(phase * 0.7) * 6.5 + rng.uniform(-2.0, 2.0), 2)
    usd_vnd = 25420
    world_vnd_luong = int(round((xau_usd * 1.20565 * usd_vnd) / 10000) * 10000)

    stocks = []
    for idx, s in enumerate(BASE_STOCKS):
        ref = s["ref"]
        band = 0.07 if s["exchange"] == "HOSE" else (0.10 if s["exchange"] == "HNX" else 0.15)
        ceiling = round_tick(ref * (1 + band), s["exchange"])
        floor = round_tick(ref * (1 - band), s["exchange"])
        pct = math.sin(phase * 0.8 + idx * 0.7) * 1.8 + rng.uniform(-0.9, 1.1)
        price = max(floor, min(ceiling, round_tick(ref * (1 + pct / 100.0), s["exchange"])))
        change = price - ref
        stocks.append({
            "symbol": s["symbol"],
            "name": s["name"],
            "exchange": s["exchange"],
            "sector": s["sector"],
            "ref": ref,
            "ceiling": ceiling,
            "floor": floor,
            "price": price,
            "change": change,
            "changePct": round((change / ref) * 100.0, 2),
            "volume": int(s["volume"] * (1 + rng.uniform(-0.1, 0.25))),
            "high": min(ceiling, max(price, round_tick(price * 1.008, s["exchange"]))),
            "low": max(floor, min(price, round_tick(price * 0.992, s["exchange"]))),
        })

    today = datetime.now().date()
    history_dates = [(today - timedelta(days=29 - i)).strftime("%d/%m") for i in range(30)]
    vnindex_series, sjc_series, nhan_series = [], [], []
    vn_val, sjc_val, nhan_val = 1238.0, 80_500_000, 78_200_000
    hist_rng = random.Random(20261230)
    for i in range(30):
        vn_val = round(vn_val + hist_rng.uniform(-9.5, 11.2), 2)
        sjc_val = int(round((sjc_val + hist_rng.randint(-5, 7) * 100_000) / 50_000) * 50_000)
        nhan_val = int(round((nhan_val + hist_rng.randint(-4, 6) * 100_000) / 50_000) * 50_000)
        if i == 29:
            vn_val = indices[0]["value"]
            sjc_val = gold[0]["sell"]
            nhan_val = gold[-1]["sell"]
        vnindex_series.append(vn_val)
        sjc_series.append(sjc_val)
        nhan_series.append(nhan_val)

    return {
        "updatedAt": datetime.now().strftime("%H:%M:%S %d/%m/%Y"),
        "source": "demo",
        "indices": indices,
        "gold": gold,
        "worldGold": {
            "xauUsd": xau_usd,
            "usdVnd": usd_vnd,
            "convertedVnd": world_vnd_luong,
            "sjcPremium": gold[0]["sell"] - world_vnd_luong,
        },
        "stocks": stocks,
        "history": {
            "dates": history_dates,
            "vnindex": vnindex_series,
            "sjc": sjc_series,
            "nhan9999": nhan_series,
        },
    }


def get_market_data(force_refresh: bool = False) -> dict[str, Any]:
    """Return cached market data or refresh (live if reachable, else simulated)."""
    now = time.time()
    with CACHE_LOCK:
        if not force_refresh and MARKET_CACHE["data"] is not None and (now - MARKET_CACHE["timestamp"] < 8.0):
            return MARKET_CACHE["data"]

    data = generate_simulated_market()
    with ThreadPoolExecutor(max_workers=3) as pool:
        fut_gold = pool.submit(try_fetch_sjc_gold)
        fut_idx = pool.submit(try_fetch_ssi_indices)
        fut_stk = pool.submit(try_fetch_ssi_stocks)
        live_gold_res = fut_gold.result()
        live_indices = fut_idx.result()
        live_stocks = fut_stk.result()

    live_sources = []
    if live_gold_res:
        live_gold, sjc_date = live_gold_res
        data["gold"] = live_gold
        primary_sjc = next((g for g in live_gold if g["id"] == "sjc_hcm"), live_gold[0])
        nhan_sjc = next((g for g in live_gold if g["id"] == "nhan_9999"), live_gold[-1])
        data["worldGold"]["sjcPremium"] = primary_sjc["sell"] - data["worldGold"]["convertedVnd"]
        data["history"]["sjc"][-1] = primary_sjc["sell"]
        data["history"]["nhan9999"][-1] = nhan_sjc["sell"]
        if sjc_date:
            data["sjcUpdatedAt"] = sjc_date
        live_sources.append("SJC")
    if live_indices:
        data["indices"] = live_indices
        data["history"]["vnindex"][-1] = live_indices[0]["value"]
        live_sources.append("SSI")
    if live_stocks:
        data["stocks"] = live_stocks
        if "SSI" not in live_sources:
            live_sources.append("SSI")

    if live_sources:
        data["source"] = "live"
        data["liveSources"] = live_sources

    with CACHE_LOCK:
        MARKET_CACHE["timestamp"] = now
        MARKET_CACHE["data"] = data
    return data


class DashboardHandler(BaseHTTPRequestHandler):
    """HTTP request handler serving static assets, auth, and user-scoped APIs."""

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def get_session_token(self) -> str | None:
        raw = self.headers.get("Cookie", "")
        if not raw:
            return None
        cookie = SimpleCookie()
        cookie.load(raw)
        morsel = cookie.get("vn_session")
        return morsel.value if morsel else None

    def current_user(self) -> dict[str, Any] | None:
        return get_session_user(self.get_session_token())

    def get_client_ip(self) -> str:
        fwd = self.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        return fwd or self.client_address[0]

    def is_rate_limited(self, key: str, limit: int = 10, window_sec: int = 60) -> bool:
        now = time.time()
        with RATE_LOCK:
            timestamps = [t for t in AUTH_RATE_BUCKETS.get(key, []) if now - t < window_sec]
            if len(timestamps) >= limit:
                AUTH_RATE_BUCKETS[key] = timestamps
                return True
            timestamps.append(now)
            AUTH_RATE_BUCKETS[key] = timestamps
            return False

    def cookie_flags(self) -> str:
        is_https = (
            self.headers.get("X-Forwarded-Proto", "").lower() == "https"
            or bool(os.environ.get("RENDER"))
        )
        return "HttpOnly; SameSite=Lax" + ("; Secure" if is_https else "")

    def send_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")

    def send_json(self, payload: Any, status: int = HTTPStatus.OK, set_cookie: str | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_security_headers()
        if set_cookie is not None:
            self.send_header("Set-Cookie", set_cookie)
        self.end_headers()
        self.wfile.write(body)

    def read_json_body(self) -> dict[str, Any] | None:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return None
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None

    def serve_static(self, rel_path: str) -> None:
        clean_path = rel_path.lstrip("/") or "index.html"
        target = (STATIC_DIR / clean_path).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "File not found")
            return
        content = target.read_bytes()
        mime = MIME_TYPES.get(target.suffix.lower(), "application/octet-stream")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_security_headers()
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            self.serve_static("index.html")
            return
        if path.startswith("/static/"):
            self.serve_static(path[len("/static/"):])
            return
        if path == "/api/health":
            self.send_json({"status": "ok", "time": datetime.now().isoformat()})
            return
        if path == "/api/market":
            qs = urllib.parse.parse_qs(parsed.query)
            force = qs.get("refresh", ["0"])[0] == "1"
            self.send_json(get_market_data(force_refresh=force))
            return
        if path == "/api/auth/me":
            user = self.current_user()
            if user:
                self.send_json({"authenticated": True, "username": user["username"]})
            else:
                self.send_json({"authenticated": False})
            return

        user = self.current_user()
        if not user:
            self.send_json({"error": "Vui lòng đăng nhập"}, HTTPStatus.UNAUTHORIZED)
            return

        if path == "/api/portfolio":
            self.send_json(get_user_portfolio(user["id"]))
            return
        if path == "/api/alerts":
            self.send_json(get_user_alerts(user["id"]))
            return
        if path == "/api/watchlist":
            self.send_json(get_user_watchlist(user["id"]))
            return

        self.send_error(HTTPStatus.NOT_FOUND, "Endpoint not found")

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/auth/logout":
            delete_session(self.get_session_token())
            self.send_json({"ok": True}, set_cookie=f"vn_session=; Path=/; Max-Age=0; {self.cookie_flags()}")
            return

        body = self.read_json_body()
        if body is None:
            self.send_json({"error": "Dữ liệu gửi lên không hợp lệ"}, HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/auth/register":
            if self.is_rate_limited(f"reg:{self.get_client_ip()}", limit=6, window_sec=60):
                self.send_json({"error": "Bạn thao tác quá nhanh, vui lòng thử lại sau 1 phút."}, HTTPStatus.TOO_MANY_REQUESTS)
                return
            user_id, err = create_user(str(body.get("username", "")), str(body.get("password", "")))
            if err or user_id is None:
                self.send_json({"error": err or "Không thể đăng ký"}, HTTPStatus.BAD_REQUEST)
                return
            token = create_session(user_id)
            cookie = f"vn_session={token}; Path=/; Max-Age={SESSION_TTL_SECONDS}; {self.cookie_flags()}"
            self.send_json({"authenticated": True, "username": str(body.get("username", "")).strip().lower()}, HTTPStatus.CREATED, set_cookie=cookie)
            return

        if path == "/api/auth/login":
            if self.is_rate_limited(f"login:{self.get_client_ip()}", limit=10, window_sec=60):
                self.send_json({"error": "Bạn thử đăng nhập quá nhiều lần, vui lòng đợi 1 phút."}, HTTPStatus.TOO_MANY_REQUESTS)
                return
            user_id = authenticate_user(str(body.get("username", "")), str(body.get("password", "")))
            if user_id is None:
                self.send_json({"error": "Sai tên đăng nhập hoặc mật khẩu"}, HTTPStatus.UNAUTHORIZED)
                return
            token = create_session(user_id)
            cookie = f"vn_session={token}; Path=/; Max-Age={SESSION_TTL_SECONDS}; {self.cookie_flags()}"
            self.send_json({"authenticated": True, "username": str(body.get("username", "")).strip().lower()}, set_cookie=cookie)
            return

        user = self.current_user()
        if not user:
            self.send_json({"error": "Vui lòng đăng nhập"}, HTTPStatus.UNAUTHORIZED)
            return

        if path == "/api/portfolio":
            symbol = str(body.get("symbol", "")).strip()
            name = str(body.get("name", "")).strip()
            asset_type = str(body.get("assetType", "stock"))
            unit = str(body.get("unit", "cp"))
            note = str(body.get("note", "")).strip()
            try:
                qty = float(body.get("quantity", 0))
                avg_price = float(body.get("avgPrice", 0))
            except (TypeError, ValueError):
                self.send_json({"error": "Số lượng hoặc giá vốn không hợp lệ"}, HTTPStatus.BAD_REQUEST)
                return
            if not symbol or qty <= 0 or avg_price <= 0:
                self.send_json({"error": "Thiếu thông tin hợp lệ"}, HTTPStatus.BAD_REQUEST)
                return
            item_id = str(body.get("id") or f"pf-{int(time.time() * 1000)}-{secrets.token_hex(3)}")
            with DB_LOCK, get_db() as conn:
                conn.execute(
                    """
                    INSERT INTO portfolio (id, user_id, asset_type, symbol, name, quantity, unit, avg_price, note)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (id) DO UPDATE SET
                        asset_type = excluded.asset_type,
                        symbol = excluded.symbol,
                        name = excluded.name,
                        quantity = excluded.quantity,
                        unit = excluded.unit,
                        avg_price = excluded.avg_price,
                        note = excluded.note
                    """,
                    (item_id, user["id"], asset_type, symbol, name, qty, unit, avg_price, note),
                )
            self.send_json(get_user_portfolio(user["id"]), HTTPStatus.CREATED)
            return

        if path == "/api/alerts":
            symbol = str(body.get("symbol", "")).strip()
            label = str(body.get("label", "")).strip()
            asset_type = str(body.get("assetType", "stock"))
            condition = "below" if body.get("condition") == "below" else "above"
            try:
                target_price = float(body.get("targetPrice", 0))
            except (TypeError, ValueError):
                self.send_json({"error": "Giá mục tiêu không hợp lệ"}, HTTPStatus.BAD_REQUEST)
                return
            if not symbol or target_price <= 0:
                self.send_json({"error": "Thông tin cảnh báo không hợp lệ"}, HTTPStatus.BAD_REQUEST)
                return
            alert_id = str(body.get("id") or f"al-{int(time.time() * 1000)}-{secrets.token_hex(3)}")
            with DB_LOCK, get_db() as conn:
                conn.execute(
                    """
                    INSERT INTO alerts (id, user_id, asset_type, symbol, label, condition, target_price, enabled)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                    ON CONFLICT (id) DO UPDATE SET
                        asset_type = excluded.asset_type,
                        symbol = excluded.symbol,
                        label = excluded.label,
                        condition = excluded.condition,
                        target_price = excluded.target_price,
                        enabled = excluded.enabled
                    """,
                    (alert_id, user["id"], asset_type, symbol, label, condition, target_price),
                )
            self.send_json(get_user_alerts(user["id"]), HTTPStatus.CREATED)
            return

        if path == "/api/watchlist":
            symbol = str(body.get("symbol", "")).upper().strip()
            if not symbol:
                self.send_json({"error": "Thiếu mã cổ phiếu"}, HTTPStatus.BAD_REQUEST)
                return
            with DB_LOCK, get_db() as conn:
                exists = conn.execute(
                    "SELECT 1 FROM watchlist WHERE user_id = ? AND symbol = ?", (user["id"], symbol)
                ).fetchone()
                if exists:
                    conn.execute("DELETE FROM watchlist WHERE user_id = ? AND symbol = ?", (user["id"], symbol))
                else:
                    conn.execute("INSERT INTO watchlist (user_id, symbol) VALUES (?, ?)", (user["id"], symbol))
            self.send_json(get_user_watchlist(user["id"]))
            return

        self.send_error(HTTPStatus.NOT_FOUND, "Endpoint not found")

    def do_DELETE(self) -> None:  # noqa: N802
        user = self.current_user()
        if not user:
            self.send_json({"error": "Vui lòng đăng nhập"}, HTTPStatus.UNAUTHORIZED)
            return
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        item_id = qs.get("id", [""])[0]
        if not item_id:
            self.send_json({"error": "Missing id"}, HTTPStatus.BAD_REQUEST)
            return

        if parsed.path == "/api/portfolio":
            with DB_LOCK, get_db() as conn:
                conn.execute("DELETE FROM portfolio WHERE id = ? AND user_id = ?", (item_id, user["id"]))
            self.send_json(get_user_portfolio(user["id"]))
            return

        if parsed.path == "/api/alerts":
            with DB_LOCK, get_db() as conn:
                conn.execute("DELETE FROM alerts WHERE id = ? AND user_id = ?", (item_id, user["id"]))
            self.send_json(get_user_alerts(user["id"]))
            return

        self.send_error(HTTPStatus.NOT_FOUND, "Endpoint not found")


def main() -> None:
    """Start the dashboard web server."""
    init_db()
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8080"))
    server = ThreadingHTTPServer((host, port), DashboardHandler)
    print(f"VN Market Dashboard running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        server.server_close()


if __name__ == "__main__":
    main()
