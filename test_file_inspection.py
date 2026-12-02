"""Read-only inspection tests; no Ollama or real workspace required."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from fastapi.testclient import TestClient
from fastapi import HTTPException
from app.workspace import file_explorer as explorer
from app.workspace import file_inspection as inspection
from app.workspace.conversation_chat import ConversationInferenceError


class FileInspectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'coding_workspace'
        self.root.mkdir()
        self.source = 'def divide(a, b):\r\n    return a / b\r\n'
        self.file = self.root / 'demo.py'
        self.file.write_bytes(self.source.encode())
        patcher = patch.object(explorer, 'ROOT', self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.generate = Mock(return_value='Consider zero denominators.')

    def inspect(self, path='demo.py', action='review', expected=None):
        return inspection.inspect_file(path, action, expected, generate=self.generate)

    def test_all_actions_and_source(self):
        for action in inspection.ACTIONS:
            with self.subTest(action=action):
                result = self.inspect(action=action)
                messages = self.generate.call_args.args[0]
                self.assertEqual([m['role'] for m in messages], ['system','user'])
                payload = json.loads(messages[1]['content'].split('source only:\n',1)[1])
                self.assertEqual(payload['source'], self.source)
                self.assertEqual(result['action'], action)
                self.assertEqual(result['path'], 'demo.py')
                self.assertEqual(result['analyzed_bytes'], len(self.source.encode()))
                self.assertFalse(result['partial'])
                self.assertEqual(result['preview_sha256'], hashlib.sha256(self.source.encode()).hexdigest())
                self.assertEqual(self.file.read_bytes(), self.source.encode())
        self.assertEqual(len(list(self.root.iterdir())), 1)

    def test_invalid_action(self):
        with self.assertRaises(ValueError): self.inspect(action='execute')
        self.generate.assert_not_called()

    def test_denied_paths(self):
        for path in ('../outside.py','C:/Windows/test.txt','.env','id_rsa'):
            with self.subTest(path=path), self.assertRaises(PermissionError): self.inspect(path)
        self.generate.assert_not_called()

    def test_missing_and_directory(self):
        with self.assertRaises(FileNotFoundError): self.inspect('missing.py')
        (self.root/'folder').mkdir()
        with self.assertRaises(ValueError): self.inspect('folder')
        self.generate.assert_not_called()

    def test_multibyte_excerpt(self):
        self.file.write_bytes(('x'*3999+'学'+'end').encode())
        result=self.inspect()
        self.assertTrue(result['partial'])
        self.assertEqual(result['analyzed_bytes'],3999)
        payload=json.loads(self.generate.call_args.args[0][1]['content'].split('source only:\n',1)[1])
        self.assertEqual(payload['source'],'x'*3999)

    def test_large_file(self):
        self.file.write_bytes(b'x'*70000)
        result=self.inspect()
        self.assertTrue(result['partial'])
        self.assertEqual(result['analyzed_bytes'],4000)

    def test_empty_and_invalid(self):
        for content in (b' \r\n\t', b'\xff', b'\x00'):
            self.file.write_bytes(content)
            with self.assertRaises(ValueError): self.inspect()
        self.generate.assert_not_called()

    def test_preview_change(self):
        digest=hashlib.sha256(self.source.encode()).hexdigest()
        self.assertEqual(self.inspect(expected=digest)['preview_sha256'],digest)
        self.generate.reset_mock()
        self.file.write_bytes(b'new source')
        with self.assertRaises(inspection.PreviewChanged): self.inspect(expected=digest)
        self.generate.assert_not_called()

    def test_model_failure_propagates(self):
        self.generate.side_effect=ConversationInferenceError('failure')
        with self.assertRaises(ConversationInferenceError): self.inspect()
        self.assertEqual(self.file.read_bytes(),self.source.encode())

    def test_api(self):
        from app.api.server import app
        from app.api import file_explorer_routes as routes
        class Service:
            async def submit(self, fn): return fn()
        client=TestClient(app,base_url='http://127.0.0.1')
        self.addCleanup(client.close)
        token='x'*64; headers={'Authorization':'Bearer '+token}
        body={'path':'demo.py','action':'review'}
        with patch.object(app.state,'api_token',token,create=True), patch.object(app.state,'service',Service(),create=True), patch.object(routes,'inspect_file',side_effect=lambda path,action,expected: self.inspect(path,action,expected)):
            self.assertEqual(client.post('/api/explorer/inspect',json=body).status_code,401)
            self.assertEqual(client.post('/api/explorer/inspect',json=body,headers={'Authorization':'Bearer invalid'}).status_code,401)
            self.generate.assert_not_called()
            res=client.post('/api/explorer/inspect',json=body,headers=headers)
            self.assertEqual(res.status_code,200,res.text)
            self.assertEqual(res.headers['cache-control'],'no-store')
            self.assertEqual(res.json()['reply'],'Consider zero denominators.')
            self.assertEqual(client.post('/api/explorer/inspect',json={**body,'action':'execute'},headers=headers).status_code,422)
            self.assertEqual(client.post('/api/explorer/inspect',json={**body,'source':'override'},headers=headers).status_code,422)
            self.assertEqual(client.post('/api/explorer/inspect',json={**body,'path':'../outside.py'},headers=headers).status_code,403)
            self.assertEqual(client.post('/api/explorer/inspect',json={**body,'path':'missing.py'},headers=headers).status_code,404)
            self.assertEqual(client.post('/api/explorer/inspect',json={**body,'expected_preview_sha256':'0'*64},headers=headers).status_code,409)
            self.generate.side_effect=ConversationInferenceError('private details')
            res=client.post('/api/explorer/inspect',json=body,headers=headers)
            self.assertEqual(res.status_code,502)
            self.assertNotIn('private details',res.text)

    def test_busy_worker(self):
        from app.api.server import app
        from app.api import file_explorer_routes as routes
        class BusyService:
            async def submit(self,fn): raise HTTPException(409,'Busy')
        client=TestClient(app,base_url='http://127.0.0.1')
        self.addCleanup(client.close)
        token='x'*64
        with patch.object(app.state,'api_token',token,create=True), patch.object(app.state,'service',BusyService(),create=True), patch.object(routes,'inspect_file') as call:
            res=client.post('/api/explorer/inspect',json={'path':'demo.py','action':'review'},headers={'Authorization':'Bearer '+token})
            self.assertEqual(res.status_code,409)
            call.assert_not_called()

if __name__=='__main__': unittest.main(verbosity=2)
