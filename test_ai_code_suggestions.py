import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.workspace import file_explorer
from app.workspace.code_suggestion import suggest_code_change, InvalidSuggestion
from app.workspace.file_inspection import PreviewChanged


class SuggestionTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)/'coding_workspace'; self.root.mkdir()
        self.path=self.root/'main.py'; self.path.write_text('print("before")\n',encoding='utf-8')
        self.patch=patch.object(file_explorer,'ROOT',self.root); self.patch.start(); self.addCleanup(self.patch.stop)
        self.preview=file_explorer.preview_file('main.py')
        self.digest=hashlib.sha256(self.preview['content'].encode()).hexdigest()

    def call_suggestion(self, generated):
        return suggest_code_change('main.py',self.digest,self.preview['file']['modified_at'],
            self.preview['content'],'print a greeting',generate=lambda _messages: generated)

    def test_valid_suggestion_is_bounded_and_never_mutates_file(self):
        before=self.path.read_bytes()
        result=self.call_suggestion('print("hello")\n')
        self.assertEqual(result['suggestion'],'print("hello")\n')
        self.assertEqual(result['path'],'main.py')
        self.assertEqual(self.path.read_bytes(),before)

    def test_model_failure_is_propagated_without_mutation(self):
        before=self.path.read_bytes()
        def fail(_messages): raise RuntimeError('model offline')
        with self.assertRaises(RuntimeError):
            suggest_code_change('main.py',self.digest,self.preview['file']['modified_at'],self.preview['content'],'change',generate=fail)
        self.assertEqual(self.path.read_bytes(),before)

    def test_malformed_output_is_rejected(self):
        before=self.path.read_bytes()
        with self.assertRaises(InvalidSuggestion): self.call_suggestion('def bad(:\n')
        with self.assertRaises(InvalidSuggestion): self.call_suggestion('```python\nprint(1)\n```')
        self.assertEqual(self.path.read_bytes(),before)

    def test_oversized_output_is_rejected(self):
        before=self.path.read_bytes()
        with self.assertRaises(ValueError): self.call_suggestion('x=1\n'+'#'*65540)
        self.assertEqual(self.path.read_bytes(),before)

    def test_oversized_input_is_rejected_before_model_call(self):
        before=self.path.read_bytes(); called=[]
        with self.assertRaises(ValueError):
            suggest_code_change('main.py',self.digest,self.preview['file']['modified_at'],'#'*10001,'change',generate=lambda _m:called.append(True))
        self.assertFalse(called); self.assertEqual(self.path.read_bytes(),before)

    def test_stale_preview_is_rejected_before_model_call(self):
        self.path.write_text('print("changed")\n',encoding='utf-8')
        called=[]
        with self.assertRaises(PreviewChanged):
            suggest_code_change('main.py',self.digest,self.preview['file']['modified_at'],self.preview['content'],'change',generate=lambda _m:called.append(True))
        self.assertFalse(called)

    def test_authenticated_endpoint_requires_token_and_keeps_file_unchanged(self):
        from app.api.server import app
        from app.api.service import AgentService
        client=TestClient(app,base_url='http://127.0.0.1'); self.addCleanup(client.close)
        token='x'*64
        class Service:
            async def submit(self,fn,*args): return fn(*args)
            def state(self): return {'pending_execution':None,'pending_edit':None,'task':None,'workflow':None}
        old_service=getattr(app.state,'service',None); app.state.service=Service()
        def restore_service():
            if old_service is not None: app.state.service=old_service
            elif hasattr(app.state,'service'): delattr(app.state,'service')
        self.addCleanup(restore_service)
        headers={'Authorization':'Bearer '+token}
        payload={'path':'main.py','expected_preview_sha256':self.digest,'modified_at':self.preview['file']['modified_at'],'draft':self.preview['content'],'instruction':'print hello'}
        before=self.path.read_bytes()
        with patch.object(app.state,'api_token',token,create=True), patch('app.api.file_explorer_routes.suggest_code_change',return_value={'path':'main.py','suggestion':'print("hello")','source_preview_sha256':self.digest,'draft_sha256':hashlib.sha256(self.preview['content'].encode()).hexdigest(),'suggestion_sha256':hashlib.sha256(b'print("hello")').hexdigest(),'input_bytes':len(self.preview['content'].encode()),'suggestion_bytes':len(b'print("hello")')}):
            self.assertEqual(client.post('/api/explorer/suggest',json=payload).status_code,401)
            response=client.post('/api/explorer/suggest',json=payload,headers=headers)
            self.assertEqual(response.status_code,200,response.text)
            with patch('app.api.file_explorer_routes.suggest_code_change',side_effect=InvalidSuggestion('invalid source')):
                self.assertEqual(client.post('/api/explorer/suggest',json=payload,headers=headers).status_code,422)
            self.assertEqual(client.post('/api/explorer/suggest',json={**payload,'extra':True},headers=headers).status_code,422)
        self.assertEqual(self.path.read_bytes(),before)

    def test_api_stale_request_and_model_failure(self):
        from app.api.server import app
        client=TestClient(app,base_url='http://127.0.0.1'); self.addCleanup(client.close)
        token='y'*64
        class Service:
            async def submit(self,fn,*args): return fn(*args)
            def state(self): return {'pending_execution':None,'pending_edit':None,'task':None,'workflow':None}
        old_service=getattr(app.state,'service',None); app.state.service=Service()
        def restore_service():
            if old_service is not None: app.state.service=old_service
            elif hasattr(app.state,'service'): delattr(app.state,'service')
        self.addCleanup(restore_service)
        headers={'Authorization':'Bearer '+token}
        payload={'path':'main.py','expected_preview_sha256':self.digest,'modified_at':self.preview['file']['modified_at'],'draft':self.preview['content'],'instruction':'print hello'}
        with patch.object(app.state,'api_token',token,create=True):
            self.path.write_text('print("later")\n',encoding='utf-8')
            self.assertEqual(client.post('/api/explorer/suggest',json=payload,headers=headers).status_code,409)
            self.path.write_text(self.preview['content'],encoding='utf-8')
            refreshed=file_explorer.preview_file('main.py')
            payload.update(expected_preview_sha256=hashlib.sha256(refreshed['content'].encode()).hexdigest(),modified_at=refreshed['file']['modified_at'])
            with patch('app.api.file_explorer_routes.suggest_code_change',side_effect=__import__('app.workspace.conversation_chat',fromlist=['ConversationInferenceError']).ConversationInferenceError()):
                self.assertEqual(client.post('/api/explorer/suggest',json=payload,headers=headers).status_code,502)


if __name__=='__main__': unittest.main(verbosity=2)
