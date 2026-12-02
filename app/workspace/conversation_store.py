import sqlite3
import uuid

from pathlib import Path
from datetime import datetime, timezone
from contextlib import contextmanager, closing


DB_PATH = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "conversations.db"
)


class ConversationNotFound(Exception):
    pass


class ConversationArchived(Exception):
    pass


class ProjectNotFound(Exception):
    pass


class ProjectConflict(Exception):
    pass


class ProjectScopeChanged(Exception):
    pass


_UNCHECKED_PROJECT = object()


def project_id_value(value):
    if not isinstance(value, str):
        raise ValueError("Invalid project ID.")
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise ValueError("Invalid project ID.") from None


def project_scope(value):
    return value if value in ("all", "unassigned") else project_id_value(value)


def require_project(connection, project_id):
    if connection.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone() is None:
        raise ProjectNotFound()



def utc_now():

    return datetime.now(timezone.utc).isoformat(
        timespec="microseconds"
    )


def validate_title(title):

    if not isinstance(title, str):
        raise ValueError("Invalid conversation title.")

    title = title.strip()

    if not 1 <= len(title) <= 80:
        raise ValueError(
            "Title must contain 1 to 80 characters."
        )

    if any(ord(character) < 32 for character in title):
        raise ValueError("Invalid title characters.")

    return title


