import math
import time
import sqlite3
import logging

from pathlib import Path
from datetime import datetime, timezone
from contextlib import closing


DB_PATH = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "performance.db"
)

MAX_RECORDS = 2000

logger = logging.getLogger(__name__)


def safe_number(value):

    if isinstance(value, bool):
        return None

    if not isinstance(value, (int, float)):
        return None

    try:
        number = float(value)

    except (ValueError, OverflowError):
        return None

    if not math.isfinite(number) or number < 0:
        return None

    return number


def connect_database(db_path=DB_PATH):

    db_path = Path(db_path)

    db_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    connection = sqlite3.connect(
        str(db_path),
        timeout=5,
    )

    connection.row_factory = sqlite3.Row

    return connection


def initialize_database(db_path=DB_PATH):

    with closing(
        connect_database(db_path)
    ) as connection:

        with connection:

            connection.execute("""
                CREATE TABLE IF NOT EXISTS performance (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    duration_seconds REAL NOT NULL,
                    first_chunk_seconds REAL,
                    tokens_per_second REAL,
                    generated_tokens INTEGER,

                    CHECK (
                        outcome IN (
                            'completed',
                            'cancelled',
                            'failed'
                        )
                    )
                )
            """)


def save_measurement(
    kind,
    operation,
    outcome,
    duration_seconds,
    metrics=None,
    db_path=DB_PATH,
):

    if kind not in ("stream", "command"):

        raise ValueError("Invalid operation kind.")

    if outcome not in (
        "completed",
        "cancelled",
        "failed",
    ):

        raise ValueError("Invalid operation outcome.")

    if kind == "stream":
        # Fixed labels only; never persist user text or conversation IDs.
        if operation not in ("direct", "conversation", "scoped"):
            operation = "direct"

    else:

        # Store only the command name.
        # Never store its arguments.

        operation = operation.split()[0]

        if not operation.startswith("/"):
            raise ValueError("Invalid command name.")

        if len(operation) > 40:
            raise ValueError("Command name too long.")

    metrics = metrics or {}

    duration = safe_number(duration_seconds)

    if duration is None:
        raise ValueError("Invalid duration.")

    first_chunk = safe_number(
        metrics.get("first_chunk_seconds")
    )

    speed = safe_number(
        metrics.get("tokens_per_second")
    )

    tokens = metrics.get("eval_count")

    if (
        type(tokens) is not int
        or not 0 <= tokens <= 1000000
    ):
        tokens = None

    timestamp = datetime.now(
        timezone.utc
    ).isoformat(timespec="milliseconds")

    initialize_database(db_path)

    with closing(
        connect_database(db_path)
    ) as connection:

        with connection:

            connection.execute("""
                INSERT INTO performance (
                    created_at,
                    kind,
                    operation,
                    outcome,
                    duration_seconds,
                    first_chunk_seconds,
                    tokens_per_second,
                    generated_tokens
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                timestamp,
                kind,
                operation,
                outcome,
                duration,
                first_chunk,
                speed,
                tokens,
            ))

            # Retain only the latest records.

            connection.execute("""
                DELETE FROM performance
                WHERE id NOT IN (
                    SELECT id
                    FROM performance
                    ORDER BY id DESC
                    LIMIT ?
                )
            """, (MAX_RECORDS,))


def get_recent_measurements(
    limit=100,
    db_path=DB_PATH,
):

    limit = max(1, min(int(limit), MAX_RECORDS))

    initialize_database(db_path)

    with closing(
        connect_database(db_path)
    ) as connection:

        rows = connection.execute("""
            SELECT *
            FROM performance
            ORDER BY id DESC
            LIMIT ?
        """, (limit,)).fetchall()

        return [dict(row) for row in rows]


def measure_operation(
    operation_function,
    *,
    kind,
    operation,
    stop_event,
    terminal,
    db_path=DB_PATH,
):

    started = time.perf_counter()

    outcome = "failed"

    try:

        result = operation_function()

        if terminal.get("type") in ("done", "result"):

            outcome = "completed"

        elif stop_event.is_set():

            outcome = "cancelled"

        return result

    finally:

        elapsed = time.perf_counter() - started

        metrics = (
            terminal
            if kind == "stream"
            and outcome == "completed"
            else {}
        )

        try:

            save_measurement(
                kind=kind,
                operation=operation,
                outcome=outcome,
                duration_seconds=round(elapsed, 4),
                metrics=metrics,
                db_path=db_path,
            )

        except Exception as error:

            # Monitoring failures must not break
            # the existing AI Agent operation.

            logger.warning(
                "Performance recording failed: %s",
                type(error).__name__,
            )