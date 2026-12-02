import sqlite3
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
from contextlib import closing
from app.workspace.conversation_store import ConversationStore, ProjectConflict, ProjectNotFound, ConversationNotFound
from app.workspace.projects import create_project, list_projects, rename_project, move_conversation
from app.workspace.conversation_search import search_conversations
try:
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None

class ProjectsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = ConversationStore(Path(self.tmp.name)/'test.db')
        self.old = self.store.create('Existing chat')['id']
        self.store.append_turn(self.old, 'private weather project', 'Saved response')
        self.a = create_project(self.store, 'University')['id']
        self.b = create_project(self.store, 'Python')['id']
    def test_list_and_rename(self):
        self.assertEqual([p['title'] for p in list_projects(self.store)], ['Python','University'])
        renamed = rename_project(self.store, self.a, 'AI Development')
        self.assertEqual(renamed['id'], self.a)
        self.assertEqual(renamed['title'], 'AI Development')
    def test_duplicate_names(self):
        with self.assertRaises(ProjectConflict): create_project(self.store, ' university ')
        with self.assertRaises(ProjectConflict): rename_project(self.store, self.b, 'UNIVERSITY')
        self.assertEqual(len(list_projects(self.store)),2)
    def test_invalid_names_and_limit(self):
        for name in ('', ' '*2, 'a'*81, 'bad\nname'):
            with self.assertRaises(ValueError): create_project(self.store,name)
        with patch('app.workspace.projects.MAX_PROJECTS',2):
            with self.assertRaises(ProjectConflict): create_project(self.store,'Third')
    def test_create_in_project(self):
        chat = self.store.create('New project chat',self.a)
        self.assertEqual(chat['project_id'],self.a)
        self.assertEqual(self.store.get(chat['id'])['conversation']['project_id'], self.a)
    def test_invalid_project_rolls_back_create(self):
        before = self.store.list_conversations()
        with self.assertRaises(ProjectNotFound): self.store.create('Not created', str(uuid4()))
        self.assertEqual(self.store.list_conversations(),before)
    def test_move_unassign_preserve_history(self):
        before = self.store.get(self.old)['turns']
        self.assertEqual(move_conversation(self.store,self.old,self.a)['project_id'],self.a)
        self.assertEqual(move_conversation(self.store,self.old,self.b)['project_id'],self.b)
        self.assertIsNone(move_conversation(self.store,self.old,None)['project_id'])
        self.assertEqual(self.store.get(self.old)['turns'],before)
    def test_invalid_move_no_change(self):
        move_conversation(self.store,self.old,self.a)
        with self.assertRaises(ProjectNotFound): move_conversation(self.store,self.old,str(uuid4()))
        with self.assertRaises(ConversationNotFound): move_conversation(self.store,str(uuid4()),self.a)
        with self.assertRaises(ValueError): move_conversation(self.store,self.old,'invalid')
        self.assertEqual(self.store.get(self.old)['conversation']['project_id'],self.a)
    def test_project_list_and_search(self):
        x = self.store.create('weather other', self.a)['id']
        y = self.store.create('weather other', self.b)['id']
        self.assertEqual([c['id'] for c in self.store.list_conversations(project=self.a)],[x])
        self.assertEqual([c['id'] for c in self.store.list_conversations(project='unassigned')],[self.old])
        self.assertEqual([c['id'] for c in search_conversations(self.store,'weather',project=self.b)],[y])
        self.assertEqual([c['id'] for c in search_conversations(self.store,'weather',project='unassigned')],[self.old])
        self.assertEqual(len(search_conversations(self.store,'weather')),3)
    def test_filter_pagination(self):
        for i in range(4): self.store.create(f'Page {i}',self.a)
        self.store.create('Page other',self.b)
        a = self.store.list_conversations(project=self.a,limit=2)
        b = self.store.list_conversations(project=self.a,limit=2,offset=2)
        self.assertEqual(len({c['id'] for c in a+b}),4)
        self.assertEqual(len(search_conversations(self.store,'Page',project=self.a,limit=2,offset=2)),2)
    def test_archive_retains_assignment(self):
        move_conversation(self.store,self.old,self.a)
        self.store.set_archived(self.old,True)
        self.assertEqual(self.store.list_conversations(project=self.a),[])
        self.assertEqual(self.store.list_conversations(project=self.a,archived=True)[0]['project_id'],self.a)
        self.store.set_archived(self.old,False)
        self.assertEqual(self.store.get(self.old)['conversation']['project_id'],self.a)
    def test_reopen(self):
        move_conversation(self.store,self.old,self.a)
        new_store=ConversationStore(self.store.db_path)
        self.assertEqual(new_store.get(self.old)['conversation']['project_id'],self.a)
        self.assertEqual(len(list_projects(new_store)),2)
    def test_old_schema_upgrade(self):
        path=Path(self.tmp.name)/'legacy.db'
        # Original V0.20.1 tables, with no project tables.
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.executescript('''CREATE TABLE conversations (id TEXT PRIMARY KEY,title TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)));
            CREATE TABLE conversation_turns (id INTEGER PRIMARY KEY AUTOINCREMENT,conversation_id TEXT NOT NULL REFERENCES conversations(id),user_text TEXT NOT NULL,assistant_text TEXT NOT NULL,created_at TEXT NOT NULL);
            INSERT INTO conversations VALUES ('old','Old chat','before','before',0);
            INSERT INTO conversation_turns VALUES (1,'old','Old prompt','Old reply','before');''')
        legacy=ConversationStore(path)
        saved=legacy.get('old')
        self.assertIsNone(saved['conversation']['project_id'])
        self.assertEqual(saved['turns'][0]['assistant_text'],'Old reply')
        self.assertEqual(list_projects(legacy),[])
        self.assertEqual(legacy.get('old'),saved)
        with closing(sqlite3.connect(path)) as conn:
            self.assertEqual(conn.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(),[])
    @unittest.skipIf(TestClient is None,'Optional httpx missing; verify live API instead')
    def test_authenticated_api(self):
        from app.api.server import app
        token='test-only-'+'x'*54
        headers={'Authorization':'Bearer '+token}
        client=TestClient(app,base_url='http://127.0.0.1'); self.addCleanup(client.close)
        with patch.object(app.state,'api_token',token,create=True),patch('app.api.conversation_routes.store',self.store):
            for method,path,body in [('GET','/api/projects',None),('POST','/api/projects',{'title':'New'}),('PATCH',f'/api/projects/{self.a}/title',{'title':'New'}),('PATCH',f'/api/conversations/{self.old}/project',{'project_id':self.a})]:
                self.assertEqual(client.request(method,path,json=body).status_code,401)
                self.assertEqual(client.request(method,path,json=body,headers={'Authorization':'Bearer invalid'}).status_code,401)
            response=client.post('/api/projects',headers=headers,json={'title':'Research'})
            self.assertEqual(response.status_code,201,response.text)
            p=response.json()['id']
            self.assertIn('no-store',response.headers['cache-control'])
            self.assertEqual(client.post('/api/projects',headers=headers,json={'title':'research'}).status_code,409)
            self.assertEqual(client.patch(f'/api/projects/{p}/title',headers=headers,json={'title':'Research renamed'}).status_code,200)
            chat=client.post('/api/conversations',headers=headers,json={'title':'New conversation','project_id':p})
            self.assertEqual(chat.status_code,201,chat.text)
            self.assertEqual(chat.json()['project_id'],p)
            move=client.patch(f'/api/conversations/{self.old}/project',headers=headers,json={'project_id':p})
            self.assertEqual(move.status_code,200,move.text)
            self.assertEqual(len(client.get(f'/api/conversations?project={p}',headers=headers).json()['items']),2)
            self.assertEqual(len(client.post('/api/conversations/search',headers=headers,json={'query':'weather','project':p}).json()['items']),1)
            self.assertEqual(client.patch(f'/api/conversations/{self.old}/project',headers=headers,json={'project_id':str(uuid4())}).status_code,404)
            self.assertEqual(client.patch(f'/api/conversations/{self.old}/project',headers=headers,json={}).status_code,422)
            self.assertEqual(client.get('/api/conversations?project=invalid',headers=headers).status_code,422)
            self.assertEqual(client.patch(f'/api/conversations/{self.old}/project',headers=headers,json={'project_id':None}).json()['project_id'],None)
            self.assertEqual(client.get('/api/projects',headers=headers).status_code,200)

if __name__=='__main__': unittest.main(verbosity=2)
