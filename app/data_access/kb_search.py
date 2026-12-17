# Keyword search over the KB articles using BM25.
# BM25 scores a document higher when it contains the query words, especially
# rare ones (e.g. "vpn" counts more than "laptop", which is in lots of articles).

import re
from functools import lru_cache

from rank_bm25 import BM25Okapi

from app.data_access.db import load_kb_articles

# words that don't help find the right article
STOPWORDS = {
    "a", "an", "the", "i", "my", "me", "is", "am", "are", "be", "to", "of", "in", "on",
    "at", "for", "and", "or", "it", "this", "that", "how", "do", "does", "can", "what",
    "with", "from", "by", "you", "your", "please", "help",
}


def tokenize(text):
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOPWORDS]


@lru_cache
def _build_index():
    articles = load_kb_articles()
    docs = []
    for a in articles:
        # title and tags repeated so they count more than words buried in the body
        text = " ".join([a["title"]] * 3 + a["tags"] * 3 + [a["body"]])
        docs.append(tokenize(text))
    return articles, BM25Okapi(docs)


def search_kb(query, top_k=3, min_score=0.0):
    """Best matching articles first, each with a 'score'. Empty list if nothing matches.

    min_score drops weak matches - e.g. "apply vacation from office portal" only
    matches the word "office" in the Wi-Fi article, which isn't a real answer.
    """
    words = tokenize(query)
    if not words:
        return []

    articles, bm25 = _build_index()
    scores = bm25.get_scores(words)
    ranked = sorted(zip(scores, articles), key=lambda pair: pair[0], reverse=True)
    return [{**article, "score": round(float(score), 2)} for score, article in ranked[:top_k] if score > max(min_score, 0)]
