"""Transactional SQL shared by the embedded and hosted databases."""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class Database:
    def __init__(self, location=None):
        self.location = location or os.getenv("DATABASE_URL") or os.getenv("INFRAPILOT_DB", "data/infrapilot.sqlite3")
        self.postgres = self.location.startswith(("postgresql://", "postgres://"))
        if not self.postgres:
            Path(self.location).resolve().parent.mkdir(parents=True, exist_ok=True)

    def connect(self):
        if self.postgres:
            import psycopg
            from psycopg.rows import dict_row

            return psycopg.connect(self.location, row_factory=dict_row, connect_timeout=5)
        connection = sqlite3.connect(self.location, timeout=8)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    @contextmanager
    def transaction(self, write=False):
        connection = self.connect()
        try:
            if write and not self.postgres:
                connection.execute("BEGIN IMMEDIATE")
            yield Transaction(connection, self.postgres)
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def migrate(self):
        if not self.postgres:
            with self.transaction() as tx:
                tx.execute("PRAGMA journal_mode=WAL")
        with self.transaction(write=True) as tx:
            if self.postgres:
                tx.execute("SELECT pg_advisory_xact_lock(904522061)")
            tx.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY)")
            for migration in sorted(Path(__file__).with_name("migrations").glob("*.sql")):
                if tx.one("SELECT version FROM schema_migrations WHERE version=?", migration.name):
                    continue
                for statement in migration.read_text(encoding="utf-8").split(";"):
                    if statement.strip():
                        tx.execute(statement)
                tx.execute("INSERT INTO schema_migrations VALUES (?)", migration.name)
            if self.postgres:
                tx.execute("""CREATE OR REPLACE FUNCTION refuse_audit_change() RETURNS trigger AS $$
                    BEGIN RAISE EXCEPTION 'audit records are append-only'; END; $$ LANGUAGE plpgsql""")
                if not tx.one("SELECT 1 FROM pg_trigger WHERE tgname='infrapilot_audit_immutable' AND tgrelid='audit'::regclass"):
                    tx.execute("""CREATE TRIGGER infrapilot_audit_immutable BEFORE UPDATE OR DELETE OR TRUNCATE
                        ON audit FOR EACH STATEMENT EXECUTE FUNCTION refuse_audit_change()""")
            else:
                for operation in ("UPDATE", "DELETE"):
                    tx.execute(f"""CREATE TRIGGER IF NOT EXISTS audit_no_{operation.lower()} BEFORE {operation} ON audit
                        BEGIN SELECT RAISE(ABORT, 'audit records are append-only'); END""")


class Transaction:
    def __init__(self, connection, postgres):
        self.connection = connection
        self.postgres = postgres

    def execute(self, sql, *params):
        return self.connection.execute(sql.replace("?", "%s") if self.postgres else sql, params)

    def many(self, sql, rows):
        with _cursor(self.connection) as cursor:
            cursor.executemany(sql.replace("?", "%s") if self.postgres else sql, rows)
            return cursor.rowcount

    def one(self, sql, *params):
        row = self.execute(sql, *params).fetchone()
        return dict(row) if row is not None else None

    def all(self, sql, *params):
        return [dict(row) for row in self.execute(sql, *params).fetchall()]

    def lock_workspace(self, workspace_id):
        suffix = " FOR UPDATE" if self.postgres else ""
        return self.one("SELECT * FROM workspaces WHERE id=?" + suffix, workspace_id)


@contextmanager
def _cursor(connection):
    cursor = connection.cursor()
    try:
        yield cursor
    finally:
        cursor.close()
