import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from app.workspace.conversation_store import ConversationStore, ProjectNotFound
from app.workspace.projects import create_project
from app.workspace import project_documents as d
try:
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None

class DocumentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ConversationStore(Path(tmp.name)/'db.sqlite')
        self.a = create_project(self.store,'University')['id']
        self.b = create_project(self.store,'Personal')['id']
    def upload(self, text=b'Orion uses 12 V.', filename='notes.txt', project=None):
        return d.upload(self.store, project or self.a, filename, text)
    def test_upload_and_read(self):
        doc = self.upload()
        self.assertEqual(doc['project_id'],self.a)
        self.assertEqual(doc['filename'],'notes.txt')
        self.assertEqual(d.get_document(self.store,self.a,doc['id'])['chunks'][0]['content'],'Orion uses 12 V.')
        self.assertNotIn('content',d.list_documents(self.store,self.a)[0])
    def test_scope(self):
        doc = self.upload()
        self.assertEqual(d.list_documents(self.store,self.b),[])
        self.assertEqual(d.search(self.store,self.b,'Orion'),[])
        for action in (lambda: d.get_document(self.store,self.b,doc['id']),lambda: d.set_archived(self.store,self.b,doc['id'],True)):
            with self.assertRaises(d.DocumentNotFound): action()
    def test_unknown_project(self):
        with self.assertRaises(ProjectNotFound): self.upload(project=str(uuid4()))
    def test_duplicate(self):
        self.upload()
        with self.assertRaises(d.DocumentConflict): self.upload(filename='other.txt')
        self.assertEqual(len(d.list_documents(self.store,self.a)),1)
        self.upload(project=self.b)
    def test_limits(self):
        with self.assertRaises(d.DocumentTooLarge): self.upload(b'x'*(d.MAX_UPLOAD_BYTES+1))
        self.upload()
        with patch.object(d,'MAX_PROJECT_DOCUMENTS',1):
            with self.assertRaises(d.DocumentConflict): self.upload(b'New content')
        with patch.object(d,'MAX_TOTAL_DOCUMENTS',1):
            with self.assertRaises(d.DocumentConflict): self.upload(b'New content',project=self.b)
    def test_invalid_upload(self):
        for name in ('../notes.txt','C:\\notes.txt','bad\nname.txt'):
            with self.assertRaises(ValueError): self.upload(filename=name)
        with self.assertRaises(d.UnsupportedDocument): self.upload(filename='notes.exe')
        for text in (b'',b'   ',b'\xff',b'hello\x00'):
            with self.assertRaises(ValueError): self.upload(text)
        self.assertEqual(d.list_documents(self.store,self.a),[])
    def test_unicode_literal_search(self):
        self.upload('Straße 随机森林 100%_literal'.encode(),filename='学习.md')
        for q in ('STRASSE','随机森林','%_literal'):
            self.assertEqual(len(d.search(self.store,self.a,q)),1)
        self.assertEqual(d.search(self.store,self.a,'%notfound'),[])
    def test_archive_restore(self):
        doc=self.upload()
        d.set_archived(self.store,self.a,doc['id'],True)
        self.assertEqual(d.search(self.store,self.a,'Orion'),[])
        self.assertEqual(d.list_documents(self.store,self.a),[])
        self.assertEqual(d.list_documents(self.store,self.a,True)[0]['id'],doc['id'])
        self.assertTrue(d.get_document(self.store,self.a,doc['id'])['document']['archived'])
        d.set_archived(self.store,self.a,doc['id'],False)
        self.assertEqual(len(d.search(self.store,self.a,'Orion')),1)
    def test_boundary_and_pagination(self):
        doc=self.upload(('x'*990+'boundary phrase'+'z'*1500).encode())
        result=d.search(self.store,self.a,'boundary phrase')
        self.assertTrue(result)
        first=d.get_document(self.store,self.a,doc['id'],1)['chunks']
        second=d.get_document(self.store,self.a,doc['id'],1,1)['chunks']
        self.assertEqual(first[0]['chunk_number'],1)
        self.assertEqual(second[0]['chunk_number'],2)
        self.assertLessEqual(len(first[0]['content']),1000)
    def test_legacy_and_reopen(self):
        chat=self.store.create('Legacy chat',self.a)
        self.store.append_turn(chat['id'],'Question','Answer')
        before=self.store.get(chat['id'])
        doc=self.upload()
        reopened=ConversationStore(self.store.db_path)
        self.assertEqual(reopened.get(chat['id']),before)
        self.assertEqual(d.get_document(reopened,self.a,doc['id'])['document'],doc)
        with reopened.database() as conn:
            self.assertEqual(conn.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(),[])
    @unittest.skipIf(TestClient is None,'Optional httpx unavailable; use live tests')
    def test_authenticated_api(self):
        from app.api.server import app
        token='test-'+'x'*59
        h={'Authorization':'Bearer '+token,'Content-Type':'application/octet-stream'}
        client=TestClient(app,base_url='http://127.0.0.1')
        self.addCleanup(client.close)
        path=f'/api/projects/{self.a}/documents'
        with patch.object(app.state,'api_token',token,create=True),patch('app.api.document_routes.store',self.store):
            self.assertEqual(client.get(path).status_code,401)
            self.assertEqual(client.post(path+'?filename=notes.txt',content=b'Hello').status_code,401)
            self.assertEqual(client.get(path,headers={'Authorization':'Bearer invalid'}).status_code,401)
            r=client.post(path+'?filename=notes.txt',headers=h,content=b'Hello Orion')
            self.assertEqual(r.status_code,201,r.text)
            self.assertIn('no-store',r.headers['cache-control'])
            doc=r.json()['id']
            self.assertEqual(client.post(path+'?filename=notes.txt',headers=h,content=b'Hello Orion').status_code,409)
            self.assertEqual(client.post(path+'?filename=big.txt',headers=h,content=b'x'*100001).status_code,413)
            self.assertEqual(client.post(path+'?filename=bad.exe',headers=h,content=b'Hello').status_code,415)
            self.assertEqual(client.post(path+'?filename=bad.txt',headers=h,content=b'\xff').status_code,422)
            self.assertEqual(client.get(path+'/'+doc,headers=h).status_code,200)
            self.assertEqual(client.get(f'/api/projects/{self.b}/documents/{doc}',headers=h).status_code,404)
            auth={'Authorization':'Bearer '+token}
            self.assertEqual(len(client.post(path+'/search',headers=auth,json={'query':'orion'}).json()['items']),1)
            self.assertEqual(client.patch(path+'/'+doc+'/archive',headers=auth,json={'archived':True}).status_code,200)
            self.assertEqual(client.post(path+'/search',headers=auth,json={'query':'orion'}).json()['items'],[])
            self.assertEqual(client.get(path+'?limit=0',headers=auth).status_code,422)
            self.assertEqual(client.get(f'/api/projects/{uuid4()}/documents',headers=auth).status_code,404)

if __name__=='__main__': unittest.main(verbosity=2)
