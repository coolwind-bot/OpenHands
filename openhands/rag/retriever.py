from __future__ import annotations

import re
import requests
from dataclasses import dataclass
from typing import Callable

RAG_URL = "http://127.0.0.1:6006/rag/{method}"

@dataclass(frozen=True)
class RAGHit:
    source: str
    # score: float
    snippet: str

    def to_dict(self) -> dict:
        return {'source': self.source, 'snippet': self.snippet}


def _tokenize_query(query: str) -> list[str]:
    # Keep it intentionally simple and robust.
    tokens = re.findall(r"[A-Za-z0-9_./:-]{3,}", query.lower())
    # Deduplicate but keep order.
    seen: set[str] = set()
    ordered: list[str] = []
    for t in tokens:
        if t not in seen:
            ordered.append(t)
            seen.add(t)
    return ordered


def _score_text(text: str, tokens: list[str]) -> float:
    if not text or not tokens:
        return 0.0
    lower = text.lower()
    score = 0.0
    for t in tokens:
        # weight longer tokens slightly higher
        weight = 1.0 + min(len(t), 12) / 24.0
        score += lower.count(t) * weight
    return score


def _best_snippet(text: str, tokens: list[str], max_len: int = 300) -> str:
    if not text:
        return ''
    lines = text.splitlines()
    lower_tokens = [t.lower() for t in tokens]
    for line in lines:
        ll = line.lower()
        if any(t in ll for t in lower_tokens):
            s = line.strip()
            return s[:max_len] + ('...' if len(s) > max_len else '')
    # fallback: first non-empty line
    for line in lines:
        s = line.strip()
        if s:
            return s[:max_len] + ('...' if len(s) > max_len else '')
    return ''

# Wqx: 调用知识图谱组接口检索相关文档
def search_documents( query):
    retrieved_documents = []
    try:
        response = requests.post(
            RAG_URL.format(method= "route"),
            json={"question": query,
                  "title_topk": 10,
                  "rerank_topk": 10,
                  "max_doc": 2},
            timeout=600)
        if response.status_code == 200:
            res_data = response.json()

            # Extract content from retrieval_nodes in all iterations
            retrieved_documents = res_data['routed_docs']


    except Exception as e:
        print(f"      [!] Failed to connect to RAG API: {e}")

    return retrieved_documents

def search_text_sources(
    *,
    query: str,
    top_k: int,
) -> list[RAGHit]:
    hits: list[RAGHit] = []

    documents = search_documents(query)

    for document in documents:
        try:
            response = requests.post(
                RAG_URL.format(method="retrieve"),
                json={"question": query,
                      "doc_uuid": document['doc_uuid'],
                      "top_k": top_k },
                timeout=600)
            if response.status_code == 200:
                res_data = response.json()

                # Extract content from retrieval_nodes in all iterations
                results = res_data['retrieval']['iterations']
                for result in results:
                    for retrieval_node in result['retrieval_nodes']:
                        snippet = retrieval_node['content']
                        source = document['doc_uuid']
                        hits.append(RAGHit(source= source, snippet=snippet))

        except Exception as e:
            print(f"      [!] Failed to connect to RAG API: {e}")

    return hits[:max(1, min(top_k, 20))]


def format_rag_content(query: str, hits: list[RAGHit]) -> str:
    if not hits:
        return f'No knowledge base hits found for query: "{query}".'

    lines: list[str] = []
    lines.append(
        f'Found {len(hits)} knowledge base hit(s) for query: "{query}".'
    )
    lines.append('')
    for i, hit in enumerate(hits, 1):
        lines.append(f'[{i}] source={hit.source}')
        # lines.append(f'score={hit.score:.3f}')
        if hit.snippet:
            lines.append(f'snippet={hit.snippet}')
        lines.append('')
    return '\n'.join(lines).rstrip()

