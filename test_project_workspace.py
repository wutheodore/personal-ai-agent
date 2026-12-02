import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import project_workspace_routes as routes
from app.workspace import file_explorer
from app.workspace.conversation_store import ConversationStore
from app.workspace.projects import create_project
from app.workspace.project_workspace import (
    project_inner_path,
    project_prefix,
    workspace_root,
)


class ProjectWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.coding = self.base / 'coding_workspace'
        self.coding.mkdir()
        self.store = ConversationStore(self.base / 'conversations.db')
        self.first = create_project(self.store, 'First project')
        self.second = create_project(self.store, 'Second project')
        self.old_store = routes.store
        self.old_root = routes.workspace_root.__globals__['DEFAULT_CODING_ROOT']
        routes.store = self.store
        routes.workspace_root.__globals__['DEFAULT_CODING_ROOT'] = self.coding
        self.app = FastAPI()
        self.app.include_router(routes.router)
        self.client = TestClient(self.app)

    def tearDown(self):
        routes.store = self.old_store
        routes.workspace_root.__globals__['DEFAULT_CODING_ROOT'] = self.old_root
        self.temp.cleanup()

    def test_projects_get_separate_folders_and_paths(self):
        first_root = workspace_root(self.store, self.first['id'], self.coding)
        second_root = workspace_root(self.store, self.second['id'], self.coding)
        self.assertNotEqual(first_root, second_root)
        (first_root / 'safe.py').write_text('value = 1\n', encoding='utf-8')
        self.assertEqual(file_explorer.list_directory('', workspace_root=first_root)['items'][0]['path'], 'safe.py')
        with self.assertRaises(PermissionError):
            project_inner_path(self.first['id'], project_prefix(self.second['id']) + '/safe.py')

    def test_unknown_project_does_not_create_workspace(self):
        missing = '12345678-1234-4234-8234-123456789012'
        with self.assertRaises(Exception):
            workspace_root(self.store, missing, self.coding)
        self.assertFalse((self.coding / 'projects' / missing).exists())

    def test_project_explorer_routes_stay_inside_selected_folder(self):
        first_root = workspace_root(self.store, self.first['id'], self.coding)
        second_root = workspace_root(self.store, self.second['id'], self.coding)
        (first_root / 'first.py').write_text('first = True\n', encoding='utf-8')
        (second_root / 'second.py').write_text('second = True\n', encoding='utf-8')
        prefix = project_prefix(self.first['id'])
        response = self.client.get('/api/projects/' + self.first['id'] + '/workspace')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['relative_path'], prefix)
        listing = self.client.get('/api/projects/' + self.first['id'] + '/workspace/explorer/files', params={'path': prefix})
        self.assertEqual(listing.status_code, 200)
        self.assertEqual([item['path'] for item in listing.json()['items']], [prefix + '/first.py'])
        preview = self.client.get('/api/projects/' + self.first['id'] + '/workspace/explorer/preview', params={'path': prefix + '/first.py'})
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.json()['content'].replace('\r\n', '\n'), 'first = True\n')
        sibling = self.client.get('/api/projects/' + self.first['id'] + '/workspace/explorer/preview', params={'path': project_prefix(self.second['id']) + '/second.py'})
        self.assertEqual(sibling.status_code, 403)


if __name__ == '__main__':
    unittest.main()
