"""Step 1 of RAG: turn the business's documents into a searchable vector index.

Run this whenever the files in knowledge/ change:
    .venv/bin/python ingest.py
"""

import re
from pathlib import Path

import chromadb

KNOWLEDGE_DIR = Path(__file__).parent / "knowledge"
DB_DIR = Path(__file__).parent / "chroma_db"
COLLECTION = "store"


def chunk_markdown(text: str, source: str) -> list[dict]:
    """Split a markdown file into one chunk per section (## or ### heading).

    Each chunk keeps the document title and its own heading, so a chunk like
    "Pets" still makes sense when it's retrieved on its own.
    """
    title_match = re.match(r"#\s+(.+)", text)
    doc_title = title_match.group(1).strip() if title_match else source

    # Split right before every ## or ### heading.
    sections = re.split(r"\n(?=#{2,3}\s)", text)
    chunks = []
    for i, section in enumerate(sections):
        section = section.strip()
        if not section:
            continue
        heading = section.splitlines()[0].lstrip("#").strip()
        chunks.append(
            {
                "id": f"{source}::{i}",
                "text": f"[{doc_title} > {heading}]\n{section}",
                "metadata": {"source": source, "heading": heading},
            }
        )
    return chunks


def main() -> None:
    client = chromadb.PersistentClient(path=str(DB_DIR))
    # Start fresh each run so deleted or edited docs don't leave stale chunks behind.
    try:
        client.delete_collection(COLLECTION)
    except Exception:
        pass
    # No embedding_function given, so Chroma uses its built-in local model
    # (all-MiniLM-L6-v2). It's free, runs offline, and needs no extra API key.
    collection = client.create_collection(COLLECTION)

    all_chunks = []
    for path in sorted(KNOWLEDGE_DIR.glob("*.md")):
        all_chunks += chunk_markdown(path.read_text(), path.name)

    collection.add(
        ids=[c["id"] for c in all_chunks],
        documents=[c["text"] for c in all_chunks],
        metadatas=[c["metadata"] for c in all_chunks],
    )
    print(f"Indexed {len(all_chunks)} chunks from {KNOWLEDGE_DIR}")


if __name__ == "__main__":
    main()
