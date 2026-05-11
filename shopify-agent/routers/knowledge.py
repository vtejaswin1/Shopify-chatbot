"""
Knowledge base router — merchant uploads docs → chunked → embedded → ChromaDB.

POST   /knowledge/upload          → upload PDF / DOCX / TXT
GET    /knowledge/docs            → list uploaded docs
DELETE /knowledge/docs/{doc_id}   → delete doc and its ChromaDB chunks
POST   /knowledge/text            → paste raw text directly
"""

import io
import logging
import re
import uuid
from typing import Annotated

import chromadb
from chromadb.utils import embedding_functions
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import KnowledgeDoc, Merchant
from db.session import get_db
from routers.auth import require_merchant

router = APIRouter(prefix="/knowledge", tags=["knowledge"])
logger = logging.getLogger(__name__)

CHROMA_PATH = "./chroma_db"
EMBEDDING_MODEL = "all-MiniLM-L6-v2"
CHUNK_SIZE = 500       # chars per chunk
CHUNK_OVERLAP = 50     # chars overlap between chunks
MAX_FILE_MB = 10


# ── ChromaDB helpers ──────────────────────────────────────────────────────────

def _chroma_collection(merchant_id: str):
    """Return the per-merchant ChromaDB collection (created if missing)."""
    client = chromadb.PersistentClient(path=CHROMA_PATH)
    ef = embedding_functions.SentenceTransformerEmbeddingFunction(model_name=EMBEDDING_MODEL)
    collection_name = f"m_{merchant_id.replace('-', '')[:40]}"
    return client.get_or_create_collection(
        name=collection_name,
        embedding_function=ef,
        metadata={"hnsw:space": "cosine"},
    )


