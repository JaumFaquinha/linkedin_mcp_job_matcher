from __future__ import annotations
import re
from typing import Iterable, List

def normalize_text(s: str | None) -> str:
    if not s:
        return ""
    return re.sub(r"\s+", " ", s.strip()).lower()

def tokenize_skills(text: str) -> List[str]:
    text = normalize_text(text)
    if not text:
        return []
    parts = re.split(r"[,/|;]+|\s{2,}", text)
    return [p.strip() for p in parts if p.strip()]

def fuzzy_contains(haystack: Iterable[str], needle: str) -> float:
    needle = normalize_text(needle)
    if not needle:
        return 0.0
    needle_tokens = set(re.split(r"[\s_\-]+", needle))
    best = 0.0
    for h in haystack:
        h_tokens = set(re.split(r"[\s_\-]+", normalize_text(h)))
        if not h_tokens:
            continue
        overlap = len(needle_tokens & h_tokens) / max(1, len(needle_tokens))
        if overlap > best:
            best = overlap
    return best
