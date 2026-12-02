import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.workspace import file_explorer as ex


class ExplorerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'coding_workspace'
        self.root.mkdir()
        p = patch.object(ex, 'ROOT', self.root)
        p.start()
        self.addCleanup(p.stop)
        (self.root/'ml').mkdir()
        (self.root/'ml'/'train.py').write_text('print("hello")\n', encoding='utf-8')
        (self.root/'README.md').write_text('学习 Random Forest', encoding='utf-8')
        (self.root/'image.png').write_bytes(b'fake binary')
        (self.root/'.env').write_text('hidden')
        (self.root/'api_token.txt').write_text('hidden')
        (self.root/'node_modules').mkdir()
        (self.root/'node_modules'/'private.js').write_text('hidden')
        self.outside = self.root.parent/'outside.txt'
        self.outside.write_text('outside')

    def test_listing(self):
        data = ex.list_directory()
        self.assertEqual([i['name'] for i in data['items']], ['ml', 'README.md'])
        self.assertEqual(data['total'], 2)
        self.assertEqual(ex.list_directory('ml')['items'][0]['path'], 'ml/train.py')
        self.assertEqual(ex.list_directory(limit=1, offset=1)['items'][0]['name'], 'README.md')

    def test_preview_and_metadata(self):
        data = ex.preview_file('ml/train.py')
        
        self.assertEqual(
    data['content'].replace('\r\n', '\n'),
    'print("hello")\n'
)
        self.assertFalse(data['truncated'])
        self.assertEqual(ex.preview_file('README.md')['content'], '学习 Random Forest')

    def test_search(self):
        self.assertEqual([i['path'] for i in ex.search_files('TRAIN')['items']], ['ml/train.py'])
        self.assertEqual(ex.search_files('README', 'ml')['items'], [])
        self.assertEqual(ex.search_files('private')['items'], [])

    def test_traversal_and_windows_paths(self):
        for path in ('../outside.txt', 'ml/../../outside.txt', '/etc/passwd', 'C:/Windows/test.txt', 'C:foo.txt', '\\\\server\\share', 'ml\\train.py', 'ml//train.py', 'ml/./train.py', 'ml/train.py:stream', 'CON.txt', 'NUL.txt', 'ml/train.py.', 'ml/train.py ', 'ml/\x00.txt'):
            with self.subTest(path=path), self.assertRaises(PermissionError):
                ex.preview_file(path)

    def test_blocked_and_unsupported(self):
        for path in ('.env', 'api_token.txt', 'node_modules/private.js', 'image.png'):
            with self.assertRaises(PermissionError): ex.preview_file(path)
        with self.assertRaises(FileNotFoundError): ex.preview_file('missing.py')
        with self.assertRaises(ValueError): ex.preview_file('ml')
        with self.assertRaises(ValueError): ex.list_directory('README.md')

    def test_symbolic_links(self):
        try:
            (self.root/'link.txt').symlink_to(self.outside)
            (self.root/'linkdir').symlink_to(self.root.parent, target_is_directory=True)
        except OSError as e:
            self.skipTest(f'Link creation unavailable: {e.__class__.__name__}')
        for path in ('link.txt', 'linkdir/outside.txt'):
            with self.assertRaises(PermissionError): ex.preview_file(path)
        self.assertFalse(any('link' in i['name'] for i in ex.list_directory()['items']))

    def test_hard_links(self):
        try: os.link(self.outside, self.root/'hard.txt')
        except OSError as e: self.skipTest(f'Hard link unavailable: {e.__class__.__name__}')
        with self.assertRaises(PermissionError): ex.preview_file('hard.txt')
        self.assertNotIn('hard.txt', [i['name'] for i in ex.list_directory()['items']])

    def test_root_link(self):
        link = self.root.parent/'other-root'
        try: link.symlink_to(self.root, target_is_directory=True)
        except OSError as e: self.skipTest(f'Link creation unavailable: {e.__class__.__name__}')
        with patch.object(ex,'ROOT',link), self.assertRaises(PermissionError): ex.list_directory()

    def test_bounded_preview(self):
        (self.root/'long.txt').write_text('a'*65535+'学'+'z', encoding='utf-8')
        data = ex.preview_file('long.txt')
        self.assertTrue(data['truncated'])
        self.assertEqual(data['content'], 'a'*65535)
        for content in (b'\xff', b'hello\x00world'):
            (self.root/'invalid.txt').write_bytes(content)
            with self.assertRaises(ValueError): ex.preview_file('invalid.txt')

    def test_scan_limits(self):
        with patch.object(ex,'MAX_SCAN',1):
            with self.assertRaises(OverflowError): ex.list_directory()
            self.assertTrue(ex.search_files('train')['truncated'])
        self.assertTrue(ex.search_files('m',limit=1)['truncated'])

    def test_api(self):
        from app.api.server import app
        client = TestClient(app, base_url='http://127.0.0.1')
        self.addCleanup(client.close)
        token = 'x'*64
        headers = {'Authorization':'Bearer '+token}
        with patch.object(app.state,'api_token',token,create=True):
            self.assertEqual(client.get('/api/explorer/files').status_code,401)
            self.assertEqual(client.get('/api/explorer/files',headers={'Authorization':'Bearer wrong'}).status_code,401)
            self.assertEqual(client.post('/api/explorer/search',json={'query':'train'}).status_code,401)
            res = client.get('/api/explorer/files',headers=headers)
            self.assertEqual(res.status_code,200)
            self.assertEqual(res.headers['cache-control'],'no-store')
            self.assertEqual(res.json()['total'],2)
            res = client.get('/api/explorer/preview',params={'path':'ml/train.py'},headers=headers)
            self.assertEqual(
    res.json()['content'].replace('\r\n', '\n'),
    'print("hello")\n'
)
            self.assertEqual(client.get('/api/explorer/preview',params={'path':'../outside.txt'},headers=headers).status_code,403)
            self.assertEqual(client.get('/api/explorer/preview',params={'path':'missing.py'},headers=headers).status_code,404)
            self.assertEqual(client.post('/api/explorer/search',json={'query':'train'},headers=headers).json()['items'][0]['path'],'ml/train.py')
            self.assertEqual(client.post('/api/explorer/search',json={'query':'train','extra':True},headers=headers).status_code,422)
            self.assertEqual(client.delete('/api/explorer/preview',headers=headers).status_code,405)

if __name__ == '__main__':
    unittest.main(verbosity=2)
