"""Однопроцессный SQLite inbox/outbox; пользовательский стек здесь не исполняется."""

import hashlib
import json
import os
import secrets
import sqlite3
from pathlib import Path
from typing import Any, BinaryIO
from uuid import uuid4


def canonical(value: Any) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def receipt_key(call: dict[str, Any]) -> str:
    return canonical(
        [call[name] for name in ("workspace_id", "session_id", "call_id", "attempt_id")]
    )


class ReceiptStore:
    """Хранить принятые назначения и готовые результаты, удерживая lock одного владельца."""

    def __init__(
        self,
        path: str | Path,
        *,
        origin: str,
        workspace_id: str | None,
        receiver_id: str | None = None,
    ) -> None:
        self.path = Path(path)
        self.origin, self.workspace_id = origin, workspace_id
        self.receiver_id = ""
        self._requested_receiver_id = receiver_id
        self._db: sqlite3.Connection | None = None
        self._lock: BinaryIO | None = None

    def open(self) -> None:
        if self._db is not None:
            raise RuntimeError("Хранилище уже открыто")
        self.path.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name != "nt":
            self.path.chmod(0o700)
        lock_path = self.path / "owner.lock"
        self._lock = open(os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600), "r+b")
        try:
            if os.name == "nt":
                import msvcrt

                self._lock.write(b"0")
                self._lock.seek(0)
                msvcrt.locking(self._lock.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined]
            else:
                import fcntl

                fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._lock.close()
            self._lock = None
            raise RuntimeError("Receipt store уже занят другим receiver") from None
        try:
            db_path = self.path / "receipts.sqlite3"
            fd = os.open(db_path, os.O_CREAT | os.O_RDWR, 0o600)
            if os.name != "nt":
                os.fchmod(fd, 0o600)
            os.close(fd)
            self._db = sqlite3.connect(db_path, check_same_thread=False, timeout=1)
            self._db.row_factory = sqlite3.Row
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
            self._db.executescript("""
                CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS receipts (
                    key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, payload TEXT NOT NULL,
                    state TEXT NOT NULL, result TEXT
                );
                CREATE TABLE IF NOT EXISTS call_results (workspace_id TEXT NOT NULL, call_id TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(workspace_id, call_id));
                CREATE TABLE IF NOT EXISTS bindings (session_id TEXT PRIMARY KEY, body TEXT NOT NULL);
            """)
            scope = canonical(
                {"version": 1, "origin": self.origin, "workspace_id": self.workspace_id}
            )
            existing = self._db.execute("SELECT value FROM metadata WHERE key='scope'").fetchone()
            if existing is not None and existing[0] != scope:
                raise ValueError("Receipt store принадлежит другой области API или версии SDK")
            with self._db:
                self._db.execute("INSERT OR IGNORE INTO metadata VALUES('scope', ?)", (scope,))
                self._db.execute(
                    "INSERT OR IGNORE INTO metadata VALUES('receiver_id', ?)",
                    (self._requested_receiver_id or "sdk_" + uuid4().hex,),
                )
            self.receiver_id = self._db.execute(
                "SELECT value FROM metadata WHERE key='receiver_id'"
            ).fetchone()[0]
            if (
                self._requested_receiver_id is not None
                and self.receiver_id != self._requested_receiver_id
            ):
                raise ValueError("Receipt store закреплён за другим receiver_id")
        except BaseException:
            self.close()
            raise

    def stream_token(self) -> str:
        row = self.db.execute("SELECT value FROM metadata WHERE key='stream_token'").fetchone()
        if row is not None:
            return str(row[0])
        value = secrets.token_urlsafe(32)
        with self.db:
            self.db.execute("INSERT INTO metadata VALUES('stream_token', ?)", (value,))
        return value

    def close(self) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None
        if self._lock is not None:
            self._lock.close()
            self._lock = None

    @property
    def db(self) -> sqlite3.Connection:
        if self._db is None:
            raise RuntimeError("Receipt store закрыт")
        return self._db

    def state(self, call: dict[str, Any]) -> str | None:
        row = self.db.execute(
            "SELECT state FROM receipts WHERE key=?", (receipt_key(call),)
        ).fetchone()
        return None if row is None else str(row[0])

    def accept(self, call: dict[str, Any]) -> str:
        payload = canonical(call)
        fingerprint = hashlib.sha256(payload.encode()).hexdigest()
        key = receipt_key(call)
        row = self.db.execute(
            "SELECT state,fingerprint FROM receipts WHERE key=?", (key,)
        ).fetchone()
        if row is not None:
            if row["fingerprint"] != fingerprint:
                raise ValueError("Конфликт содержимого одной попытки")
            return "abandoned" if row["state"] in {"abandoned", "stale"} else "duplicate"
        with self.db:
            self.db.execute(
                "INSERT INTO receipts VALUES(?,?,?,'accepted',NULL)", (key, fingerprint, payload)
            )
        return "accepted"

    def mark_executing(self, call: dict[str, Any]) -> None:
        with self.db:
            changed = self.db.execute(
                "UPDATE receipts SET state='executing' WHERE key=? AND state='accepted'",
                (receipt_key(call),),
            ).rowcount
            if changed != 1:
                raise RuntimeError("Попытка уже начата или закрыта")

    def completed_call(self, call: dict[str, Any]) -> dict[str, Any] | None:
        row = self.db.execute(
            "SELECT result FROM call_results WHERE workspace_id=? AND call_id=?",
            (call["workspace_id"], call["call_id"]),
        ).fetchone()
        return None if row is None else json.loads(row[0])

    def save_result(self, call: dict[str, Any], result: dict[str, Any]) -> None:
        body = canonical(result)
        with self.db:
            changed = self.db.execute(
                "UPDATE receipts SET state='result_ready',result=? WHERE key=? AND state='executing'",
                (body, receipt_key(call)),
            ).rowcount
            if changed != 1:
                raise RuntimeError("Нельзя сохранить результат вне выполняемой попытки")
            self.db.execute(
                "INSERT OR IGNORE INTO call_results(workspace_id,call_id,result) VALUES(?,?,?)",
                (call["workspace_id"], call["call_id"], body),
            )

    def acknowledge(self, call: dict[str, Any]) -> None:
        with self.db:
            self.db.execute(
                "UPDATE receipts SET state='acknowledged' WHERE key=? AND state='result_ready'",
                (receipt_key(call),),
            )

    def mark_stale(self, call: dict[str, Any]) -> None:
        with self.db:
            self.db.execute(
                "UPDATE receipts SET state='stale' WHERE key=? AND state != 'acknowledged'",
                (receipt_key(call),),
            )

    def result(self, call: dict[str, Any]) -> dict[str, Any] | None:
        row = self.db.execute(
            "SELECT result FROM receipts WHERE key=?", (receipt_key(call),)
        ).fetchone()
        return None if row is None or row[0] is None else json.loads(row[0])

    def recover(self) -> list[dict[str, Any]]:
        """Неизвестное исполнение не повторять; вернуть безопасно восстанавливаемые записи."""
        with self.db:
            self.db.execute("UPDATE receipts SET state='abandoned' WHERE state='executing'")
        return [
            {
                "payload": json.loads(row["payload"]),
                "state": row["state"],
                "result": None if row["result"] is None else json.loads(row["result"]),
            }
            for row in self.db.execute(
                "SELECT payload,state,result FROM receipts WHERE state IN ('accepted','result_ready')"
            )
        ]

    def bind(self, session_id: str, body: dict[str, Any]) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO bindings VALUES(?,?) ON CONFLICT(session_id) DO UPDATE SET body=excluded.body",
                (session_id, canonical(body)),
            )

    def bindings(self) -> dict[str, dict[str, Any]]:
        return {
            row[0]: json.loads(row[1])
            for row in self.db.execute("SELECT session_id,body FROM bindings")
        }

    def unbind(self, session_id: str) -> None:
        with self.db:
            self.db.execute("DELETE FROM bindings WHERE session_id=?", (session_id,))
