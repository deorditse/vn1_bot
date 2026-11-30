import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from time import time
from typing import Any
from uuid import uuid4

from common import env

_TERMINAL_STATUSES = {"stopped", "completed", "failed"}
_ACTIVE_STATUSES = {"queued", "running", "stopping"}


@dataclass(frozen=True, slots=True)
class DescriptionBatchJob:
    job_id: str
    owner_id: str
    source_name: str
    product_type: str
    non_medicine_category: str | None
    status: str
    total: int
    processed: int
    success: int
    errors: int
    stop_requested: bool
    failure_reason: str | None
    created_at: float
    updated_at: float
    expires_at: float

    @property
    def can_download(self) -> bool:
        return self.status in {"completed", "stopped"}


@dataclass(frozen=True, slots=True)
class DescriptionBatchRow:
    job_id: str
    sequence: int
    source_row: int
    item_id: str | None
    instruction: str | None
    recipe: str | None
    status: str
    result: dict[str, str] | None
    error_reason: str | None


class DescriptionBatchStorage:
    def __init__(
        self,
        db_path: str = env.description_batch_db_path(),
        ttl_seconds: int = env.description_batch_ttl_seconds(),
    ) -> None:
        self._db_path = Path(db_path)
        self._ttl_seconds = ttl_seconds
        self._init_db()
        self._recover_stale_jobs()

    def create_job(
        self,
        *,
        owner_id: str,
        source_name: str,
        product_type: str,
        non_medicine_category: str | None,
        rows: list[dict[str, Any]],
    ) -> DescriptionBatchJob:
        self.prune_expired()
        now = time()
        job_id = uuid4().hex
        validation_errors = sum(row.get("status") == "error" for row in rows)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                INSERT INTO description_batch_jobs (
                    job_id, owner_id, source_name, product_type, non_medicine_category,
                    status, total, processed, success, errors, stop_requested,
                    failure_reason, created_at, updated_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, 'queued', ?, ?, 0, ?, 0, NULL, ?, ?, ?)
                """,
                (
                    job_id,
                    owner_id,
                    source_name,
                    product_type,
                    non_medicine_category,
                    len(rows),
                    validation_errors,
                    validation_errors,
                    now,
                    now,
                    now + self._ttl_seconds,
                ),
            )
            connection.executemany(
                """
                INSERT INTO description_batch_rows (
                    job_id, sequence, source_row, item_id, instruction, recipe,
                    status, result_json, error_reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?)
                """,
                [
                    (
                        job_id,
                        row["sequence"],
                        row["source_row"],
                        row.get("item_id"),
                        row.get("instruction"),
                        row.get("recipe"),
                        row.get("status", "pending"),
                        row.get("error_reason"),
                    )
                    for row in rows
                ],
            )
        return self.get_job_internal(job_id)

    def get_job(self, job_id: str, owner_id: str) -> DescriptionBatchJob | None:
        self.prune_expired()
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM description_batch_jobs WHERE job_id = ? AND owner_id = ?",
                (job_id, owner_id),
            ).fetchone()
        return self._job_from_row(row) if row else None

    def get_job_internal(self, job_id: str) -> DescriptionBatchJob | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM description_batch_jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
        return self._job_from_row(row) if row else None

    def get_rows(self, job_id: str, owner_id: str) -> list[DescriptionBatchRow]:
        if self.get_job(job_id, owner_id) is None:
            return []
        return self.get_rows_internal(job_id)

    def get_rows_internal(self, job_id: str) -> list[DescriptionBatchRow]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM description_batch_rows WHERE job_id = ? ORDER BY sequence",
                (job_id,),
            ).fetchall()
        return [self._batch_row_from_row(row) for row in rows]

    def mark_running(self, job_id: str) -> DescriptionBatchJob | None:
        self._set_status(job_id, "running", allowed={"queued"})
        return self.get_job_internal(job_id)

    def request_cancel(self, job_id: str, owner_id: str) -> DescriptionBatchJob | None:
        now = time()
        with self._connection() as connection:
            connection.execute(
                """
                UPDATE description_batch_jobs
                SET stop_requested = 1,
                    status = CASE WHEN status IN ('queued', 'running') THEN 'stopping' ELSE status END,
                    updated_at = ?
                WHERE job_id = ? AND owner_id = ?
                """,
                (now, job_id, owner_id),
            )
        return self.get_job(job_id, owner_id)

    def is_cancel_requested(self, job_id: str) -> bool:
        job = self.get_job_internal(job_id)
        return job is None or job.stop_requested

    def commit_success(self, job_id: str, *, sequence: int, result: dict[str, str]) -> bool:
        return self._commit_row(job_id, sequence, "success", json.dumps(result, ensure_ascii=False), None)

    def commit_error(self, job_id: str, *, sequence: int, reason: str) -> bool:
        return self._commit_row(job_id, sequence, "error", None, reason)

    def finish(self, job_id: str) -> DescriptionBatchJob | None:
        job = self.get_job_internal(job_id)
        if job is None or job.status in _TERMINAL_STATUSES:
            return job
        self._set_status(job_id, "stopped" if job.stop_requested else "completed", allowed=_ACTIVE_STATUSES)
        return self.get_job_internal(job_id)

    def fail(self, job_id: str, reason: str) -> DescriptionBatchJob | None:
        now = time()
        with self._connection() as connection:
            connection.execute(
                """UPDATE description_batch_jobs
                   SET status = 'failed', failure_reason = ?, updated_at = ?
                   WHERE job_id = ? AND status NOT IN ('completed', 'stopped')""",
                (reason, now, job_id),
            )
        return self.get_job_internal(job_id)

    def prune_expired(self) -> None:
        with self._connection() as connection:
            connection.execute("DELETE FROM description_batch_jobs WHERE expires_at <= ?", (time(),))

    def set_expires_at_for_test(self, job_id: str, expires_at: float) -> None:
        with self._connection() as connection:
            connection.execute(
                "UPDATE description_batch_jobs SET expires_at = ? WHERE job_id = ?",
                (expires_at, job_id),
            )

    def _commit_row(
        self,
        job_id: str,
        sequence: int,
        status: str,
        result_json: str | None,
        error_reason: str | None,
    ) -> bool:
        now = time()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            job = connection.execute(
                "SELECT stop_requested, status FROM description_batch_jobs WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            if job is None or bool(job["stop_requested"]) or job["status"] not in {"queued", "running"}:
                return False
            cursor = connection.execute(
                """
                UPDATE description_batch_rows
                SET status = ?, result_json = ?, error_reason = ?
                WHERE job_id = ? AND sequence = ? AND status = 'pending'
                """,
                (status, result_json, error_reason, job_id, sequence),
            )
            if cursor.rowcount != 1:
                return False
            counter_column = "success" if status == "success" else "errors"
            connection.execute(
                f"""
                UPDATE description_batch_jobs
                SET processed = processed + 1,
                    {counter_column} = {counter_column} + 1,
                    updated_at = ?
                WHERE job_id = ?
                """,
                (now, job_id),
            )
        return True

    def _set_status(self, job_id: str, status: str, *, allowed: set[str]) -> None:
        placeholders = ",".join("?" for _ in allowed)
        with self._connection() as connection:
            connection.execute(
                f"UPDATE description_batch_jobs SET status = ?, updated_at = ? "
                f"WHERE job_id = ? AND status IN ({placeholders})",
                (status, time(), job_id, *allowed),
            )

    def _init_db(self) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS description_batch_jobs (
                    job_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    product_type TEXT NOT NULL,
                    non_medicine_category TEXT,
                    status TEXT NOT NULL,
                    total INTEGER NOT NULL,
                    processed INTEGER NOT NULL,
                    success INTEGER NOT NULL,
                    errors INTEGER NOT NULL,
                    stop_requested INTEGER NOT NULL,
                    failure_reason TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    expires_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_description_batch_jobs_owner
                    ON description_batch_jobs(owner_id, job_id);
                CREATE INDEX IF NOT EXISTS idx_description_batch_jobs_expires
                    ON description_batch_jobs(expires_at);
                CREATE TABLE IF NOT EXISTS description_batch_rows (
                    job_id TEXT NOT NULL REFERENCES description_batch_jobs(job_id) ON DELETE CASCADE,
                    sequence INTEGER NOT NULL,
                    source_row INTEGER NOT NULL,
                    item_id TEXT,
                    instruction TEXT,
                    recipe TEXT,
                    status TEXT NOT NULL,
                    result_json TEXT,
                    error_reason TEXT,
                    PRIMARY KEY(job_id, sequence)
                );
                """
            )

    def _recover_stale_jobs(self) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                UPDATE description_batch_jobs
                SET status = 'failed',
                    failure_reason = 'Задача прервана из-за перезапуска сервиса',
                    updated_at = ?
                WHERE status IN ('queued', 'running', 'stopping')
                """,
                (time(),),
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._db_path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=5000")
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    @staticmethod
    def _job_from_row(row: sqlite3.Row) -> DescriptionBatchJob:
        return DescriptionBatchJob(
            job_id=str(row["job_id"]), owner_id=str(row["owner_id"]),
            source_name=str(row["source_name"]), product_type=str(row["product_type"]),
            non_medicine_category=row["non_medicine_category"], status=str(row["status"]),
            total=int(row["total"]), processed=int(row["processed"]), success=int(row["success"]),
            errors=int(row["errors"]), stop_requested=bool(row["stop_requested"]),
            failure_reason=row["failure_reason"], created_at=float(row["created_at"]),
            updated_at=float(row["updated_at"]), expires_at=float(row["expires_at"]),
        )

    @staticmethod
    def _batch_row_from_row(row: sqlite3.Row) -> DescriptionBatchRow:
        return DescriptionBatchRow(
            job_id=str(row["job_id"]), sequence=int(row["sequence"]),
            source_row=int(row["source_row"]), item_id=row["item_id"],
            instruction=row["instruction"], recipe=row["recipe"], status=str(row["status"]),
            result=json.loads(row["result_json"]) if row["result_json"] else None,
            error_reason=row["error_reason"],
        )


description_batch_storage = DescriptionBatchStorage()
