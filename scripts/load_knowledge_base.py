"""Load the pinned FastAPI docs into the shared knowledge base. Admin use only.

    python -m scripts.load_knowledge_base
    python -m scripts.load_knowledge_base --remove

MARKDOWN_CHUNKING=false loads the plain text chunks of the first version.
"""

import argparse
import time

from app.config import get_settings
from app.database import SessionLocal, init_db
from app.services.embedding_service import build_embedder
from app.services.knowledge_base import remove_knowledge_base, replace_knowledge_base
from eval.support.corpus import SOURCE, load_pages, section_url


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--remove", action="store_true", help="delete the shared documents and stop")
    args = parser.parse_args()
    init_db()
    with SessionLocal() as db:
        if args.remove:
            remove_knowledge_base(db)
            print("Removed the shared knowledge base.")
            return
        started = time.perf_counter()
        pages, chunks = replace_knowledge_base(
            db,
            build_embedder(get_settings()),
            load_pages(clean=not get_settings().markdown_chunking),
            lambda page, anchor: section_url(f"{page}#{anchor}"),
        )
    seconds = time.perf_counter() - started
    print(f"Loaded {pages} pages, {chunks} chunks from FastAPI {SOURCE['release']} in {seconds:.0f} s.")


if __name__ == "__main__":
    main()
