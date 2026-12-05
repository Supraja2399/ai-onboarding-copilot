"""Deterministic offline retrieval (TF-IDF cosine, pure Python).

Stand-in for a managed vector database (Pinecone, Weaviate, ChromaDB,
Azure AI Search) with an embeddings model, as a white-label telehealth
platform would use for its onboarding knowledge base. The interface is
deliberately adapter-shaped: ``VectorStore.search(query)`` returns
ranked documents with scores. In production, swap this class for a
managed vector-store client with the same method signature. No
embeddings API is called locally; TF-IDF is computed from the docs.
"""
from __future__ import annotations

import math
import re
from collections import Counter

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "what", "how", "why", "when",
    "where", "which", "who", "does", "do", "did", "can", "could", "should",
    "would", "will", "of", "for", "in", "on", "at", "to", "and", "or", "it",
    "its", "this", "that", "with", "by", "from", "as", "be", "have", "has",
    "i", "you", "we", "my", "your", "please", "tell", "me", "about", "there",
    "if", "so", "not", "no", "yes", "per", "use", "used", "need", "needs",
    "want", "get", "give", "know", "help", "hi", "hello",
}

_TOKEN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)?")


def _stem(token: str) -> str:
    """Light plural normalisation so 'products' matches 'product' and
    'pharmacies' matches 'pharmacy'. Keeps -ss and -us endings intact."""
    if len(token) > 3:
        if token.endswith("ies") and len(token) > 4:
            return token[:-3] + "y"
        if token.endswith("s") and not token.endswith(("ss", "us")):
            return token[:-1]
    return token


def tokenize(text: str) -> list[str]:
    tokens = _TOKEN.findall(text.lower())
    return [_stem(t) for t in tokens if t not in STOPWORDS]


class VectorStore:
    """TF-IDF vector store over the synthetic knowledge-base documents."""

    def __init__(self, docs: list[dict]):
        self.docs = docs
        self._doc_freq: Counter = Counter()
        self._vectors: list[dict[str, float]] = []
        self._norms: list[float] = []
        n = len(docs)
        tokenised = [tokenize(d["text"] + " " + d.get("title", "")) for d in docs]
        for toks in tokenised:
            for t in set(toks):
                self._doc_freq[t] += 1
        for toks in tokenised:
            counts = Counter(toks)
            vec: dict[str, float] = {}
            for term, count in counts.items():
                tf = 1.0 + math.log(count) if count else 0.0
                idf = math.log((n + 1) / (self._doc_freq[term] + 1)) + 1.0
                vec[term] = tf * idf
            norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
            self._vectors.append(vec)
            self._norms.append(norm)
        self._n = n

    def search(
        self, query: str, top_k: int = 3, doc_type: str | None = None
    ) -> list[dict]:
        """Return top_k docs as {doc, score} sorted by cosine score desc."""
        qtokens = tokenize(query)
        if not qtokens:
            return []
        qcounts = Counter(qtokens)
        qvec: dict[str, float] = {}
        for term, count in qcounts.items():
            tf = 1.0 + math.log(count) if count else 0.0
            idf = math.log((self._n + 1) / (self._doc_freq.get(term, 0) + 1)) + 1.0
            qvec[term] = tf * idf
        qnorm = math.sqrt(sum(v * v for v in qvec.values())) or 1.0
        scored = []
        for idx, vec in enumerate(self._vectors):
            if doc_type is not None and self.docs[idx]["type"] != doc_type:
                continue
            dot = sum(qvec[t] * vec.get(t, 0.0) for t in qvec)
            score = dot / (qnorm * self._norms[idx]) if dot else 0.0
            scored.append((score, idx))
        scored.sort(key=lambda x: (-x[0], self.docs[x[1]]["doc_id"]))
        return [
            {"doc": self.docs[idx], "score": round(float(score), 4)}
            for score, idx in scored[:top_k]
            if score > 0
        ]
