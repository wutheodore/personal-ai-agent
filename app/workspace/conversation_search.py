"""Read-only literal substring search over saved conversation text."""

from app.workspace.conversation_store import project_scope

def search_conversations(store, query, archived=False, limit=50, offset=0, project="all"):
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 100:
        raise ValueError('Invalid search query.')
    if type(archived) is not bool or not 1 <= limit <= 100 or not 0 <= offset <= 100000:
        raise ValueError('Invalid search options.')
    needle = query.strip().casefold()
    project = project_scope(project)
    with store.database() as connection:
        connection.create_function('casefold_text', 1, lambda value: value.casefold() if isinstance(value, str) else '', deterministic=True)
        rows = connection.execute('''
            SELECT c.*, m.project_id, (SELECT COUNT(*) FROM conversation_turns t
                         WHERE t.conversation_id = c.id) AS turn_count
            FROM conversations c LEFT JOIN project_memberships m ON m.conversation_id = c.id
            WHERE c.archived = ?
              AND (? = 'all' OR (? = 'unassigned' AND m.project_id IS NULL) OR m.project_id = ?)
              AND (
                instr(casefold_text(c.title), ?) > 0 OR EXISTS (
                    SELECT 1 FROM conversation_turns t WHERE t.conversation_id = c.id
                    AND (instr(casefold_text(t.user_text), ?) > 0
                         OR instr(casefold_text(t.assistant_text), ?) > 0)
                )
            )
            ORDER BY c.updated_at DESC, c.id DESC
            LIMIT ? OFFSET ?
        ''', (int(archived), project, project, project, needle, needle, needle, limit, offset)).fetchall()
        return [store.normalize(row) for row in rows]
