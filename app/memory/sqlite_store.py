import sqlite3

from pathlib import Path
from datetime import datetime, timezone


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATABASE_PATH = PROJECT_ROOT / "data" / "agent_memory.db"


class MemoryStore:

    def __init__(self, db_path=DATABASE_PATH):
        self.db_path = Path(db_path)

        self.db_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.conn = sqlite3.connect(
            str(self.db_path),
            timeout=10,
        )

        self.conn.row_factory = sqlite3.Row

        self.conn.execute(
            "PRAGMA secure_delete = ON"
        )

        self.initialize_database()

    def initialize_database(self):

        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_text TEXT NOT NULL,
                assistant_text TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                note TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
        """)

        self.conn.commit()

    @staticmethod
    def current_timestamp():

        return datetime.now(
            timezone.utc
        ).isoformat(timespec="seconds")

    # ==========================================
    # CONVERSATION MEMORY
    # ==========================================

    def save_turn(self, user_text, assistant_text):

        with self.conn:

            self.conn.execute(
                """
                INSERT INTO conversations (
                    user_text,
                    assistant_text,
                    created_at
                )
                VALUES (?, ?, ?)
                """,
                (
                    user_text,
                    assistant_text,
                    self.current_timestamp(),
                ),
            )

    def recent_turns(self, limit=10):

        rows = self.conn.execute(
            """
            SELECT *
            FROM conversations
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

        return list(reversed(rows))

    def search_history(self, query, limit=10):

        return self.conn.execute(
            """
            SELECT *
            FROM conversations
            WHERE
                instr(lower(user_text), lower(?)) > 0
                OR
                instr(lower(assistant_text), lower(?)) > 0
            ORDER BY id DESC
            LIMIT ?
            """,
            (query, query, limit),
        ).fetchall()

    def clear_history(self):

        with self.conn:

            self.conn.execute(
                "DELETE FROM conversations"
            )

    # ==========================================
    # LONG-TERM MEMORY
    # ==========================================

    def remember(self, note):

        note = note.strip()

        if not note:
            raise ValueError(
                "Memory cannot be empty."
            )

        if len(note) > 250:
            raise ValueError(
                "Memory must be 250 characters or fewer."
            )

        with self.conn:

            cursor = self.conn.execute(
                """
                INSERT INTO memories (
                    note,
                    created_at
                )
                VALUES (?, ?)
                """,
                (
                    note,
                    self.current_timestamp(),
                ),
            )

        return cursor.lastrowid

    def list_memories(self):

        return self.conn.execute(
            """
            SELECT *
            FROM memories
            ORDER BY id DESC
            """
        ).fetchall()

    def forget(self, memory_id):

        with self.conn:

            cursor = self.conn.execute(
                """
                DELETE FROM memories
                WHERE id = ?
                """,
                (memory_id,),
            )

        return cursor.rowcount > 0

    def clear_memories(self):

        with self.conn:

            self.conn.execute(
                "DELETE FROM memories"
            )

    # ==========================================
    # DATABASE INFORMATION
    # ==========================================

    def stats(self):

        conversations = self.conn.execute(
            "SELECT COUNT(*) FROM conversations"
        ).fetchone()[0]

        memories = self.conn.execute(
            "SELECT COUNT(*) FROM memories"
        ).fetchone()[0]

        size = self.db_path.stat().st_size

        return {
            "conversations": conversations,
            "memories": memories,
            "size_bytes": size,
            "database": str(self.db_path),
        }

    def close(self):

        self.conn.close()