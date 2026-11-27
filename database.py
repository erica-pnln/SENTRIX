"""Database layer: Laragon MySQL/MariaDB, with automatic SQLite fallback."""
import sqlite3
from datetime import datetime, timedelta

import numpy as np
from werkzeug.security import generate_password_hash

import config

try:
    import pymysql
except ImportError:  # pragma: no cover
    pymysql = None

MYSQL_DDL = [
    """CREATE TABLE IF NOT EXISTS admins (
        id INT AUTO_INCREMENT PRIMARY KEY,
        username VARCHAR(60) NOT NULL UNIQUE,
        password_hash VARCHAR(255) NOT NULL
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS persons (
        id INT AUTO_INCREMENT PRIMARY KEY,
        id_number VARCHAR(50) NOT NULL UNIQUE,
        full_name VARCHAR(120) NOT NULL,
        role VARCHAR(80) NOT NULL DEFAULT '',
        photo VARCHAR(255) NOT NULL DEFAULT '',
        active TINYINT NOT NULL DEFAULT 1,
        created_at DATETIME NOT NULL
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS face_embeddings (
        id INT AUTO_INCREMENT PRIMARY KEY,
        person_id INT NOT NULL,
        embedding LONGBLOB NOT NULL,
        created_at DATETIME NOT NULL,
        FOREIGN KEY (person_id) REFERENCES persons(id) ON DELETE CASCADE
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS access_logs (
        id INT AUTO_INCREMENT PRIMARY KEY,
        person_id INT NULL,
        id_number VARCHAR(50) NOT NULL,
        full_name VARCHAR(120) NOT NULL,
        score FLOAT NOT NULL,
        created_at DATETIME NOT NULL,
        door_closed_at DATETIME NULL,
        door_open TINYINT NOT NULL DEFAULT 0
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS intruder_alerts (
        id INT AUTO_INCREMENT PRIMARY KEY,
        created_at DATETIME NOT NULL,
        snapshot VARCHAR(255) NOT NULL,
        message VARCHAR(255) NOT NULL,
        notified TINYINT NOT NULL DEFAULT 0
    ) ENGINE=InnoDB""",
]

