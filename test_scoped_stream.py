import unittest
import tempfile
import threading
import uuid
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import HTTPException
try:
    from fastapi.testclient import TestClient
except (ImportError, RuntimeError):
    TestClient = None
from app.api.conversation_stream import recorded_worker
from app.api.performance import get_recent_measurements, save_measurement
from app.workspace.conversation_store import ConversationStore
from app.api.server import app
from app.api.service import AgentService
from test_scoped_agent import Notes, KB

class Engine:
    def __init__(self):
        self.calls = []
    def stream_chat(self, messages, stop_event=None):
        self.calls.append(messages)
        yield {'type':'delta','text':'12 V'}
        if stop_event.is_set(): return
        yield {'type':'delta','text':' [Source 1]'}
        yield {'type':'done','eval_count':8,'tokens_per_second':40.0,
               'first_chunk_seconds':0.1,'elapsed_seconds':0.3,'done_reason':'stop'}

class Broken:
    def stream_chat(self, messages, stop_event=None):
        yield {'type':'delta','text':'Partial'}
        raise RuntimeError('simulated failure')

class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.db=Path(t.name)/'performance.db'
        self.store=ConversationStore(Path(t.name)/'chats.db')
        self.a=self.store.create('A')['id']; self.b=self.store.create('B')['id']
        self.legacy=SimpleNamespace(memory=Notes(),kb=KB(),auto_enabled=True,
                                    needs_knowledge=lambda q:'document' in q)
        self.engine=Engine(); self.events=[]; self.stop=threading.Event()
    def run_worker(self, message='Hello', scoped=True, engine=None, publish=None):
        return recorded_worker(self.store,self.a,message,publish or self.events.append,
                               self.stop,legacy=self.legacy if scoped else None,
                               engine_factory=engine or (lambda:self.engine),db_path=self.db)
    def rows(self): return get_recent_measurements(db_path=self.db)
    def test_context_and_notes(self):
        self.store.append_turn(self.a,'ONLY_A','ok'); self.store.append_turn(self.b,'ONLY_B','ok')
        result=self.run_worker('PRIVATE_PROMPT')
        context=str(self.engine.calls[0]); self.assertIn('ONLY_A',context); self.assertNotIn('ONLY_B',context)
        self.assertIn('SHARED_NOTE_TEST',context)
        self.assertEqual(result['type'],'result'); self.assertEqual(len(self.store.get(self.a)['turns']),2)
        self.assertEqual(len(self.store.get(self.b)['turns']),1)
        self.assertEqual([e['type'] for e in self.events],['start','delta','delta'])
        row=self.rows()[0]; self.assertEqual(row['operation'],'scoped'); self.assertEqual(row['generated_tokens'],8)
        self.assertNotIn('PRIVATE_PROMPT',str(row)); self.assertNotIn(self.a,str(row))
    def test_plain_stream_preserved(self):
        result=self.run_worker(scoped=False)
        self.assertEqual(self.events[0]['mode'],'conversation'); self.assertNotIn('route',result)
        self.assertEqual(self.rows()[0]['operation'],'conversation')
        self.assertNotIn('SHARED_NOTE_TEST',str(self.engine.calls))
    def test_explicit_calculator(self):
        result=self.run_worker('/calc 25*48'); self.assertIn('1200',result['reply']); self.assertEqual(result['route'],'tool')
        self.assertEqual(self.engine.calls,[]); self.assertEqual(result['metrics'],{})
        row=self.rows()[0]; self.assertEqual((row['kind'],row['operation']),('command','/calc'))
        self.assertIsNone(row['generated_tokens']); self.assertNotIn('25*48',str(row))
    def test_explicit_rag(self):
        result=self.run_worker('/rag What voltage?'); self.assertEqual(result['route'],'rag')
        self.assertIn('test.txt',result['reply']); self.assertIn('Voltage is 12 V.',str(self.engine.calls))
        self.assertIn('progress',[e['type'] for e in self.events])
    def test_auto_rag(self): self.assertEqual(self.run_worker('What does my document say?')['route'],'rag')
    def test_auto_off(self):
        self.legacy.auto_enabled=False; self.assertEqual(self.run_worker('What does my document say?')['route'],'chat')
    def test_cancel_mid_stream(self):
        def publish(e):
            self.events.append(e)
            if e['type']=='delta': self.stop.set()
        self.assertEqual(self.run_worker(publish=publish)['type'],'cancelled')
        self.assertEqual(self.store.get(self.a)['turns'],[]); row=self.rows()[0]
        self.assertEqual(row['outcome'],'cancelled'); self.assertIsNone(row['generated_tokens'])
    def test_cancel_during_retrieval(self):
        def search(*args,**kwargs): self.stop.set(); return []
        self.legacy.kb=SimpleNamespace(search=search)
        self.assertEqual(self.run_worker('/rag question')['type'],'cancelled')
        self.assertEqual(self.engine.calls,[]); self.assertEqual(self.store.get(self.a)['turns'],[])
    def test_failure(self):
        with self.assertRaises(RuntimeError): self.run_worker(engine=Broken)
        self.assertEqual(self.store.get(self.a)['turns'],[]); self.assertEqual(self.rows()[0]['outcome'],'failed')
    def test_archive(self):
        self.store.set_archived(self.a,True)
        with self.assertRaises(HTTPException) as e: self.run_worker()
        self.assertEqual(e.exception.status_code,409); self.assertEqual(self.rows(),[])
    def test_restricted_command(self):
        with self.assertRaises(HTTPException) as e: self.run_worker('/run demo.py')
        self.assertEqual(e.exception.status_code,422); self.assertEqual(self.rows(),[])
    def test_late_stop_after_commit(self):
        original=self.store.append_turn
        def append(*args):
            result=original(*args); self.stop.set(); return result
        self.store.append_turn=append
        self.assertEqual(self.run_worker()['type'],'result'); self.assertEqual(self.rows()[0]['outcome'],'completed')
    def test_monitoring_failure(self):
        with patch('app.api.conversation_stream.save_measurement',side_effect=OSError('test')):
            self.assertEqual(self.run_worker()['type'],'result')
        self.assertEqual(len(self.store.get(self.a)['turns']),1)
    def test_fixed_labels(self):
        save_measurement('stream','secret prompt','completed',1,db_path=self.db)
        self.assertEqual(self.rows()[0]['operation'],'direct')
    @unittest.skipIf(TestClient is None, "Optional httpx missing; use the live API test instead")
    def test_http_auth_and_stream(self):
        service=AgentService(); service.agent=self.legacy; self.addCleanup(service.executor.shutdown)
        token='test-only-'+'x'*54
        endpoint=f'/api/conversations/{self.a}/agent/stream'
        client=TestClient(app,base_url='http://127.0.0.1')
        self.addCleanup(client.close)
        headers={'Authorization':'Bearer '+token,'X-Agent-Operation-ID':str(uuid.uuid4())}
        def record(*args,**kwargs):
            kwargs.update(engine_factory=lambda:self.engine,db_path=self.db)
            return recorded_worker(*args,**kwargs)
        with patch.object(app.state,'api_token',token,create=True), patch.object(app.state,'service',service,create=True), patch('app.api.conversation_routes.store',self.store), patch('app.api.conversation_stream.recorded_worker',side_effect=record):
            self.assertEqual(client.post(endpoint,json={'message':'hello'}).status_code,401)
            self.assertEqual(client.post(endpoint,json={'message':'hello'},headers={**headers,'Authorization':'Bearer invalid'}).status_code,401)
            self.assertEqual(client.post(endpoint,json={'message':'hello'},headers={**headers,'X-Agent-Operation-ID':'bad'}).status_code,422)
            response=client.post(endpoint,json={'message':'hello'},headers=headers)
            self.assertEqual(response.status_code,200,response.text)
            events=[json.loads(line) for line in response.text.splitlines() if line.strip()]
            self.assertEqual(events[0]['mode'],'scoped'); self.assertEqual(events[-1]['type'],'result')
            self.assertEqual(client.post('/api/operations/'+headers['X-Agent-Operation-ID']+'/cancel',headers=headers).status_code,404)
            self.assertEqual(client.post(endpoint,json={'message':'/approve'},headers=headers).status_code,422)
            self.assertEqual(len(self.store.get(self.a)['turns']),1)

if __name__=='__main__': unittest.main(verbosity=2)