def _chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Sliding-window character chunker. Prefers splitting on paragraph boundaries."""
    text = re.sub(r"\n{3,}", "\n\n", text.strip())
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        # Try to break at a paragraph/sentence boundary
        if end < len(text):
            for sep in ("\n\n", "\n", ". ", " "):
                pos = text.rfind(sep, start + size // 2, end)
                if pos != -1:
                    end = pos + len(sep)
                    break
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        start = end - overlap
    return chunks


# ── Text extraction ───────────────────────────────────────────────────────────

def _extract_pdf(data: bytes) -> str:
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n\n".join(pages)


def _extract_docx(data: bytes) -> str:
    from docx import Document
    doc = Document(io.BytesIO(data))
    return "\n\n".join(p.text for p in doc.paragraphs if p.text.strip())


def _extract_text(data: bytes, filename: str) -> tuple[str, str]:
    """Returns (text, doc_type)."""
    name = filename.lower()
    if name.endswith(".pdf"):
        return _extract_pdf(data), "pdf"
    if name.endswith(".docx"):
        return _extract_docx(data), "docx"
    # Plain text / markdown
    return data.decode("utf-8", errors="replace"), "txt"


# ── Schemas ───────────────────────────────────────────────────────────────────

class DocOut(BaseModel):
    doc_id: str
    filename: str
    doc_type: str
    chunk_count: int
    file_size: int | None
    uploaded_at: str


class UploadResponse(BaseModel):
    doc_id: str
    filename: str
    chunk_count: int
    message: str


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/upload", response_model=UploadResponse, status_code=201)
async def upload_doc(
    file: Annotated[UploadFile, File(description="PDF, DOCX, or TXT")],
    merchant: Merchant = Depends(require_merchant),
    db: AsyncSession = Depends(get_db),
):
    data = await file.read()
    if len(data) > MAX_FILE_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"File exceeds {MAX_FILE_MB} MB limit.")

    text, doc_type = _extract_text(data, file.filename or "upload.txt")
    if not text.strip():
        raise HTTPException(status_code=422, detail="Could not extract text from file.")

    chunks = _chunk_text(text)
    if not chunks:
        raise HTTPException(status_code=422, detail="Document produced no usable chunks.")

    doc_id = str(uuid.uuid4())
    collection = _chroma_collection(str(merchant.id))

    chunk_ids   = [f"{doc_id}_chunk_{i}" for i in range(len(chunks))]
    metadatas   = [{"doc_id": doc_id, "filename": file.filename, "chunk_index": i} for i in range(len(chunks))]
    collection.add(documents=chunks, ids=chunk_ids, metadatas=metadatas)

    doc = KnowledgeDoc(
        id=uuid.UUID(doc_id),
        merchant_id=merchant.id,
        filename=file.filename or "upload",
        doc_type=doc_type,
        chunk_count=len(chunks),
        file_size=len(data),
    )
    db.add(doc)
    await db.flush()

    logger.info("[Knowledge] Uploaded %s → %d chunks for merchant=%s", file.filename, len(chunks), merchant.id)
    return UploadResponse(
        doc_id=doc_id,
        filename=file.filename or "upload",
        chunk_count=len(chunks),
        message=f"Successfully indexed {len(chunks)} chunks.",
    )


@router.post("/text", response_model=UploadResponse, status_code=201)
async def upload_text(
    title: Annotated[str, Form()],
    content: Annotated[str, Form()],
    merchant: Merchant = Depends(require_merchant),
    db: AsyncSession = Depends(get_db),
):
    """Paste raw text / policy content directly."""
    if not content.strip():
        raise HTTPException(status_code=422, detail="Content cannot be empty.")

    chunks = _chunk_text(content)
    doc_id = str(uuid.uuid4())
    collection = _chroma_collection(str(merchant.id))

    chunk_ids = [f"{doc_id}_chunk_{i}" for i in range(len(chunks))]
    metadatas = [{"doc_id": doc_id, "filename": title, "chunk_index": i} for i in range(len(chunks))]
    collection.add(documents=chunks, ids=chunk_ids, metadatas=metadatas)

    doc = KnowledgeDoc(
        id=uuid.UUID(doc_id),
        merchant_id=merchant.id,
        filename=title,
        doc_type="text",
        chunk_count=len(chunks),
        file_size=len(content.encode()),
    )
    db.add(doc)
    await db.flush()

    logger.info("[Knowledge] Text upload '%s' → %d chunks for merchant=%s", title, len(chunks), merchant.id)
    return UploadResponse(
        doc_id=doc_id,
        filename=title,
        chunk_count=len(chunks),
        message=f"Successfully indexed {len(chunks)} chunks.",
    )


@router.get("/docs", response_model=list[DocOut])
async def list_docs(
    merchant: Merchant = Depends(require_merchant),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(KnowledgeDoc)
        .where(KnowledgeDoc.merchant_id == merchant.id)
        .order_by(KnowledgeDoc.uploaded_at.desc())
    )
    docs = result.scalars().all()
    return [
        DocOut(
            doc_id=str(d.id),
            filename=d.filename,
            doc_type=d.doc_type,
            chunk_count=d.chunk_count,
            file_size=d.file_size,
            uploaded_at=d.uploaded_at.isoformat(),
        )
        for d in docs
    ]


@router.delete("/docs/{doc_id}", status_code=204)
async def delete_doc(
    doc_id: str,
    merchant: Merchant = Depends(require_merchant),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(KnowledgeDoc).where(
            KnowledgeDoc.id == doc_id,
            KnowledgeDoc.merchant_id == merchant.id,
        )
    )
    doc = result.scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found.")

    # Remove chunks from ChromaDB
    try:
        collection = _chroma_collection(str(merchant.id))
        existing = collection.get(where={"doc_id": doc_id})
        if existing["ids"]:
            collection.delete(ids=existing["ids"])
    except Exception as exc:
        logger.warning("[Knowledge] ChromaDB delete error: %s", exc)

    await db.delete(doc)
    logger.info("[Knowledge] Deleted doc=%s for merchant=%s", doc_id, merchant.id)
