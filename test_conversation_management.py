import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app.workspace.conversation_store import ConversationStore, ConversationArchived
from app.workspace.conversation_search import search_conversations
try:
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None

class ManagementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = ConversationStore(Path(self.temp.name) / 'test.db')
        self.a = self.store.create('Weather Random Forest')['id']
        self.b = self.store.create('Python coding')['id']
        self.store.append_turn(self.a, 'Casefold test Straße and 100%_literal', 'A unique answer: NEPTUNE-518')
        self.store.append_turn(self.b, 'A question about rain', 'Use a calculator.')
    def find(self, q, **kw):
        return [item['id'] for item in search_conversations(self.store, q, **kw)]
    def test_title(self):
        self.assertEqual(self.find('random forest'), [self.a])
    def test_user_and_assistant(self):
        self.assertEqual(self.find('rain'), [self.b]); self.assertEqual(self.find('neptune-518'), [self.a])
    def test_unicode_and_literal(self):
        self.assertEqual(self.find('STRASSE'), [self.a]); self.assertEqual(self.find('%_'), [self.a]); self.assertEqual(self.find("' OR 1=1 --"), [])
    def test_archive_filter(self):
        self.store.set_archived(self.a, True)
        self.assertEqual(self.find('random forest'), []); self.assertEqual(self.find('random forest', archived=True), [self.a])
    def test_rename_preserves_history(self):
        before = self.store.get(self.a)['turns']; self.store.rename(self.a, 'Updated title')
        self.assertEqual(self.find('random forest'), []); self.assertEqual(self.find('updated title'), [self.a]); self.assertEqual(self.store.get(self.a)['turns'], before)
    def test_archive_restore_preserves_history(self):
        before = self.store.get(self.a)['turns']; self.store.set_archived(self.a, True)
        with self.assertRaises(ConversationArchived): self.store.append_turn(self.a, 'x', 'y')
        self.store.set_archived(self.a, False); self.assertEqual(self.store.get(self.a)['turns'], before)
    def test_pagination(self):
        for i in range(55): self.store.create(f'Pagination match {i}')
        first = self.find('pagination match', limit=50); second = self.find('pagination match', limit=50, offset=50)
        self.assertEqual((len(first), len(second), len(set(first+second))), (50,5,55))
    def test_invalid_search(self):
        for q in ('', '  ', 'a'*101):
            with self.assertRaises(ValueError): self.find(q)
        for kw in ({'limit':0}, {'offset':-1}):
            with self.assertRaises(ValueError): self.find('rain', **kw)
    def test_metadata_only(self):
        rows = search_conversations(self.store, 'neptune-518')
        self.assertEqual(set(rows[0]), {'id','title','archived','turn_count','created_at','updated_at','project_id'})
        self.assertNotIn('NEPTUNE-518', str(rows))
    @unittest.skipIf(TestClient is None, 'Optional httpx missing; perform live HTTP checks')
    def test_authenticated_routes(self):
        from app.api.server import app
        token = 'test-only-'+'x'*54
        headers = {'Authorization': 'Bearer '+token}
        client = TestClient(app, base_url='http://127.0.0.1'); self.addCleanup(client.close)
        path = '/api/conversations/search'
        with patch.object(app.state, 'api_token', token, create=True), patch('app.api.conversation_routes.store', self.store):
            self.assertEqual(client.post(path, json={'query':'rain'}).status_code,401)
            self.assertEqual(client.post(path, headers={'Authorization':'Bearer invalid'},json={'query':'rain'}).status_code,401)
            response=client.post(path, headers=headers, json={'query':'rain'})
            self.assertEqual(response.status_code,200,response.text); self.assertEqual(response.json()['items'][0]['id'],self.b)
            self.assertIn('no-store', response.headers['cache-control'])
            for invalid in ({'query':''},{'query':'rain','limit':101},{'query':'rain','archived':'true'},{'query':'rain','extra':1}):
                self.assertEqual(client.post(path, headers=headers,json=invalid).status_code,422)
            self.assertEqual(client.patch(f'/api/conversations/{self.a}/title',headers=headers,json={'title':'Renamed'}).status_code,200)
            self.assertEqual(client.patch(f'/api/conversations/{self.a}/archive',headers=headers,json={'archived':True}).status_code,200)
            self.assertEqual(client.post(path,headers=headers,json={'query':'Renamed'}).json()['items'],[])
            self.assertEqual(client.post(path,headers=headers,json={'query':'Renamed','archived':True}).json()['items'][0]['id'],self.a)
            self.assertEqual(client.patch(f'/api/conversations/{self.a}/archive',headers=headers,json={'archived':False}).status_code,200)

if __name__ == '__main__': unittest.main(verbosity=2)
