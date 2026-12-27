"""SQLite locally, optional PostgreSQL for ephemeral free hosting."""
import sqlite3
from pathlib import Path


class Connection:
    def __init__(self, file_path, url=None, named=False):
        self.postgres = bool(url)
        if self.postgres:
            import psycopg
            from psycopg.rows import dict_row, tuple_row

            self.conn = psycopg.connect(
                url, autocommit=True, connect_timeout=12,
                row_factory=dict_row if named else tuple_row, prepare_threshold=None,
            )
            self.integrity_error = psycopg.IntegrityError
        else:
            if file_path != ":memory:":
                Path(file_path).parent.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(file_path, check_same_thread=False, isolation_level=None)
            if named:
                self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.integrity_error = sqlite3.IntegrityError

    def execute(self, sql, params=()):
        if self.postgres:
            sql = sql.replace("?", "%s")
            if sql == "BEGIN IMMEDIATE":
                sql = "BEGIN"
        return self.conn.execute(sql, params)

    def init(self, script):
        if not self.postgres:
            self.conn.executescript(script)
            return
        # Portable schema uses integer ids locally, generated ids in PostgreSQL.
        script = script.replace("id INTEGER PRIMARY KEY", "id BIGSERIAL PRIMARY KEY")
        # Replace user FK and timestamp precision; event sequence has no auto increment.
        script = script.replace("user_id INTEGER", "user_id BIGINT")
        script = script.replace("seq INTEGER PRIMARY KEY", "seq BIGINT PRIMARY KEY")
        script = script.replace("expires REAL", "expires DOUBLE PRECISION")
        script = script.replace("created REAL", "created DOUBLE PRECISION")
        for statement in script.split(";"):
            if statement.strip():
                self.execute(statement)

    def close(self):
        self.conn.close()
