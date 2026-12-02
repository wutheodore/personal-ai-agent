"""Local project metadata; no changes to conversation context or stored turns."""
import uuid
import sqlite3
from app.workspace.conversation_store import (
    validate_title, utc_now, project_id_value, require_project, ProjectConflict,
)

MAX_PROJECTS = 200


def project_row(connection, project_id):
    require_project(connection, project_id)
    return dict(connection.execute('SELECT id, title, created_at, updated_at FROM projects WHERE id = ?', (project_id,)).fetchone())


def list_projects(store):
    with store.database() as connection:
        return [dict(row) for row in connection.execute('SELECT id, title, created_at, updated_at FROM projects ORDER BY title_key, id')]


def create_project(store, title):
    title = validate_title(title)
    project_id = str(uuid.uuid4())
    with store.database() as connection:
        connection.execute('BEGIN IMMEDIATE')
        if connection.execute('SELECT COUNT(*) FROM projects').fetchone()[0] >= MAX_PROJECTS:
            raise ProjectConflict()
        timestamp = utc_now()
        try:
            connection.execute('INSERT INTO projects VALUES (?, ?, ?, ?, ?)', (project_id, title, title.casefold(), timestamp, timestamp))
        except sqlite3.IntegrityError as error:
            raise ProjectConflict() from error
        return project_row(connection, project_id)


def rename_project(store, project_id, title):
    title = validate_title(title)
    project_id = project_id_value(project_id)
    with store.database() as connection:
        connection.execute('BEGIN IMMEDIATE')
        require_project(connection, project_id)
        try:
            connection.execute('UPDATE projects SET title=?, title_key=?, updated_at=? WHERE id=?', (title, title.casefold(), utc_now(), project_id))
        except sqlite3.IntegrityError as error:
            raise ProjectConflict() from error
        return project_row(connection, project_id)


def move_conversation(store, conversation_id, project_id):
    if project_id is not None:
        project_id = project_id_value(project_id)
    with store.database() as connection:
        connection.execute('BEGIN IMMEDIATE')
        store.find(connection, conversation_id)
        if project_id is None:
            connection.execute('DELETE FROM project_memberships WHERE conversation_id=?', (conversation_id,))
        else:
            require_project(connection, project_id)
            connection.execute('''INSERT INTO project_memberships(conversation_id, project_id) VALUES (?, ?)
                ON CONFLICT(conversation_id) DO UPDATE SET project_id=excluded.project_id''', (conversation_id, project_id))
        return store.find(connection, conversation_id)