SQLITE_DDL = [
    """CREATE TABLE IF NOT EXISTS admins (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS persons (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        id_number TEXT NOT NULL UNIQUE,
        full_name TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT '',
        photo TEXT NOT NULL DEFAULT '',
        active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS face_embeddings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
        embedding BLOB NOT NULL,
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS access_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        person_id INTEGER,
        id_number TEXT NOT NULL,
        full_name TEXT NOT NULL,
        score REAL NOT NULL,
        created_at TEXT NOT NULL,
        door_closed_at TEXT,
        door_open INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS intruder_alerts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at TEXT NOT NULL,
        snapshot TEXT NOT NULL,
        message TEXT NOT NULL,
        notified INTEGER NOT NULL DEFAULT 0
    )""",
]


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class Database:
    def __init__(self):
        self.kind = "sqlite"
        if config.DB_TYPE == "mysql":
            try:
                if pymysql is None:
                    raise RuntimeError("PyMySQL is not installed")
                conn = self._mysql_conn(with_db=False)
                with conn.cursor() as cur:
                    cur.execute(
                        "CREATE DATABASE IF NOT EXISTS `%s` CHARACTER SET utf8mb4" % config.MYSQL["database"]
                    )
                conn.commit()
                conn.close()
                self.kind = "mysql"
            except Exception as exc:
                print(f"[db] MySQL not available ({exc}). Falling back to SQLite.")
        self._create_tables()
        self._ensure_access_log_door_columns()
        self._ensure_default_admin()
        print(f"[db] Using {self.kind.upper()}")

    # ---------- connections ----------
    def _mysql_conn(self, with_db=True):
        c = config.MYSQL
        return pymysql.connect(
            host=c["host"], port=c["port"], user=c["user"], password=c["password"],
            database=c["database"] if with_db else None,
            charset="utf8mb4", connect_timeout=3,
            cursorclass=pymysql.cursors.DictCursor,
        )

    def _conn(self):
        if self.kind == "mysql":
            return self._mysql_conn()
        conn = sqlite3.connect(config.SQLITE_PATH, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _q(self, sql, params=(), fetch=None):
        """Run one query. fetch: 'all' | 'one' | None (returns lastrowid)."""
        if self.kind == "sqlite":
            sql = sql.replace("%s", "?")
        conn = self._conn()
        try:
            cur = conn.cursor()
            cur.execute(sql, params)
            if fetch == "all":
                result = [self._clean(r) for r in cur.fetchall()]
            elif fetch == "one":
                row = cur.fetchone()
                result = self._clean(row) if row else None
            else:
                result = cur.lastrowid
            conn.commit()
            return result
        finally:
            conn.close()

    @staticmethod
    def _clean(row):
        d = dict(row)
        for k, v in d.items():
            if isinstance(v, datetime):
                d[k] = v.strftime("%Y-%m-%d %H:%M:%S")
        return d

    def _create_tables(self):
        for ddl in (MYSQL_DDL if self.kind == "mysql" else SQLITE_DDL):
            self._q(ddl)

    def _ensure_access_log_door_columns(self):
        if self.kind == "sqlite":
            columns = {row["name"] for row in self._q("PRAGMA table_info(access_logs)", fetch="all")}
            if "door_closed_at" not in columns:
                self._q("ALTER TABLE access_logs ADD COLUMN door_closed_at TEXT")
            if "door_open" not in columns:
                self._q("ALTER TABLE access_logs ADD COLUMN door_open INTEGER NOT NULL DEFAULT 0")
            return

        if not self._q("SHOW COLUMNS FROM access_logs LIKE %s", ("door_closed_at",), "one"):
            self._q("ALTER TABLE access_logs ADD COLUMN door_closed_at DATETIME NULL")
        if not self._q("SHOW COLUMNS FROM access_logs LIKE %s", ("door_open",), "one"):
            self._q("ALTER TABLE access_logs ADD COLUMN door_open TINYINT NOT NULL DEFAULT 0")

    # ---------- admins ----------
    def _ensure_default_admin(self):
        if not self._q("SELECT id FROM admins LIMIT 1", fetch="one"):
            self._q(
                "INSERT INTO admins (username, password_hash) VALUES (%s, %s)",
                (config.DEFAULT_ADMIN_USER, generate_password_hash(config.DEFAULT_ADMIN_PASSWORD)),
            )
            print(f"[auth] Default admin created: {config.DEFAULT_ADMIN_USER} / {config.DEFAULT_ADMIN_PASSWORD}")

    def get_admin(self, username):
        return self._q("SELECT * FROM admins WHERE username = %s", (username,), "one")

    def get_admin_by_id(self, admin_id):
        return self._q("SELECT * FROM admins WHERE id = %s", (admin_id,), "one")

    def set_admin_password(self, admin_id, password):
        self._q("UPDATE admins SET password_hash = %s WHERE id = %s", (generate_password_hash(password), admin_id))

    # ---------- persons ----------
    def get_person(self, person_id):
        return self._q("SELECT * FROM persons WHERE id = %s", (person_id,), "one")

    def get_person_by_idnumber(self, id_number):
        return self._q("SELECT * FROM persons WHERE id_number = %s", (id_number,), "one")

    def add_person(self, id_number, full_name, role):
        return self._q(
            "INSERT INTO persons (id_number, full_name, role, created_at) VALUES (%s, %s, %s, %s)",
            (id_number, full_name, role, now_str()),
        )

    def update_person(self, person_id, full_name, role, active):
        self._q(
            "UPDATE persons SET full_name = %s, role = %s, active = %s WHERE id = %s",
            (full_name, role, 1 if active else 0, person_id),
        )

    def set_photo(self, person_id, filename):
        self._q("UPDATE persons SET photo = %s WHERE id = %s", (filename, person_id))

    def list_persons(self):
        return self._q(
            """SELECT p.id, p.id_number, p.full_name, p.role, p.photo, p.active, p.created_at,
                      COUNT(e.id) AS samples
               FROM persons p LEFT JOIN face_embeddings e ON e.person_id = p.id
               GROUP BY p.id, p.id_number, p.full_name, p.role, p.photo, p.active, p.created_at
               ORDER BY p.full_name""",
            fetch="all",
        )

    def delete_person(self, person_id):
        self._q("DELETE FROM face_embeddings WHERE person_id = %s", (person_id,))
        self._q("DELETE FROM persons WHERE id = %s", (person_id,))

    # ---------- face embeddings ----------
    def add_embedding(self, person_id, emb):
        self._q(
            "INSERT INTO face_embeddings (person_id, embedding, created_at) VALUES (%s, %s, %s)",
            (person_id, np.asarray(emb, dtype=np.float32).tobytes(), now_str()),
        )

    def sample_count(self, person_id):
        row = self._q("SELECT COUNT(*) AS c FROM face_embeddings WHERE person_id = %s", (person_id,), "one")
        return int(row["c"])

    def load_gallery(self):
        """Only ACTIVE persons can be recognized (disabled people are treated as intruders)."""
        rows = self._q(
            """SELECT e.person_id, p.full_name, p.id_number, e.embedding
               FROM face_embeddings e JOIN persons p ON p.id = e.person_id
               WHERE p.active = 1""",
            fetch="all",
        )
        return [
            (r["person_id"], {"name": r["full_name"], "id_number": r["id_number"]},
             np.frombuffer(bytes(r["embedding"]), dtype=np.float32))
            for r in rows
        ]

    # ---------- access logs ----------
    def open_access_log(self, person_id, id_number, full_name, score):
        entry_id = self._q(
            """INSERT INTO access_logs
               (person_id, id_number, full_name, score, created_at, door_open)
               VALUES (%s, %s, %s, %s, %s, 1)""",
            (person_id, id_number, full_name, float(score), now_str()),
        )
        return self.get_access_log(entry_id)

    def get_access_log(self, entry_id):
        return self._q("SELECT * FROM access_logs WHERE id = %s", (entry_id,), "one")

    def get_open_access_log(self):
        return self._q("SELECT * FROM access_logs WHERE door_open = 1 ORDER BY id DESC LIMIT 1", fetch="one")

    def get_latest_access_log(self):
        return self._q("SELECT * FROM access_logs ORDER BY id DESC LIMIT 1", fetch="one")

    def close_access_log(self, entry_id):
        if not self._q(
            "SELECT id FROM access_logs WHERE id = %s AND door_open = 1", (entry_id,), "one"
        ):
            return None
        self._q(
            "UPDATE access_logs SET door_closed_at = %s, door_open = 0 WHERE id = %s AND door_open = 1",
            (now_str(), entry_id),
        )
        return self.get_access_log(entry_id)

    def list_access_logs(self, q="", date="", limit=300):
        sql, params = "SELECT * FROM access_logs WHERE 1=1", []
        if q:
            sql += " AND (full_name LIKE %s OR id_number LIKE %s)"
            params += [f"%{q}%", f"%{q}%"]
        if date:
            try:
                d0 = datetime.strptime(date, "%Y-%m-%d")
                sql += " AND created_at >= %s AND created_at < %s"
                params += [d0.strftime("%Y-%m-%d %H:%M:%S"), (d0 + timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")]
            except ValueError:
                pass
        sql += " ORDER BY id DESC LIMIT %s"
        params.append(int(limit))
        return self._q(sql, tuple(params), "all")

    # ---------- intruder alerts ----------
    def add_alert(self, snapshot, message):
        return self._q(
            "INSERT INTO intruder_alerts (created_at, snapshot, message) VALUES (%s, %s, %s)",
            (now_str(), snapshot, message),
        )

    def mark_notified(self, alert_id):
        self._q("UPDATE intruder_alerts SET notified = 1 WHERE id = %s", (alert_id,))

    def list_alerts(self, limit=80):
        return self._q("SELECT * FROM intruder_alerts ORDER BY id DESC LIMIT %s", (limit,), "all")

    def get_alert(self, alert_id):
        return self._q("SELECT * FROM intruder_alerts WHERE id = %s", (alert_id,), "one")

    def delete_alert(self, alert_id):
        self._q("DELETE FROM intruder_alerts WHERE id = %s", (alert_id,))

    def clear_alerts(self):
        self._q("DELETE FROM intruder_alerts")

    # ---------- stats ----------
    def stats(self):
        today = datetime.now().strftime("%Y-%m-%d 00:00:00")
        one = lambda sql, p=(): int(self._q(sql, p, "one")["c"])
        return {
            "persons": one("SELECT COUNT(*) AS c FROM persons"),
            "entries_today": one("SELECT COUNT(*) AS c FROM access_logs WHERE created_at >= %s", (today,)),
            "alerts_today": one("SELECT COUNT(*) AS c FROM intruder_alerts WHERE created_at >= %s", (today,)),
            "alerts_total": one("SELECT COUNT(*) AS c FROM intruder_alerts"),
            "db": self.kind,
        }
