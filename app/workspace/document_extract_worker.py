"""Bounded text extraction in a separate process; never executes document content."""
import io
import json
import sys
from zipfile import ZipFile

MAX_BINARY_BYTES = 5 * 1024 * 1024
MAX_EXTRACTED_CHARS = 100_000
MAX_SECTIONS = 500
MAX_PAGES = 100
MAX_OFFICE_EXPANDED = 40 * 1024 * 1024
MAX_OFFICE_ENTRIES = 2000

class LimitError(Exception): pass


def check_office(data, required):
    from defusedxml.ElementTree import fromstring
    with ZipFile(io.BytesIO(data)) as z:
        entries = z.infolist()
        if len(entries) > MAX_OFFICE_ENTRIES or sum(e.file_size for e in entries) > MAX_OFFICE_EXPANDED:
            raise LimitError()
        names = set()
        for e in entries:
            name = e.filename
            if (name in names or name.startswith(('/', '\\')) or '\\' in name
                    or ':' in name or '..' in name.split('/') or e.flag_bits & 1
                    or 'vbaproject' in name.casefold()):
                raise ValueError('Invalid Office archive.')
            names.add(name)
            if name.lower().endswith(('.xml', '.rels')):
                # No DTDs, entities or external entity resolution.
                fromstring(z.read(e), forbid_dtd=True, forbid_entities=True, forbid_external=True)
        if required not in names or '[Content_Types].xml' not in names:
            raise ValueError('Incorrect Office document type.')


def slide_parts(shapes, depth=0):
    if depth > 20:
        raise LimitError()
    for shape in shapes:
        if shape.has_text_frame:
            yield shape.text
        if shape.has_table:
            for row in shape.table.rows:
                yield ' | '.join(cell.text for cell in row.cells)
        if hasattr(shape, 'shapes'):
            yield from slide_parts(shape.shapes, depth+1)


def sections(extension, data):
    if extension == '.pdf':
        from pypdf import PdfReader
        if not data.startswith(b'%PDF-'):
            raise ValueError('Invalid PDF.')
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ValueError('Encrypted PDF.')
        if len(reader.pages) > MAX_PAGES:
            raise LimitError()
        for i, page in enumerate(reader.pages, 1):
            yield f'PDF page {i}', page.extract_text() or ''
    elif extension == '.docx':
        from docx import Document
        from docx.text.paragraph import Paragraph
        from docx.table import Table
        check_office(data, 'word/document.xml')
        doc = Document(io.BytesIO(data))
        paragraph = table = 0
        for block in doc.iter_inner_content():
            if isinstance(block, Paragraph):
                paragraph += 1
                yield f'Word paragraph {paragraph}', block.text
            elif isinstance(block, Table):
                table += 1
                for i, row in enumerate(block.rows, 1):
                    yield f'Word table {table} row {i}', ' | '.join(c.text for c in row.cells)
    elif extension == '.pptx':
        from pptx import Presentation
        check_office(data, 'ppt/presentation.xml')
        deck = Presentation(io.BytesIO(data))
        if len(deck.slides) > MAX_PAGES:
            raise LimitError()
        for i, slide in enumerate(deck.slides, 1):
            yield f'PowerPoint slide {i}', '\n'.join(slide_parts(slide.shapes))
    else:
        raise ValueError('Unsupported document.')


def extract(extension, data):
    if not data or len(data) > MAX_BINARY_BYTES:
        raise LimitError() if data else ValueError('Empty document.')
    result = []
    total = 0
    for label, text in sections(extension, data):
        text = text.replace('\r\n','\n').replace('\r','\n').strip()
        # Some parsers use form feeds and vertical tabs for line breaks.
        text = text.replace('\v','\n').replace('\f','\n')
        if any(ord(c) < 32 and c not in '\n\t' for c in text):
            raise ValueError('Invalid extracted text.')
        if not text:
            continue
        total += len(text)
        if total > MAX_EXTRACTED_CHARS or len(result) >= MAX_SECTIONS:
            raise LimitError()
        result.append([label, text])
    if not result:
        raise ValueError('No extractable text.')
    return result


def main():
    try:
        result = {'sections': extract(sys.argv[1], sys.stdin.buffer.read(MAX_BINARY_BYTES+1))}
    except LimitError:
        result = {'error': 'limit'}
    except ImportError:
        result = {'error': 'dependency'}
    except Exception:
        result = {'error': 'invalid'}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=True).encode('ascii'))

if __name__ == '__main__':
    main()
