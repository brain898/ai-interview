"""RAG-04/RAG-02：双岗位检索评测集和命中率检查。"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from app.rag import search

REPO_ROOT = Path(__file__).resolve().parents[2]
SPEC_PATH = REPO_ROOT / "knowledge_base" / "rag_eval_queries.json"


def load_spec() -> dict:
    return json.loads(SPEC_PATH.read_text(encoding="utf-8"))


def document_topics(position: str) -> set[str]:
    topics = set()
    for path in sorted((REPO_ROOT / "knowledge_base" / "knowledge" / position).glob("*.md")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("## "):
                topics.add(line[3:].strip())
    return topics


def test_eval_set_has_balanced_coverage_and_valid_topics():
    spec = load_spec()
    queries = spec["queries"]

    assert len(queries) == 30
    assert Counter(item["position"] for item in queries) == {
        "java_backend": 15,
        "web_frontend": 15,
    }
    assert {item["category"] for item in queries} >= {"term", "paraphrase", "scenario", "follow_up"}
    assert {item["id"] for item in queries} == (
        {f"J{index:02d}" for index in range(1, 16)}
        | {f"W{index:02d}" for index in range(1, 16)}
    )
    for position in ("java_backend", "web_frontend"):
        topics = document_topics(position)
        for item in queries:
            if item["position"] == position:
                assert item["expected_topic"] in topics, item["id"]


def test_eval_hit_rate_meets_threshold():
    spec = load_spec()
    top_k = spec["top_k"]
    hits = Counter()
    totals = Counter()
    missed: list[str] = []

    for item in spec["queries"]:
        results = search(item["query"], item["position"], top_k)
        assert len(results) <= top_k
        assert all(chunk.position == item["position"] for chunk in results)
        hit = any(chunk.topic == item["expected_topic"] for chunk in results)
        totals[item["position"]] += 1
        if hit:
            hits[item["position"]] += 1
        else:
            missed.append(item["id"])

    for position in ("java_backend", "web_frontend"):
        assert hits[position] / totals[position] >= spec["min_hit_rate"], missed


def test_negative_cases_keep_position_isolation_and_empty_behavior():
    spec = load_spec()
    top_k = spec["top_k"]

    for case in spec["negative_cases"]:
        results = search(case["query"], case["position"], case.get("top_k", top_k))
        if case["kind"] == "cross_position":
            assert all(chunk.position == case["position"] for chunk in results), case["id"]
        else:
            assert results == [], case["id"]
