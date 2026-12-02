"""Temporary-database tests, plus optional synthetic live-test files."""
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile
import subprocess

from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
from docx import Document
from pptx import Presentation
from pptx.util import Inches
from fastapi.testclient import TestClient

from app.workspace.conversation_store import ConversationStore
from app.workspace.projects import create_project
from app.workspace import project_documents as d
from app.workspace import document_extraction as e
from app.workspace import document_extract_worker as w


def pdf_bytes(texts=('Atlas PDF first page', 'Cedar-824 voltage 12 V'), encrypted=False):
    writer = PdfWriter()
    for text in texts:
        page = writer.add_blank_page(width=612, height=792)
        if not text:
            continue
        font = DictionaryObject({NameObject('/Type'): NameObject('/Font'), NameObject('/Subtype'): NameObject('/Type1'), NameObject('/BaseFont'): NameObject('/Helvetica')})
        page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'): writer._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(f'BT /F1 12 Tf 72 700 Td ({text}) Tj ET'.encode('ascii'))
        page[NameObject('/Contents')] = writer._add_object(stream)
    if encrypted:
        writer.encrypt('test-password')
    out = io.BytesIO(); writer.write(out); return out.getvalue()


def word_bytes():
    doc = Document()
    doc.add_paragraph('Atlas Word first paragraph')
    doc.add_paragraph('Cedar-825 voltage 24 V')
    table = doc.add_table(rows=1, cols=2)
    table.cell(0,0).text = 'Sensor count'; table.cell(0,1).text = 'Six sensors'
    out = io.BytesIO(); doc.save(out); return out.getvalue()


def ppt_bytes():
    deck = Presentation()
    for text in ['Atlas PowerPoint first slide', 'Cedar-826 voltage 48 V']:
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.shapes.add_textbox(Inches(1), Inches(1), Inches(6), Inches(1)).text = text
    table = slide.shapes.add_table(1,2,Inches(1),Inches(2),Inches(5),Inches(1)).table
    table.cell(0,0).text = 'Sampling'; table.cell(0,1).text = 'Ten seconds'
    out = io.BytesIO(); deck.save(out); return out.getvalue()


def files():
    return {'lecture.pdf': pdf_bytes(), 'notes.docx': word_bytes(), 'slides.pptx': ppt_bytes()}

class ExtractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.samples=files()
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.store=ConversationStore(Path(tmp.name)/'db.sqlite')
        self.a=create_project(self.store,'A')['id']; self.b=create_project(self.store,'B')['id']
    def upload(self,name):
        return d.upload(self.store,self.a,name,self.samples[name])
    def test_pdf_source(self):
        doc=self.upload('lecture.pdf')
        self.assertEqual(doc['byte_count'],len(self.samples['lecture.pdf']))
        self.assertEqual(d.search(self.store,self.a,'Cedar-824')[0]['section'],'PDF page 2')
        self.assertEqual(doc['chunk_count'],2)
    def test_word_source(self):
        self.upload('notes.docx')
        self.assertEqual(d.search(self.store,self.a,'Cedar-825')[0]['section'],'Word paragraph 2')
        self.assertEqual(d.search(self.store,self.a,'Six sensors')[0]['section'],'Word table 1 row 1')
    def test_ppt_source(self):
        self.upload('slides.pptx')
        self.assertEqual(d.search(self.store,self.a,'Cedar-826')[0]['section'],'PowerPoint slide 2')
        self.assertEqual(d.search(self.store,self.a,'Ten seconds')[0]['section'],'PowerPoint slide 2')
    def test_binary_duplicates(self):
        self.upload('lecture.pdf')
        with self.assertRaises(d.DocumentConflict): d.upload(self.store,self.a,'copy.PDF',self.samples['lecture.pdf'])
        d.upload(self.store,self.b,'copy.PDF',self.samples['lecture.pdf'])
    def test_scope_archive_and_reopen(self):
        doc=self.upload('notes.docx')
        self.assertEqual(d.search(self.store,self.b,'Cedar-825'),[])
        with self.assertRaises(d.DocumentNotFound): d.get_document(self.store,self.b,doc['id'])
        d.set_archived(self.store,self.a,doc['id'],True)
        self.assertEqual(d.search(self.store,self.a,'Cedar-825'),[])
        d.set_archived(self.store,self.a,doc['id'],False)
        reopened=ConversationStore(self.store.db_path)
        self.assertEqual(d.search(reopened,self.a,'Cedar-825')[0]['document_id'],doc['id'])
    def test_reject_invalid_and_textless(self):
        for name,data in [('bad.pdf',b'not PDF'),('bad.docx',b'not ZIP'),('bad.pptx',self.samples['notes.docx']),('blank.pdf',pdf_bytes(('',))),('locked.pdf',pdf_bytes(encrypted=True))]:
            with self.subTest(name=name), self.assertRaises(ValueError): d.upload(self.store,self.a,name,data)
        self.assertEqual(d.list_documents(self.store,self.a),[])
    def test_upload_limits(self):
        with self.assertRaises(d.DocumentTooLarge): d.upload(self.store,self.a,'big.pdf',b'x'*(e.MAX_BINARY_BYTES+1))
        with self.assertRaises(d.DocumentTooLarge): d.upload(self.store,self.a,'big.txt',b'x'*100001)
        with patch.object(w,'MAX_PAGES',1),self.assertRaises(w.LimitError): w.extract('.pdf',self.samples['lecture.pdf'])
        with patch.object(w,'MAX_EXTRACTED_CHARS',5),self.assertRaises(w.LimitError): w.extract('.docx',self.samples['notes.docx'])
    def test_office_archive_safety(self):
        for name,content in [('../outside.xml',b'<x/>'),('bad.xml',b'<!DOCTYPE x [<!ENTITY a "data">]><x>&a;</x>'),('word/vbaProject.bin',b'x')]:
            out=io.BytesIO()
            with ZipFile(out,'w') as z:
                z.writestr('[Content_Types].xml','<x/>'); z.writestr('word/document.xml','<x/>'); z.writestr(name,content)
            with self.assertRaises(ValueError): d.upload(self.store,self.a,'bad.docx',out.getvalue())
        with patch.object(w,'MAX_OFFICE_EXPANDED',10),self.assertRaises(w.LimitError): w.extract('.docx',self.samples['notes.docx'])
    def test_timeout_releases_gate(self):
        with patch.object(e.subprocess,'run',side_effect=subprocess.TimeoutExpired('python',30)),self.assertRaises(e.ExtractionUnavailable): self.upload('lecture.pdf')
        self.assertEqual(d.list_documents(self.store,self.a),[])
        self.upload('lecture.pdf')
    def test_busy_and_legacy_text(self):
        self.assertTrue(e._GATE.acquire(blocking=False))
        try:
            with self.assertRaises(e.ExtractionUnavailable): self.upload('lecture.pdf')
            d.upload(self.store,self.a,'legacy.txt',b'Original text')
        finally: e._GATE.release()
        self.assertEqual(d.search(self.store,self.a,'original')[0]['section'],'Text document')
    def test_authenticated_api(self):
        from app.api.server import app
        token='test-'+'x'*59
        h={'Authorization':'Bearer '+token,'Content-Type':'application/octet-stream'}
        client = TestClient(app,base_url='http://127.0.0.1')
        self.addCleanup(client.close)
        path=f'/api/projects/{self.a}/documents'
        with patch.object(app.state,'api_token',token,create=True),patch('app.api.document_routes.store',self.store):
            self.assertEqual(client.post(path+'?filename=lecture.pdf',content=self.samples['lecture.pdf']).status_code,401)
            for name,data in self.samples.items():
                r=client.post(path+'?filename='+name,headers=h,content=data)
                self.assertEqual(r.status_code,201,r.text)
            self.assertEqual(client.post(path+'?filename=bad.pdf',headers=h,content=b'bad').status_code,422)
            self.assertEqual(client.post(path+'?filename=bad.exe',headers=h,content=b'x').status_code,415)
            self.assertEqual(client.post(path+'?filename=big.pdf',headers=h,content=b'x'*(e.MAX_BINARY_BYTES+1)).status_code,413)
            r=client.post(path+'/search',headers={'Authorization':'Bearer '+token},json={'query':'Cedar-824'})
            self.assertEqual(r.json()['items'][0]['section'],'PDF page 2')

if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--fixtures':
        folder=Path(sys.argv[2]); folder.mkdir(parents=True,exist_ok=True)
        for name,data in files().items():
            path=folder/name
            # Refuse to overwrite existing files.
            with path.open('xb') as f: f.write(data)
            print(path)
    else: unittest.main(verbosity=2)
