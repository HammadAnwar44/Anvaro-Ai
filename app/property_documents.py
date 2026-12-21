"""Agency-scoped, extractive property document retrieval (local prototype).

Admin-only import through CLI. Supports .txt/.md and text-based .pdf.
No embeddings/API keys needed; snippets retain source and page references.
"""

import argparse
import hashlib
import math
import re
from collections import Counter
from pathlib import Path

from app import database

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_TEXT_CHARS = 150_000
CHUNK_WORDS = 115
CHUNK_OVERLAP = 25
STOPWORDS = frozenset("a an and are as at be by can do does for from have how i in is it its of on or our the their there this to what when where which who with would you about property apartment flat house please tell me".split())


def _words(text):
    return [w for w in re.findall(r"[a-z0-9]+", text.casefold()) if len(w) > 1 and w not in STOPWORDS]


def initialize_documents():
    conn = database.get_connection()
    try:
        with conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS property_documents (
                document_id TEXT PRIMARY KEY,
                agency_id TEXT NOT NULL,
                property_id TEXT NOT NULL,
                filename TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(agency_id, property_id, filename)
            )""")
            conn.execute("""CREATE TABLE IF NOT EXISTS property_document_chunks (
                document_id TEXT NOT NULL,
                chunk_index INTEGER NOT NULL,
                page_number INTEGER,
                content TEXT NOT NULL,
                PRIMARY KEY(document_id, chunk_index),
                FOREIGN KEY(document_id) REFERENCES property_documents(document_id) ON DELETE CASCADE
            )""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_docs_scope ON property_documents(agency_id, property_id)")
    finally:
        conn.close()


def read_pages(path):
    path = Path(path)
    if path.suffix.lower() not in {'.pdf', '.txt', '.md'}:
        raise ValueError('Only .pdf, .txt, and .md documents are supported.')
    if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError('File missing or larger than 5 MB.')
    if path.suffix.lower() == '.pdf':
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise RuntimeError('Install pypdf to import PDF documents: pip install pypdf') from exc
        reader = PdfReader(str(path))
        if len(reader.pages) > 100:
            raise ValueError('PDF exceeds 100 pages.')
        pages = [(i + 1, page.extract_text() or '') for i, page in enumerate(reader.pages)]
    else:
        pages = [(None, path.read_text(encoding='utf-8-sig'))]
    if sum(len(text) for _, text in pages) > MAX_TEXT_CHARS:
        raise ValueError('Document text too large.')
    if not any(text.strip() for _, text in pages):
        raise ValueError('No extractable text (scanned PDFs require separate OCR).')
    return pages


def _chunks(pages):
    for page_num, content in pages:
        tokens = content.split()
        step = CHUNK_WORDS - CHUNK_OVERLAP
        for i in range(0, len(tokens), step):
            fragment = ' '.join(tokens[i:i+CHUNK_WORDS])
            if fragment:
                yield page_num, fragment
            if i + CHUNK_WORDS >= len(tokens):
                break


def import_document(agency_id, property_id, path):
    """Local administrator operation; never expose as public file-upload route."""
    if not agency_id or not property_id:
        raise ValueError('Agency and property ID are required.')
    path = Path(path)
    pages = read_pages(path)
    chunks = list(_chunks(pages))
    if not chunks:
        raise ValueError('No searchable words.')
    initialize_documents()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    document_id = hashlib.sha256(f'{agency_id}\0{property_id}\0{path.name}'.encode()).hexdigest()[:32]
    conn = database.get_connection()
    try:
        with conn:
            conn.execute("""INSERT INTO property_documents(document_id,agency_id,property_id,filename,sha256)
                VALUES (?,?,?,?,?) ON CONFLICT(document_id) DO UPDATE SET sha256=excluded.sha256""",
                (document_id, agency_id, property_id, path.name, digest))
            conn.execute('DELETE FROM property_document_chunks WHERE document_id=?', (document_id,))
            conn.executemany('INSERT INTO property_document_chunks(document_id,chunk_index,page_number,content) VALUES (?,?,?,?)',
                             [(document_id, i, p, chunk) for i, (p, chunk) in enumerate(chunks)])
    finally:
        conn.close()
    return {'document_id': document_id, 'property_id': property_id, 'chunks': len(chunks), 'filename': path.name}


def search_documents(agency_id, property_id, question, limit=3):
    """Return ranked, traceable evidence; never search across agencies/properties."""
    terms = _words(question)
    if not terms:
        return []
    initialize_documents()
    conn = database.get_connection()
    try:
        rows = conn.execute('''SELECT d.document_id,d.filename,c.chunk_index,c.page_number,c.content
            FROM property_documents d JOIN property_document_chunks c ON d.document_id=c.document_id
            WHERE d.agency_id=? AND d.property_id=?''', (agency_id, property_id)).fetchall()
    finally:
        conn.close()
    if not rows:
        return []
    docs = [Counter(_words(r['content'])) for r in rows]
    df = Counter(t for d in docs for t in d)
    question_terms = set(terms)
    results = []
    for row, counts in zip(rows, docs):
        overlap = question_terms.intersection(counts)
        if not overlap:
            continue
        score = sum((1 + math.log(counts[t])) * math.log(1 + (len(rows)+1)/(df[t]+1)) for t in overlap)
        results.append((score, row))
    results.sort(key=lambda pair: (-pair[0], pair[1]['filename'], pair[1]['chunk_index']))
    return [{'document_id': row['document_id'], 'filename': row['filename'],
             'page': row['page_number'], 'chunk': row['chunk_index'],
             'excerpt': row['content'][:1000], 'score': round(score, 3)}
            for score, row in results[:max(1, min(limit, 5))]]


def main():
    parser = argparse.ArgumentParser(description='Import fictional property documents (local admin only)')
    parser.add_argument('--agency', required=True)
    parser.add_argument('--property', required=True)
    parser.add_argument('--file', required=True)
    args = parser.parse_args()
    print(import_document(args.agency, args.property, args.file))


if __name__ == '__main__':
    main()
