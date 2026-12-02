"""Project RAG unit and authenticated API tests; no real model calls."""
import json
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app.api.server import app
from app.api.service import AgentService
from app.api.conversation_stream import recorded_worker
from app.workspace.conversation_store import ConversationStore, ProjectScopeChanged
from app.workspace.projects import create_project, move_conversation
from app.workspace.project_documents import upload, set_archived
from app.workspace.project_rag import retrieve, NO_MATCH, NO_PROJECT
from app.workspace.scoped_agent import scoped_chat, restricted_agent
from test_document_extraction import files
from test_scoped_agent import Engine as NonStreamEngine, Notes, KB
from test_scoped_stream import Engine as StreamEngine

class NoGlobal:
    def search(self,*args,**kwargs):
        raise AssertionError('Global RAG accessed')

class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.db=Path(tmp.name)/'perf.db'; self.store=ConversationStore(Path(tmp.name)/'test.db')
        self.a=create_project(self.store,'A')['id']; self.b=create_project(self.store,'B')['id']
        self.ca=self.store.create('A chat',project_id=self.a)['id']; self.cb=self.store.create('B chat',project_id=self.b)['id']; self.cu=self.store.create('unassigned')['id']
        self.da=upload(self.store,self.a,'A.txt',b'Cedar-824 voltage 12 V. Atlas module.')
        self.dbdoc=upload(self.store,self.b,'B.txt',b'Cedar-824 voltage 99 V. PRIVATE_B_123.'); self.engine=NonStreamEngine(); self.stream=StreamEngine(); self.events=[]; self.stop=threading.Event()
        self.legacy=SimpleNamespace(memory=Notes(),kb=NoGlobal(),auto_enabled=True,needs_knowledge=self.no_global)
    def no_global(self,*a,**kw): raise AssertionError('Global knowledge detection called')
    def factory(self):
        agent=restricted_agent(); agent.engine=self.engine; return agent
    def ask(self,msg,chat=None,auto=True,kb=None,needs=None):
        return scoped_chat(self.store,chat or self.ca,msg,memory=Notes(),kb=kb or NoGlobal(),needs_knowledge=needs or self.no_global,auto_enabled=auto,agent_factory=self.factory)
    def run_stream(self,msg,chat=None,publish=None):
        return recorded_worker(self.store,chat or self.ca,msg,publish or self.events.append,self.stop,legacy=self.legacy,engine_factory=lambda:self.stream,db_path=self.db)
    def test_project_rag_isolation(self):
        r=self.ask('/rag What voltage does Cedar-824 use?'); self.assertEqual(r['route'],'project_rag'); self.assertIn('A.txt',r['reply']); self.assertNotIn('B.txt',r['reply']); ctx=str(self.engine.calls[0][0]); self.assertIn('12 V',ctx); self.assertNotIn('99 V',ctx); self.assertNotIn('PRIVATE_B_123',ctx); self.assertIsNone(self.engine.calls[0][1]); self.assertEqual(self.store.get(self.ca)['turns'][0]['assistant_text'],r['reply'])
    def test_second_project_retrieval(self):
        r=self.ask('/projectrag Cedar-824 voltage',self.cb); self.assertIn('B.txt',r['reply']); self.assertNotIn('A.txt',r['reply']); self.assertIn('99 V',str(self.engine.calls)); self.assertNotIn('12 V',str(self.engine.calls))
    def test_no_match_without_fallback(self):
        r=self.ask('/projectrag Cedar-999 voltage'); self.assertEqual(r['reply'],NO_MATCH); self.assertEqual(self.engine.calls,[])
    def test_archive_and_restore(self):
        set_archived(self.store,self.a,self.da['id'],True); self.assertEqual(self.ask('/rag Cedar-824')['reply'],NO_MATCH)
        set_archived(self.store,self.a,self.da['id'],False); self.assertIn('A.txt',self.ask('/rag Cedar-824')['reply'])
    def test_unassigned(self):
        self.assertEqual(self.ask('/projectrag Cedar-824',self.cu)['reply'],NO_PROJECT); self.assertEqual(self.engine.calls,[])
        r=self.ask('/rag voltage',self.cu,kb=KB(),needs=lambda q:True); self.assertEqual(r['route'],'rag'); self.assertIn('test.txt',r['reply'])
    def test_auto_and_off(self):
        self.assertEqual(self.ask('What voltage does Cedar-824 use?')['route'],'project_rag'); self.assertEqual(self.ask('What do my documents say about voltage?')['route'],'project_rag'); self.assertEqual(self.ask('What voltage does Cedar-824 use?',auto=False)['route'],'chat'); self.assertEqual(self.ask('/projectrag Cedar-824',auto=False)['route'],'project_rag')
    def test_old_history_and_notes_excluded(self):
        self.store.append_turn(self.ca,'Prior project','OLD_PROJECT_PRIVATE'); move_conversation(self.store,self.ca,self.b); self.ask('/projectrag Cedar-824'); ctx=str(self.engine.calls); self.assertNotIn('OLD_PROJECT_PRIVATE',ctx); self.assertNotIn('SHARED_NOTE_TEST',ctx); self.assertIn('99 V',ctx)
    def test_binary_citations(self):
        for name,data in files().items(): upload(self.store,self.a,name,data)
        for identifier,filename,section in [('Cedar-825','notes.docx','Word paragraph 2'),('Cedar-826','slides.pptx','PowerPoint slide 2'),('Cedar-824','lecture.pdf','PDF page 2')]:
            reply=self.ask('/projectrag '+identifier)['reply']; self.assertIn(filename,reply); self.assertIn(section,reply)
    def test_ranking_and_limit(self):
        for i in range(5): upload(self.store,self.a,f'test{i}.txt',f'Voltage sensor {i} testing'.encode())
        rows=retrieve(self.store,self.a,'voltage sensor'); self.assertEqual(len(rows),3); self.assertTrue(all('sensor' in r['content'] for r in rows)); self.assertEqual(retrieve(self.store,self.a,'CEDAR-999 voltage'),[])
    def test_stream_sources_and_commit(self):
        r=self.run_stream('/projectrag Cedar-824 voltage'); self.assertEqual(r['type'],'result'); self.assertEqual(r['route'],'project_rag'); self.assertIn('A.txt',r['reply']); self.assertNotIn('B.txt',str(self.stream.calls)); self.assertIn('Retrieving project documents.',str(self.events)); self.assertIn('Retrieved project sources:', ''.join(e.get('text','') for e in self.events)); self.assertEqual(self.store.get(self.ca)['turns'][0]['assistant_text'],r['reply'])
    def test_stream_cancel(self):
        def publish(event):
            if event['type']=='delta': self.stop.set()
        self.assertEqual(self.run_stream('/projectrag Cedar-824',publish=publish)['type'],'cancelled'); self.assertEqual(self.store.get(self.ca)['turns'],[])
    def test_cancel_retrieval(self):
        def publish(event):
            if event['type']=='progress': self.stop.set()
        self.assertEqual(self.run_stream('/projectrag Cedar-824',publish=publish)['type'],'cancelled'); self.assertEqual(self.stream.calls,[]); self.assertEqual(self.store.get(self.ca)['turns'],[])
    def test_move_during_stream(self):
        def publish(event):
            if event['type']=='delta': move_conversation(self.store,self.ca,self.b)
        with self.assertRaises(HTTPException) as ctx: self.run_stream('/projectrag Cedar-824',publish=publish)
        self.assertEqual(ctx.exception.status_code,409); self.assertEqual(self.store.get(self.ca)['turns'],[])
    def test_move_during_nonstream(self):
        def chat(messages):
            move_conversation(self.store,self.ca,self.b); return '12 V'
        self.engine.chat=chat
        with self.assertRaises(ProjectScopeChanged): self.ask('/rag Cedar-824')
        self.assertEqual(self.store.get(self.ca)['turns'],[])
    def test_auth_and_http_stream(self):
        service=AgentService(); service.agent=self.legacy; self.addCleanup(service.executor.shutdown)
        client=TestClient(app,base_url='http://127.0.0.1'); self.addCleanup(client.close)
        token='test-only-'+'x'*54; headers={'Authorization':'Bearer '+token,'X-Agent-Operation-ID':str(uuid.uuid4())}
        path=f'/api/conversations/{self.ca}/agent/stream'
        def record(*args,**kwargs):
            kwargs.update(engine_factory=lambda:self.stream,db_path=self.db); return recorded_worker(*args,**kwargs)
        with patch.object(app.state,'api_token',token,create=True),patch.object(app.state,'service',service,create=True),patch('app.api.conversation_routes.store',self.store),patch('app.api.conversation_stream.recorded_worker',side_effect=record),patch('app.workspace.scoped_agent.restricted_agent',self.factory):
            self.assertEqual(client.post(path,json={'message':'/projectrag Cedar-824'}).status_code,401)
            r=client.post(path,json={'message':'/projectrag Cedar-824'},headers=headers); self.assertEqual(r.status_code,200,r.text)
            events=[json.loads(line) for line in r.text.splitlines() if line.strip()]; self.assertEqual(events[-1]['route'],'project_rag'); self.assertIn('A.txt',events[-1]['reply'])

if __name__=='__main__': unittest.main(verbosity=2)
