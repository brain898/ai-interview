"""接口契约测试：docs/接口样例/ 里的每个样例都必须能被 schemas.py 里对应的模型读进来。

谁改了 schemas.py 或样例，跑一下 python -m pytest -q，不过就说明文档、样例、代码三者对不上了。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.config import POSITIONS_FILE
from app.interview.question_bank import QuestionBank
from app.schemas import (Answer, AsrResult, Chunk, ExpressionStats, InterviewerMessage, Question,
                         Report, ResumeParseResponse, RetryResult, SessionRecord, TurnEvaluation)

SAMPLES = Path(__file__).resolve().parents[2] / "docs" / "接口样例"


def _load(name: str):
    return json.loads((SAMPLES / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize("name, model", [
    ("question.json", Question),
    ("answer_voice.json", Answer),
    ("turn_evaluation.json", TurnEvaluation),
    ("interviewer_message.json", InterviewerMessage),
    ("session_record.json", SessionRecord),
    ("report.json", Report),
    ("asr_result.json", AsrResult),
    ("expression_stats.json", ExpressionStats),
    ("resume_parse.json", ResumeParseResponse),
    ("retry_result.json", RetryResult),
])
def test_sample_matches_schema(name, model):
    model(**_load(name))


def test_chunks_sample():
    for item in _load("chunks.json"):
        Chunk(**item)


def test_positions_and_weights_agree():
    positions = {p["id"] for p in json.loads(POSITIONS_FILE.read_text(encoding="utf-8"))}
    weights = _load("weights.json")
    assert set(weights) == positions, "weights.json 的岗位要和 positions.json 一致"
    for pos, w in weights.items():
        assert abs(sum(w.values()) - 1) < 1e-6, f"{pos} 的权重加起来不是 1"


def test_question_bank_positions_are_declared():
    positions = {p["id"] for p in json.loads(POSITIONS_FILE.read_text(encoding="utf-8"))} | {"common"}
    bad = {q.id: q.position for q in QuestionBank.load().questions if q.position not in positions}
    assert not bad, f"这些题的 position 不在 positions.json 里：{bad}"
