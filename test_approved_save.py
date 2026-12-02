import codecs
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app.workspace import approved_save as s, file_explorer as e

class SaveTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'coding_workspace'; self.root.mkdir()
        self.backups=self.root.parent/'backups'
        self.addCleanup(patch.stopall)
        patch.object(e,'ROOT',self.root).start(); patch.object(s,'BACKUP_ROOT',self.backups).start()
        self.file=self.root/'demo.py'; self.original=b'print(1)\n'; self.file.write_bytes(self.original)
        self.manager=s.SaveManager()
    def propose(self, path='demo.py', draft='print(2)\n'):
        p=e.preview_file(path)
        return self.manager.propose(path,s.sha(p['content'].encode()),p['file']['modified_at'],draft)
    def apply(self,p,confirmed=True):
        return self.manager.apply(p['id'],p['proposed_sha256'],confirmed)
    def test_proposal_no_write(self):
        p=self.propose(); self.assertEqual(self.file.read_bytes(),self.original); self.assertFalse(self.backups.exists()); self.assertEqual(p['original'],'print(1)\n');self.assertEqual(p['proposed'],'print(2)\n')
    def test_save_snapshot_replay(self):
        p=self.propose(); r=self.apply(p); self.assertEqual(self.file.read_bytes(),b'print(2)\n'); self.assertEqual((self.backups/r['backup_id']/'original.py').read_bytes(),self.original);self.assertEqual(r['sha256'],s.sha(self.file.read_bytes()))
        with self.assertRaises(s.SaveConflict):self.apply(p)
    def test_cancel(self):
        p=self.propose();self.manager.cancel(p['id']);self.manager.cancel(p['id']);self.assertEqual(self.file.read_bytes(),self.original)
        with self.assertRaises(s.SaveConflict):self.apply(p)
    def test_confirmation_hash(self):
        p=self.propose()
        with self.assertRaises(ValueError):self.apply(p,False)
        with self.assertRaises(s.SaveConflict):self.manager.apply(p['id'],'0'*64,True)
        self.assertEqual(self.file.read_bytes(),self.original)
    def test_stale_preview(self):
        v=e.preview_file('demo.py');self.file.write_bytes(b'print(3)\n')
        with self.assertRaises(s.SaveConflict):self.manager.propose('demo.py',s.sha(v['content'].encode()),v['file']['modified_at'],'print(2)\n')
    def test_stale_proposal(self):
        p=self.propose();self.file.write_bytes(b'print(3)\n')
        with self.assertRaises(s.SaveConflict):self.apply(p)
        self.assertEqual(self.file.read_bytes(),b'print(3)\n')
    def test_expiry(self):
        p=self.propose()
        with patch.object(s.time,'monotonic',return_value=s.time.monotonic()+601):
            with self.assertRaises(s.SaveConflict):self.apply(p)
        self.assertEqual(self.file.read_bytes(),self.original)
    def test_crlf_bom(self):
        original=codecs.BOM_UTF8+b'print(1)\r\n';self.file.write_bytes(original)
        p=self.propose();r=self.apply(p);self.assertEqual(self.file.read_bytes(),codecs.BOM_UTF8+b'print(2)\r\n');self.assertEqual((self.backups/r['backup_id']/'original.py').read_bytes(),original)
    def test_validation(self):
        for draft in ('print(1)\n','def bad(\n','x\x00','x'*65537,'# coding: latin-1\nprint(1)\n'):
            with self.subTest(draft=draft[:20]), self.assertRaises(ValueError):self.propose(draft=draft)
        self.file.write_bytes(b'print(1)\r\nprint(2)\n')
        with self.assertRaises(ValueError):self.propose()
    def test_paths_and_links(self):
        (self.root/'notes.txt').write_bytes(b'hello')
        (self.root/'.secret.py').write_bytes(self.original)
        for path in ('../outside.py','C:/Windows/test.py','.secret.py','notes.txt'):
            with self.subTest(path=path),self.assertRaises(PermissionError):
                self.manager.propose(path,'0'*64,'timestamp','print(2)\n')
        with self.assertRaises(FileNotFoundError):self.manager.propose('missing.py','0'*64,'timestamp','print(2)\n')
        import os
        os.link(self.file,self.root/'linked.py')
        with self.assertRaises(PermissionError):self.propose()
    def test_failed_replace(self):
        p=self.propose()
        with patch.object(s.os,'replace',side_effect=OSError('simulated failure')):
            with self.assertRaises(OSError):self.apply(p)
        self.assertEqual(self.file.read_bytes(),self.original);self.assertEqual(list(self.root.glob('.approved-save-*')),[])
    def test_api(self):
        from fastapi.testclient import TestClient
        from app.api.server import app
        from app.api import file_explorer_routes as routes
        class Service:
            blocked=False
            async def submit(self,fn):return fn()
            def state(self):return {'pending_edit':{'id':'legacy'} if self.blocked else None}
        service=Service();token='x'*64;h={'Authorization':'Bearer '+token};v=e.preview_file('demo.py');body={'path':'demo.py','expected_preview_sha256':s.sha(v['content'].encode()),'modified_at':v['file']['modified_at'],'draft':'print(2)\n'}
        with patch.object(app.state,'api_token',token,create=True),patch.object(app.state,'service',service,create=True),patch.object(routes,'save_manager',self.manager):
            client=TestClient(app,base_url='http://127.0.0.1');self.addCleanup(client.close)
            endpoint='/api/explorer/save/'
            self.assertEqual(client.post(endpoint+'propose',json=body).status_code,401)
            service.blocked=True;self.assertEqual(client.post(endpoint+'propose',json=body,headers=h).status_code,409);service.blocked=False
            res=client.post(endpoint+'propose',json=body,headers=h);self.assertEqual(res.status_code,200,res.text);self.assertEqual(res.headers['cache-control'],'no-store');p=res.json()
            approval={'id':p['id'],'expected_proposed_sha256':p['proposed_sha256'],'confirmed':True}
            self.assertEqual(client.post(endpoint+'apply',json=approval).status_code,401)
            self.assertEqual(client.post(endpoint+'apply',json={**approval,'confirmed':1},headers=h).status_code,422)
            self.assertEqual(client.post(endpoint+'apply',json={**approval,'confirmed':False},headers=h).status_code,422)
            service.blocked=True;self.assertEqual(client.post(endpoint+'apply',json=approval,headers=h).status_code,409);service.blocked=False
            self.assertEqual(client.post(endpoint+'apply',json=approval,headers=h).status_code,200)
            self.assertEqual(client.post(endpoint+'apply',json=approval,headers=h).status_code,409)
            self.assertEqual(self.file.read_bytes(),b'print(2)\n')

if __name__=='__main__':unittest.main(verbosity=2)
