"""Lapisan database JadwalBot — SQLite untuk jadwal mingguan, override per tanggal, dan konfigurasi."""

import json
import os
import sqlite3
from contextlib import contextmanager

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE, "jadwalbot.db")
JADWAL_JSON = os.path.join(BASE, "jadwal.json")            # jadwal pribadi (gitignored)
JADWAL_EXAMPLE = os.path.join(BASE, "jadwal.example.json")  # template publik


@contextmanager
def conn():
    """Koneksi sekali pakai: commit/rollback otomatis lalu ditutup."""
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    try:
        with c:
            yield c
    finally:
        c.close()


def init():
    with conn() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS jadwal(
                id     INTEGER PRIMARY KEY AUTOINCREMENT,
                hari   INTEGER NOT NULL,        -- 0=Senin ... 6=Minggu
                jam    TEXT NOT NULL,            -- "08:00"
                matkul TEXT NOT NULL,
                ruang  TEXT DEFAULT '',
                dosen  TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS override(
                tanggal   TEXT NOT NULL,         -- ISO "2026-07-17"
                jadwal_id INTEGER NOT NULL,
                status    TEXT NOT NULL,         -- jadi | batal | undur
                jam_baru  TEXT,
                oleh      TEXT,
                waktu     TEXT,
                PRIMARY KEY (tanggal, jadwal_id)
            );
            CREATE TABLE IF NOT EXISTS config(
                key   TEXT PRIMARY KEY,
                value TEXT
            );
            """
        )
    _seed_jika_kosong()


def _seed_jika_kosong():
    """Isi jadwal awal saat database kosong: jadwal.json (pribadi) atau jadwal.example.json."""
    sumber = JADWAL_JSON if os.path.exists(JADWAL_JSON) else JADWAL_EXAMPLE
    with conn() as c:
        jumlah = c.execute("SELECT COUNT(*) FROM jadwal").fetchone()[0]
        if jumlah or not os.path.exists(sumber):
            return
        with open(sumber, encoding="utf-8") as f:
            data = json.load(f)
        for item in data:
            c.execute(
                "INSERT INTO jadwal(hari, jam, matkul, ruang, dosen) VALUES (?,?,?,?,?)",
                (item["hari"], item["jam"], item["matkul"],
                 item.get("ruang", ""), item.get("dosen", "")),
            )


# ── Jadwal mingguan ──────────────────────────────────────────

def semua_jadwal():
    with conn() as c:
        return c.execute("SELECT * FROM jadwal ORDER BY hari, jam").fetchall()


def kelas_pada_hari(hari: int):
    with conn() as c:
        return c.execute(
            "SELECT * FROM jadwal WHERE hari = ? ORDER BY jam", (hari,)
        ).fetchall()


def get_jadwal(jadwal_id: int):
    with conn() as c:
        return c.execute("SELECT * FROM jadwal WHERE id = ?", (jadwal_id,)).fetchone()


def tambah_jadwal(hari: int, jam: str, matkul: str, ruang: str = "", dosen: str = "") -> int:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO jadwal(hari, jam, matkul, ruang, dosen) VALUES (?,?,?,?,?)",
            (hari, jam, matkul, ruang, dosen),
        )
        return cur.lastrowid


def hapus_jadwal(jadwal_id: int) -> bool:
    with conn() as c:
        cur = c.execute("DELETE FROM jadwal WHERE id = ?", (jadwal_id,))
        return cur.rowcount > 0


# ── Override per tanggal (hasil konfirmasi admin) ────────────

def set_override(tanggal: str, jadwal_id: int, status: str,
                 jam_baru: str | None, oleh: str, waktu: str):
    with conn() as c:
        c.execute(
            """
            INSERT INTO override(tanggal, jadwal_id, status, jam_baru, oleh, waktu)
            VALUES (?,?,?,?,?,?)
            ON CONFLICT(tanggal, jadwal_id)
            DO UPDATE SET status=excluded.status, jam_baru=excluded.jam_baru,
                          oleh=excluded.oleh, waktu=excluded.waktu
            """,
            (tanggal, jadwal_id, status, jam_baru, oleh, waktu),
        )


def overrides_tanggal(tanggal: str) -> dict:
    """Kembalikan {jadwal_id: row override} untuk satu tanggal."""
    with conn() as c:
        rows = c.execute("SELECT * FROM override WHERE tanggal = ?", (tanggal,)).fetchall()
    return {r["jadwal_id"]: r for r in rows}


# ── Konfigurasi (id grup, dsb.) ──────────────────────────────

def set_config(key: str, value: str):
    with conn() as c:
        c.execute(
            "INSERT INTO config(key, value) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def get_config(key: str) -> str | None:
    with conn() as c:
        row = c.execute("SELECT value FROM config WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None
