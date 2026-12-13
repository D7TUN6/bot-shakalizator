import sqlite3
import os
from pathlib import Path

from src.effects import HiFiEffect, HiFiManualParams

_USER_COLUMNS = [
    ("user_id", "INTEGER PRIMARY KEY"),
    ("lang", "TEXT NOT NULL DEFAULT 'ru'"),
    ("show_vpn_warning", "INTEGER NOT NULL DEFAULT 1"),
    ("hifi_mode", "TEXT NOT NULL DEFAULT 'off'"),
    ("hifi_gamma", "REAL"),
    ("hifi_contrast", "REAL"),
    ("hifi_saturation", "REAL"),
    ("hifi_sharpness", "REAL"),
    ("hifi_denoise", "REAL"),
]


class Database:
    def __init__(self, db_path=None):
        if db_path is None:
            base = os.environ.get("SHAKALIZATOR_DATA_DIR") or str(
                Path(__file__).parent.parent / "data"
            )
            db_path = str(Path(base) / "users.db")
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self.conn.execute("PRAGMA page_size = 4096")
        self.conn.execute("PRAGMA cache_size = -2000")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA synchronous = NORMAL")
        self.conn.execute("PRAGMA temp_store = FILE")
        self.conn.execute("PRAGMA busy_timeout = 30000")
        self.conn.execute("PRAGMA mmap_size = 0")
        self.conn.execute("PRAGMA journal_size_limit = 4096")
        self.conn.execute("PRAGMA wal_autocheckpoint = 100")
        self._init_tables()

    def _init_tables(self):
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                lang TEXT NOT NULL DEFAULT 'ru',
                show_vpn_warning INTEGER NOT NULL DEFAULT 1,
                hifi_mode TEXT NOT NULL DEFAULT 'off'
            )
            """
        )
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(users)")}
        for col, ty in _USER_COLUMNS[3:]:
            if col not in columns:
                self.conn.execute(f"ALTER TABLE users ADD COLUMN {col} {ty}")

        info = {
            row[1]: row for row in self.conn.execute("PRAGMA table_info(users)")
        }
        if info.get("hifi_mode", (None,) * 5)[4] not in ("'off'", '"off"'):
            self._rebuild_users()

        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)"
        )
        cursor = self.conn.execute(
            "INSERT OR IGNORE INTO meta(key, value) VALUES ('hifi_reset_v2', '1')"
        )
        if cursor.rowcount > 0:
            self.conn.execute("UPDATE users SET hifi_mode = 'off'")
            print("reset all users to hifi_mode='off' (one-time migration)")
        self.conn.commit()

    def _rebuild_users(self):
        columns = [row[1] for row in self.conn.execute("PRAGMA table_info(users)")]
        definition = ",\n                ".join(f"{name} {ty}" for name, ty in _USER_COLUMNS)
        self.conn.commit()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(f"CREATE TABLE users_new (\n                {definition}\n            )")
            shared = [name for name, _ in _USER_COLUMNS if name in columns]
            names = ", ".join(shared)
            self.conn.execute(
                f"INSERT INTO users_new ({names}) SELECT {names} FROM users"
            )
            self.conn.execute("DROP TABLE users")
            self.conn.execute("ALTER TABLE users_new RENAME TO users")
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def _ensure_row(self, user_id):
        self.conn.execute(
            "INSERT OR IGNORE INTO users (user_id) VALUES (?)", (user_id,)
        )
        self.conn.commit()

    def get_lang(self, user_id):
        row = self.conn.execute(
            "SELECT lang FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
        return row[0] if row else "ru"

    def set_lang(self, user_id, lang):
        self._ensure_row(user_id)
        self.conn.execute(
            "UPDATE users SET lang = ? WHERE user_id = ?", (lang, user_id)
        )
        self.conn.commit()

    def get_vpn_warning(self, user_id):
        row = self.conn.execute(
            "SELECT show_vpn_warning FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
        return bool(row[0]) if row else True

    def set_vpn_warning(self, user_id, value):
        self._ensure_row(user_id)
        self.conn.execute(
            "UPDATE users SET show_vpn_warning = ? WHERE user_id = ?",
            (int(value), user_id),
        )
        self.conn.commit()

    def get_hifi_mode(self, user_id):
        row = self.conn.execute(
            "SELECT hifi_mode FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
        return row[0] if row else "off"

    def set_hifi_mode(self, user_id, mode):
        self._ensure_row(user_id)
        self.conn.execute(
            "UPDATE users SET hifi_mode = ? WHERE user_id = ?", (mode, user_id)
        )
        self.conn.commit()

    def get_hifi_params(self, user_id):
        row = self.conn.execute(
            "SELECT hifi_gamma, hifi_contrast, hifi_saturation, hifi_sharpness, hifi_denoise "
            "FROM users WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if row:
            base = HiFiManualParams()
            return HiFiManualParams(
                gamma=row[0] if row[0] is not None else base.gamma,
                contrast=row[1] if row[1] is not None else base.contrast,
                saturation=row[2] if row[2] is not None else base.saturation,
                sharpness=row[3] if row[3] is not None else base.sharpness,
                denoise=row[4] if row[4] is not None else base.denoise,
            )
        return HiFiManualParams()

    def set_hifi_params(self, user_id, params):
        self._ensure_row(user_id)
        self.conn.execute(
            "UPDATE users SET hifi_gamma=?, hifi_contrast=?, hifi_saturation=?, "
            "hifi_sharpness=?, hifi_denoise=? WHERE user_id=?",
            (
                params.gamma,
                params.contrast,
                params.saturation,
                params.sharpness,
                params.denoise,
                user_id,
            ),
        )
        self.conn.commit()

    def get_hifi_effect(self, user_id):
        mode = self.get_hifi_mode(user_id)
        params = self.get_hifi_params(user_id)
        return HiFiEffect.from_mode(mode, params)

    def close(self):
        self.conn.close()
