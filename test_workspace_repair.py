import hashlib
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.workspace import file_explorer, approved_save
from app.workspace.test_repair import summarize, suggest_repair
from app.workspace.file_inspection import PreviewChanged
from app.workspace.code_suggestion import InvalidSuggestion
from app.tools.command_runner import CommandRunner
from app.api.server import app

SOURCE = '''import unittest

def add(a,b): return a-b

class T(unittest.TestCase):
    def test_add(self): self.assertEqual(add(10,20),30)
    def test_zero(self): self.assertEqual(add(0,0),0)

if __name__ == '__main__': unittest.main(verbosity=2)
'''
FIX = SOURCE.replace('a-b','a+b')

class RepairTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)/'coding_workspace'; root.mkdir(); self.root=root
        self.file=root/'test_calc.py'; self.file.write_bytes(SOURCE.encode())
        p=patch.object(file_explorer,'ROOT',root); p.start(); self.addCleanup(p.stop)
        p=patch('app.tools.command_runner.safe_path',lambda _:root); p.start(); self.addCleanup(p.stop)
        self.runner=CommandRunner(object(),object())
        self.preview=file_explorer.preview_file('test_calc.py')
        self.digest=hashlib.sha256(self.preview['content'].encode()).hexdigest()
        self.body={'path':'test_calc.py','expected_preview_sha256':self.digest,'modified_at':self.preview['file']['modified_at']}
        class Service:
            def __init__(self,runner): self.agent=type('Agent',(),{'runner':runner})()
            async def submit(self,fn,*args): return fn(*args)
            def state(self): return {'pending_execution':self.agent.runner.pending,'pending_edit':None,'task':None,'workflow':None}
        p=patch.object(app.state,'service',Service(self.runner),create=True); p.start(); self.addCleanup(p.stop)
        p=patch.object(app.state,'api_token','y'*64,create=True); p.start(); self.addCleanup(p.stop)
        self.client=TestClient(app,base_url='http://127.0.0.1'); self.addCleanup(self.client.close)
        self.headers={'Authorization':'Bearer '+'y'*64}
    def post(self,path,body): return self.client.post('/api/explorer/'+path,json=body,headers=self.headers)
    def run_test(self,purpose='test'):
        response=self.post('run/propose',{**self.body,'purpose':purpose}); self.assertEqual(response.status_code,200,response.text)
        proposal=response.json(); self.assertIsNone(self.runner.last_result)
        response=self.post('run/approve',{'id':proposal['id'],'expected_sha256':proposal['sha256'],'confirmed':True})
        self.assertEqual(response.status_code,200,response.text); return response.json()
    def request(self,result,**changes):return {**self.body,'execution_id':result['id'],'draft':SOURCE,**changes}
    def repair(self,result,generate=lambda _:FIX,**changes):
        b=self.request(result,**changes)
        return suggest_repair(self.runner.last_result,b['execution_id'],b['path'],b['expected_preview_sha256'],b['modified_at'],b['draft'],generate=generate)
    def test_real_test_and_read_only_repair(self):
        result=self.run_test(); self.assertEqual(result['status'],'failed'); self.assertEqual(result['test_summary']['total'],2); self.assertEqual(result['test_summary']['failed'],1)
        seen=[]; ans=self.repair(result,lambda m:(seen.extend(m),FIX)[1]); self.assertEqual(ans['suggestion'],FIX); self.assertIn('AssertionError',seen[-1]['content']); self.assertEqual(self.file.read_bytes(),SOURCE.encode())
        self.assertIsNone(self.runner.pending)
    def test_auth_and_confirmation(self):
        self.assertEqual(self.client.post('/api/explorer/tests/repair',json=self.request({'id':'0'*32})).status_code,401)
        p=self.post('run/propose',{**self.body,'purpose':'test'}).json(); self.assertIsNone(self.runner.last_result)
        self.assertEqual(self.post('run/approve',{'id':p['id'],'expected_sha256':p['sha256'],'confirmed':False}).status_code,422)
        self.assertEqual(self.post('run/cancel',{'id':p['id']}).status_code,200); self.assertIsNone(self.runner.last_result)
    def test_wrong_result_or_draft_or_target(self):
        r=self.run_test()
        for changes in ({'execution_id':'0'*32},{'path':'../outside.py'},{'draft':FIX}):
            with self.assertRaises(PreviewChanged):self.repair(r,**changes)
        self.assertEqual(self.post('tests/repair',self.request(r,draft=FIX)).status_code,409)
    def test_stale_and_expired(self):
        r=self.run_test(); self.runner.last_result['test_completed_at']=time.monotonic()-601
        with self.assertRaises(PreviewChanged):self.repair(r)
        self.runner.last_result['test_completed_at']=time.monotonic(); self.file.write_bytes(FIX.encode())
        with self.assertRaises(PreviewChanged):self.repair(r)
    def test_invalid_and_model_failure(self):
        r=self.run_test()
        with self.assertRaises(InvalidSuggestion):self.repair(r,lambda _:'def broken(')
        with self.assertRaises(ValueError):self.repair(r,lambda _:'#'*65537)
        def fail(_):raise RuntimeError('model down')
        with self.assertRaises(RuntimeError):self.repair(r,fail)
        self.assertEqual(self.file.read_bytes(),SOURCE.encode())
    def test_file_changed_during_generation(self):
        r=self.run_test()
        def change(_):self.file.write_bytes(FIX.encode());return FIX
        with self.assertRaises(PreviewChanged):self.repair(r,change)
    def test_normal_run_not_repairable(self):
        r=self.run_test('python');self.assertNotIn('test_summary',r)
        with self.assertRaises(PreviewChanged):self.repair(r)
    def test_authenticated_repair(self):
        r=self.run_test()
        from app.workspace import test_repair
        with patch.object(test_repair,'suggest_code_change',return_value={'suggestion':FIX}):
            res=self.post('tests/repair',self.request(r)); self.assertEqual(res.status_code,200,res.text);self.assertEqual(res.json()['execution_id'],r['id'])
        self.assertEqual(self.file.read_bytes(),SOURCE.encode())
    def test_summary_unknown_and_skipped(self):
        r={'stderr':'Ran 3 tests in 0.001s\n\nOK (skipped=1)','exit_code':0}
        self.assertEqual(summarize(r)['passed'],2)
        for changed in ({'exit_code':1},{'timed_out':True},{'output_limited':True},{'capture_incomplete':True},{'stderr':'no summary'},{'stderr':'Ran 1 test in 0.001s\nFAILED (failures=2)'}):self.assertIsNone(summarize({**r,**changed}))

if __name__=='__main__': unittest.main(verbosity=2)
