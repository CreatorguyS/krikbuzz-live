"""SQLite locally, recoverable PostgreSQL for ephemeral free hosting."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class StorageUnavailable(RuntimeError):
    """Temporary storage failure; a write/commit may have an uncertain outcome."""


class Connection:
    def __init__(self, file_path, url=None, named=False):
        self.postgres = bool(url)
        self.url = url
        self.named = named
        self.in_transaction = False
        self.conn = None
        if self.postgres:
            import psycopg
            from psycopg.rows import dict_row, tuple_row
            self.driver = psycopg
            self.factory = dict_row if named else tuple_row
            self.integrity_error = psycopg.IntegrityError
            self.connection_errors = (psycopg.OperationalError, psycopg.InterfaceError)
            self._connect()
        else:
            if file_path != ":memory:":
                Path(file_path).parent.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(file_path, check_same_thread=False, isolation_level=None)
            if named:
                self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.integrity_error = sqlite3.IntegrityError

    def _connect(self):
        try:
            self.conn = self.driver.connect(
                self.url, autocommit=True, connect_timeout=4,
                row_factory=self.factory, prepare_threshold=None,
            )
        except self.connection_errors as exc:
            raise StorageUnavailable("Database temporarily unavailable") from exc

    def _discard(self):
        conn, self.conn = self.conn, None
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    def _ensure_connection(self):
        if self.conn is None or self.conn.closed or self.conn.broken:
            if self.in_transaction:
                raise StorageUnavailable("Database connection lost in transaction")
            self._discard()
            self._connect()

    def execute(self, sql, params=()):
        if not self.postgres:
            return self.conn.execute(sql, params)
        sql = sql.replace("?", "%s")
        if sql == "BEGIN IMMEDIATE":
            sql = "BEGIN"
        # Retry a single safe read outside a transaction; NEVER replay writes,
        # COMMIT, or an individual query from a partially executed transaction.
        # All SELECTs used here outside transactions are read-only queries.
        retries = int(not self.in_transaction and sql.lstrip().upper().startswith("SELECT "))
        for attempt in range(retries + 1):
            try:
                self._ensure_connection()
                return self.conn.execute(sql, params)
            except self.connection_errors as exc:
                self._discard()
                if attempt == retries:
                    raise StorageUnavailable("Database connection lost") from exc
            except StorageUnavailable:
                self._discard()
                if attempt == retries:
                    raise

    @contextmanager
    def transaction(self):
        if self.in_transaction:
            raise RuntimeError("Nested transaction is not supported")
        self.execute("BEGIN IMMEDIATE")
        self.in_transaction = True
        try:
            yield
            self.execute("COMMIT")
        except BaseException:
            # A dead connection already aborted its uncommitted transaction.
            # Don't reconnect merely to roll back, and don't mask the root error.
            try:
                if self.conn is not None and (not self.postgres or not self.conn.closed):
                    self.execute("ROLLBACK")
            except Exception:
                if self.postgres:
                    self._discard()
            raise
        finally:
            self.in_transaction = False

    def init(self, script):
        if not self.postgres:
            self.conn.executescript(script)
            return
        # Portable schema uses integer ids locally, generated ids in PostgreSQL.
        script = script.replace("id INTEGER PRIMARY KEY", "id BIGSERIAL PRIMARY KEY")
        script = script.replace("user_id INTEGER", "user_id BIGINT")
        script = script.replace("seq INTEGER PRIMARY KEY", "seq BIGINT PRIMARY KEY")
        script = script.replace("expires REAL", "expires DOUBLE PRECISION")
        script = script.replace("created REAL", "created DOUBLE PRECISION")
        for statement in script.split(";"):
            if statement.strip():
                self.execute(statement)

    def close(self):
        if self.postgres:
            self._discard()
        else:
            self.conn.close()