class ConversationStore:

    def __init__(self, db_path=DB_PATH):

        self.db_path = Path(db_path)


    @contextmanager
    def database(self):

        self.db_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        with closing(
            sqlite3.connect(
                self.db_path,
                timeout=5,
            )
        ) as connection:

            connection.row_factory = sqlite3.Row

            connection.execute(
                "PRAGMA foreign_keys = ON"
            )

            connection.executescript("""
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    archived INTEGER NOT NULL DEFAULT 0,

                    CHECK (archived IN (0, 1))
                );

                CREATE TABLE IF NOT EXISTS conversation_turns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL,
                    user_text TEXT NOT NULL,
                    assistant_text TEXT NOT NULL,
                    created_at TEXT NOT NULL,

                    FOREIGN KEY (conversation_id)
                        REFERENCES conversations(id)
                );

                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    title_key TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS project_memberships (
                    conversation_id TEXT PRIMARY KEY REFERENCES conversations(id),
                    project_id TEXT NOT NULL REFERENCES projects(id)
                );
                CREATE INDEX IF NOT EXISTS idx_project_memberships
                ON project_memberships(project_id, conversation_id);

                CREATE INDEX IF NOT EXISTS idx_conversation_turns
                ON conversation_turns(conversation_id, id);

                CREATE INDEX IF NOT EXISTS idx_conversations_updated
                ON conversations(archived, updated_at);
            """)

            with connection:
                yield connection


    @staticmethod
    def normalize(row):

        result = dict(row)

        result["archived"] = bool(
            result["archived"]
        )

        return result


    def find(self, connection, conversation_id):

        row = connection.execute("""
            SELECT c.*, m.project_id,
                (
                    SELECT COUNT(*)
                    FROM conversation_turns t
                    WHERE t.conversation_id = c.id
                ) AS turn_count
            FROM conversations c LEFT JOIN project_memberships m ON m.conversation_id = c.id
            WHERE c.id = ?
        """, (conversation_id,)).fetchone()

        if row is None:
            raise ConversationNotFound()

        return self.normalize(row)


    def create(self, title="New chat", project_id=None):

        title = validate_title(title)
        if project_id is not None:
            project_id = project_id_value(project_id)

        conversation_id = str(uuid.uuid4())

        timestamp = utc_now()

        with self.database() as connection:

            connection.execute("""
                INSERT INTO conversations (
                    id,
                    title,
                    created_at,
                    updated_at,
                    archived
                )
                VALUES (?, ?, ?, ?, 0)
            """, (
                conversation_id,
                title,
                timestamp,
                timestamp,
            ))

            if project_id is not None:
                require_project(connection, project_id)
                connection.execute("INSERT INTO project_memberships (conversation_id, project_id) VALUES (?, ?)", (conversation_id, project_id))

            return self.find(
                connection,
                conversation_id,
            )


    def list_conversations(
        self,
        archived=False,
        limit=50,
        offset=0,
        project="all",
    ):

        if not 1 <= limit <= 100:
            raise ValueError("Invalid list limit.")

        if offset < 0:
            raise ValueError("Invalid offset.")
        project = project_scope(project)

        with self.database() as connection:

            rows = connection.execute("""
                SELECT c.*, m.project_id,
                    (
                        SELECT COUNT(*)
                        FROM conversation_turns t
                        WHERE t.conversation_id = c.id
                    ) AS turn_count
                FROM conversations c LEFT JOIN project_memberships m ON m.conversation_id = c.id
                WHERE c.archived = ?
                  AND (? = 'all' OR (? = 'unassigned' AND m.project_id IS NULL) OR m.project_id = ?)
                ORDER BY c.updated_at DESC, c.id DESC
                LIMIT ? OFFSET ?
            """, (
                int(archived),
                project, project, project,
                limit,
                offset,
            )).fetchall()

            return [
                self.normalize(row)
                for row in rows
            ]


    def get(
        self,
        conversation_id,
        limit=50,
        before_id=None,
    ):

        if not 1 <= limit <= 100:
            raise ValueError("Invalid history limit.")

        with self.database() as connection:

            # Read metadata and turns in the same snapshot.

            connection.execute("BEGIN")

            conversation = self.find(
                connection,
                conversation_id,
            )

            rows = connection.execute("""
                SELECT
                    id,
                    conversation_id,
                    user_text,
                    assistant_text,
                    created_at
                FROM conversation_turns
                WHERE conversation_id = ?
                  AND (? IS NULL OR id < ?)
                ORDER BY id DESC
                LIMIT ?
            """, (
                conversation_id,
                before_id,
                before_id,
                limit,
            )).fetchall()

            turns = [
                dict(row)
                for row in reversed(rows)
            ]

            return {
                "conversation": conversation,
                "turns": turns,
            }


    def rename(self, conversation_id, title):

        title = validate_title(title)

        with self.database() as connection:

            cursor = connection.execute("""
                UPDATE conversations
                SET title = ?, updated_at = ?
                WHERE id = ?
            """, (
                title,
                utc_now(),
                conversation_id,
            ))

            if cursor.rowcount != 1:
                raise ConversationNotFound()

            return self.find(
                connection,
                conversation_id,
            )


    def set_archived(
        self,
        conversation_id,
        archived,
    ):

        if type(archived) is not bool:
            raise ValueError("Invalid archive state.")

        with self.database() as connection:

            cursor = connection.execute("""
                UPDATE conversations
                SET archived = ?, updated_at = ?
                WHERE id = ?
            """, (
                int(archived),
                utc_now(),
                conversation_id,
            ))

            if cursor.rowcount != 1:
                raise ConversationNotFound()

            return self.find(
                connection,
                conversation_id,
            )


    def append_turn(
        self,
        conversation_id,
        user_text,
        assistant_text,
        *, expected_project_id=_UNCHECKED_PROJECT,
    ):

        # Internal method for future AI integration.
        # Store only complete user-assistant turns.

        if (
            not isinstance(user_text, str)
            or not user_text.strip()
            or len(user_text) > 2000
        ):
            raise ValueError("Invalid user message.")

        if (
            not isinstance(assistant_text, str)
            or not assistant_text.strip()
            or len(assistant_text) > 200000
        ):
            raise ValueError("Invalid assistant message.")

        timestamp = utc_now()

        with self.database() as connection:

            cursor = connection.execute("""
                UPDATE conversations
                SET updated_at = ?
                WHERE id = ?
                  AND archived = 0
            """, (
                timestamp,
                conversation_id,
            ))

            if cursor.rowcount != 1:

                self.find(
                    connection,
                    conversation_id,
                )

                raise ConversationArchived()

            # UPDATE above holds a SQLite write lock until commit; membership
            # cannot change between this check and saving the turn.
            if expected_project_id is not _UNCHECKED_PROJECT:
                actual = self.find(connection, conversation_id)['project_id']
                if actual != expected_project_id:
                    raise ProjectScopeChanged()

            cursor = connection.execute("""
                INSERT INTO conversation_turns (
                    conversation_id,
                    user_text,
                    assistant_text,
                    created_at
                )
                VALUES (?, ?, ?, ?)
            """, (
                conversation_id,
                user_text,
                assistant_text,
                timestamp,
            ))

            return {
                "id": cursor.lastrowid,
                "conversation_id": conversation_id,
                "created_at": timestamp,
            }