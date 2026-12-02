import json

from contextlib import closing
from zipfile import ZipFile

from app.tools.file_tool import safe_path, is_blocked


TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".py",
    ".csv",
    ".json",
}

DOCUMENT_EXTENSIONS = {
    ".pdf",
    ".docx",
    ".pptx",
}

SUPPORTED_EXTENSIONS = (
    TEXT_EXTENSIONS | DOCUMENT_EXTENSIONS
)

MAX_TEXT_BYTES = 100_000
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
MAX_EXTRACTED_CHARS = 200_000
MAX_PAGES = 150
MAX_SLIDES = 150
MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024


# ==========================================
# OFFICE DOCUMENT VALIDATION
# ==========================================

def check_office_archive(path):

    with ZipFile(path) as archive:

        total_size = sum(
            item.file_size
            for item in archive.infolist()
        )

        if total_size > MAX_UNCOMPRESSED_BYTES:
            raise ValueError(
                "Uncompressed document is too large."
            )


# ==========================================
# PDF LOADER
# ==========================================

def load_pdf(path):

    from pypdf import PdfReader

    reader = PdfReader(str(path))

    if reader.is_encrypted:
        raise ValueError(
            "Encrypted PDFs are not supported."
        )

    if len(reader.pages) > MAX_PAGES:
        raise ValueError(
            f"PDF exceeds {MAX_PAGES} pages."
        )

    sections = []

    for number, page in enumerate(
        reader.pages,
        start=1,
    ):

        text = page.extract_text() or ""
        text = text.strip()

        if text:

            sections.append(
                (f"PDF page {number}", text)
            )

        else:

            print(
                f"Warning: No extractable text "
                f"on page {number} of {path.name}"
            )

    return sections


# ==========================================
# MICROSOFT WORD LOADER
# ==========================================

def load_word(path):

    from docx import Document
    from docx.text.paragraph import Paragraph
    from docx.table import Table

    check_office_archive(path)

    document = Document(str(path))

    parts = []

    for block in document.iter_inner_content():

        if isinstance(block, Paragraph):

            text = block.text.strip()

            if text:
                parts.append(text)

        elif isinstance(block, Table):

            for row in block.rows:

                cells = [
                    cell.text.strip()
                    for cell in row.cells
                ]

                parts.append(
                    " | ".join(cells)
                )

    content = "\n".join(parts)

    if not content.strip():
        return []

    return [
        ("Word document body", content)
    ]


# ==========================================
# POWERPOINT LOADER
# ==========================================

def extract_slide_shapes(shapes):

    parts = []

    for shape in shapes:

        if shape.has_text_frame:

            text = shape.text.strip()

            if text:
                parts.append(text)

        if shape.has_table:

            for row in shape.table.rows:

                cells = [
                    cell.text.strip()
                    for cell in row.cells
                ]

                parts.append(
                    " | ".join(cells)
                )

        # Handle grouped shapes
        if hasattr(shape, "shapes"):

            parts.extend(
                extract_slide_shapes(shape.shapes)
            )

    return parts


def load_powerpoint(path):

    from pptx import Presentation

    check_office_archive(path)

    presentation = Presentation(str(path))

    if len(presentation.slides) > MAX_SLIDES:

        raise ValueError(
            f"Presentation exceeds {MAX_SLIDES} slides."
        )

    sections = []

    for number, slide in enumerate(
        presentation.slides,
        start=1,
    ):

        parts = extract_slide_shapes(
            slide.shapes
        )

        content = "\n".join(parts).strip()

        if content:

            sections.append(
                (f"PowerPoint slide {number}", content)
            )

        else:

            print(
                f"Warning: No extractable text "
                f"on slide {number} of {path.name}"
            )

    return sections


# ==========================================
# UNIVERSAL DOCUMENT LOADER
# ==========================================

def load_document(path):

    extension = path.suffix.lower()

    size = path.stat().st_size

    if extension in TEXT_EXTENSIONS:

        if size > MAX_TEXT_BYTES:
            raise ValueError(
                "Text file exceeds size limit."
            )

        sections = [
            (
                "Text document",
                path.read_text(encoding="utf-8-sig"),
            )
        ]

    elif extension in DOCUMENT_EXTENSIONS:

        if size > MAX_DOCUMENT_BYTES:
            raise ValueError(
                "Document exceeds 20 MB limit."
            )

        if extension == ".pdf":
            sections = load_pdf(path)

        elif extension == ".docx":
            sections = load_word(path)

        else:
            sections = load_powerpoint(path)

    else:

        raise ValueError(
            f"Unsupported file extension: {extension}"
        )

    sections = [
        (label, text.strip())
        for label, text in sections
        if text.strip()
    ]

    total_chars = sum(
        len(text)
        for label, text in sections
    )

    if total_chars > MAX_EXTRACTED_CHARS:

        raise ValueError(
            "Extracted text exceeds character limit."
        )

    return sections


# ==========================================
# DOCUMENT INDEXING
# ==========================================

def index_documents(
    kb,
    project_root,
    max_chunks=300,
    batch_size=16,
):

    folder = safe_path("knowledge_base")

    pending = []
    document_count = 0

    for candidate in sorted(folder.iterdir()):

        if is_blocked(candidate.name):
            continue

        if candidate.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue

        relative = candidate.relative_to(
            project_root
        )

        try:

            file_path = safe_path(str(relative))

            if not file_path.is_file():
                continue

            sections = load_document(file_path)

        except PermissionError as error:

            print(f"Skipped {relative}: {error}")
            continue

        except Exception as error:

            raise RuntimeError(
                f"Could not process {relative}: {error}. "
                "Previous index retained."
            ) from error

        if not sections:

            print(
                f"Skipped {relative}: "
                "No extractable text."
            )

            continue

        chunk_number = 0

        for label, text in sections:

            chunks = kb.chunk_text(text)

            for chunk in chunks:

                chunk_number += 1

                content = (
                    f"[{label}]\n{chunk}"
                )

                pending.append(
                    (
                        relative.as_posix(),
                        chunk_number,
                        content,
                    )
                )

                if len(pending) > max_chunks:

                    raise RuntimeError(
                        "Knowledge base exceeds chunk limit. "
                        "Previous index retained."
                    )

        if chunk_number:

            document_count += 1

            print(
                f"Processing: {relative} "
                f"({chunk_number} chunks)"
            )

    if not pending:

        return (
            "No readable documents found. "
            "Previous index retained."
        )

    records = []

    for start in range(
        0,
        len(pending),
        batch_size,
    ):

        batch = pending[
            start:start + batch_size
        ]

        vectors = kb.embedder.embed(
            [item[2] for item in batch]
        )

        if len(vectors) != len(batch):

            raise RuntimeError(
                "Embedding count mismatch."
            )

        for item, vector in zip(batch, vectors):

            source, number, content = item

            records.append(
                (
                    source,
                    number,
                    content,
                    json.dumps(vector),
                    kb.embedder.model,
                )
            )

        print(
            f"Embedded {len(records)}/{len(pending)} chunks"
        )

    # Replace the database index only after
    # document extraction and embeddings succeed.

    with closing(kb.connect()) as conn:

        with conn:

            conn.execute(
                "DELETE FROM chunks"
            )

            conn.executemany(
                """
                INSERT INTO chunks (
                    source,
                    chunk_number,
                    content,
                    embedding,
                    model
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                records,
            )

    return (
        "Index completed successfully.\n"
        f"Documents: {document_count}\n"
        f"Total chunks: {len(records)}"
    )