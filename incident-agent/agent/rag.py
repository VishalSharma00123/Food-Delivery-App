"""Runbook RAG. With NVIDIA_API_KEY: NVIDIA embeddings + vector store (semantic search).
Without: BM25 keyword fallback, so tests/offline runs still work."""
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from rank_bm25 import BM25Okapi

ROOT = Path(__file__).parent.parent
load_dotenv(ROOT / ".env", override=False)

RUNBOOKS = ROOT / "runbooks"
_tok = lambda s: re.findall(r"[a-z0-9]+", s.lower())


class RunbookStore:
    def __init__(self, root: Path = RUNBOOKS, use_vectors: bool | None = None):
        self.docs = [(p.name, p.read_text()) for p in sorted(root.glob("*.md"))]
        self.bm25 = BM25Okapi([_tok(t) for _, t in self.docs])
        self.vs = None
        api_key = os.getenv("NVIDIA_API_KEY", "").strip()
        model = os.getenv("EMBED_MODEL", "").strip()  # opt-in: NVIDIA retires hosted embedding models often
        if use_vectors if use_vectors is not None else bool(api_key and model):
            try:
                from langchain_core.vectorstores import InMemoryVectorStore
                from langchain_nvidia_ai_endpoints import NVIDIAEmbeddings
                emb = NVIDIAEmbeddings(model=model, api_key=api_key or None)
                self.vs = InMemoryVectorStore.from_texts([t for _, t in self.docs], emb,
                                                         metadatas=[{"source": n} for n, _ in self.docs])
            except Exception as e:  # dead/unavailable model must not break the agent: use keyword search
                print(f"[rag] embeddings unavailable ({str(e).splitlines()[0][:100]}); using BM25 keyword search")
                self.vs = None

    def search(self, query: str, k: int = 3) -> list[dict]:
        if self.vs:
            return [{"source": d.metadata["source"], "score": round(float(s), 3), "text": d.page_content}
                    for d, s in self.vs.similarity_search_with_score(query, k=k)]
        scores = self.bm25.get_scores(_tok(query))
        ranked = sorted(zip(scores, self.docs), key=lambda x: -x[0])[:k]
        return [{"source": n, "score": round(float(s), 2), "text": t} for s, (n, t) in ranked if s > 0]
