"""
Unit tests for the knowledge upload text chunker.
"""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from routers.knowledge import _chunk_text


def test_short_text_single_chunk():
    text = "This is a short policy."
    chunks = _chunk_text(text, size=500)
    assert len(chunks) == 1
    assert chunks[0] == text


def test_long_text_multiple_chunks():
    text = "word " * 300  # 1500 chars
    chunks = _chunk_text(text, size=500, overlap=50)
    assert len(chunks) > 1


def test_chunks_not_empty():
    text = "\n\n".join(["Paragraph " + str(i) for i in range(20)])
    chunks = _chunk_text(text, size=200)
    assert all(c.strip() for c in chunks)


def test_overlap_means_content_repeated():
    text = "A" * 400 + " " + "B" * 400
    chunks = _chunk_text(text, size=500, overlap=100)
    # The overlap means some content appears in adjacent chunks
    assert len(chunks) >= 2


def test_empty_text_returns_empty():
    assert _chunk_text("   ") == []
