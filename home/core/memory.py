"""NexMesh Memory — SQLite + FTS5 full-text search, shared across mesh."""

import sqlite3
import time
import re
import json
import logging
from pathlib import Path

logger = logging.getLogger("nexmesh.memory")


class MeshMemory:
    def __init__(self, config: dict):
        db_path = Path.home() / ".nexmesh" / "memory.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._init_tables()

    def _init_tables(self):
        c = self.conn.cursor()
        c.execute("""CREATE TABLE IF NOT EXISTS exchanges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT, user_text TEXT, bot_text TEXT,
            route TEXT DEFAULT '', cost REAL DEFAULT 0,
            timestamp REAL DEFAULT (strftime('%s','now'))
        )""")
        c.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS exchanges_fts
            USING fts5(user_text, bot_text, content=exchanges, content_rowid=id)""")
        c.execute("""CREATE TABLE IF NOT EXISTS facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            key TEXT UNIQUE, value TEXT,
            source_node TEXT DEFAULT '',
            updated REAL DEFAULT (strftime('%s','now'))
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS nodes_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            node_id TEXT, event TEXT, data TEXT,
            timestamp REAL DEFAULT (strftime('%s','now'))
        )""")
        self.conn.commit()

    def save_exchange(self, user_text: str, bot_text: str, session_id: str = "",
                      route: str = "", cost: float = 0.0):
        c = self.conn.cursor()
        c.execute(
            "INSERT INTO exchanges (session_id, user_text, bot_text, route, cost) VALUES (?,?,?,?,?)",
            (session_id, user_text, bot_text, route, cost),
        )
        rowid = c.lastrowid
        c.execute(
            "INSERT INTO exchanges_fts (rowid, user_text, bot_text) VALUES (?,?,?)",
            (rowid, user_text, bot_text),
        )
        self.conn.commit()

    def search(self, query: str, limit: int = 5) -> list[dict]:
        query = re.sub(r'[",;:!?()\\[\]{}|^~*]', ' ', query)
        query = ' '.join(query.split()) or "nex"
        c = self.conn.cursor()
        try:
            c.execute("""SELECT e.user_text, e.bot_text, e.route, e.timestamp
                FROM exchanges_fts f JOIN exchanges e ON f.rowid = e.id
                WHERE exchanges_fts MATCH ? ORDER BY rank LIMIT ?""",
                (query, limit))
            return [{"user": r[0], "bot": r[1], "route": r[2], "time": r[3]} for r in c.fetchall()]
        except Exception:
            return []

    def save_fact(self, key: str, value: str, source_node: str = ""):
        c = self.conn.cursor()
        c.execute(
            "INSERT OR REPLACE INTO facts (key, value, source_node, updated) VALUES (?,?,?,?)",
            (key, value, source_node, time.time()),
        )
        self.conn.commit()

    def get_fact(self, key: str) -> str:
        c = self.conn.cursor()
        c.execute("SELECT value FROM facts WHERE key=?", (key,))
        row = c.fetchone()
        return row[0] if row else ""

    def get_stats(self) -> dict:
        c = self.conn.cursor()
        c.execute("SELECT COUNT(*) FROM exchanges")
        total = c.fetchone()[0]
        c.execute("SELECT SUM(cost) FROM exchanges")
        total_cost = c.fetchone()[0] or 0
        c.execute("SELECT COUNT(DISTINCT session_id) FROM exchanges")
        sessions = c.fetchone()[0]
        return {"total_exchanges": total, "total_cost": round(total_cost, 4), "sessions": sessions}

    def log_node_event(self, node_id: str, event: str, data: dict = None):
        c = self.conn.cursor()
        c.execute(
            "INSERT INTO nodes_log (node_id, event, data) VALUES (?,?,?)",
            (node_id, event, json.dumps(data or {})),
        )
        self.conn.commit()
