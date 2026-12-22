"""评估器与报告生成单测。

不依赖真实大模型 Key：测试里把 `llm.chat_json` 替换成假函数，
只验证解析、证据过滤、失败兜底、总分计算和报告结构。
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from app import llm
from app.evaluation.evaluator import LLMEvaluator
from app.evaluation.placeholder import KeywordEvaluator
from app.evaluation.report import (
    _clean_comment,
    _fallback_problems,
    _positive_comment_text,
    _valid_topics,
    build_report,
    load_weights,
)
from app.schemas import Answer, Question, SessionRecord, TurnEvaluation

SAMPLES = Path(__file__).resolve().parents[2] / "docs" / "接口样例"

QUESTION = Question(
    id="t-1",
    position="java_backend",
    type="tech",
    topic="集合框架",
    difficulty=2,
    question="HashMap 底层结构？",
    key_points=["数组", "链表", "红黑树"],
)


def _sample_record() -> SessionRecord:
    return SessionRecord(**json.loads((SAMPLES / "session_record.json").read_text(encoding="utf-8")))


def test_evaluator_parses_scores_and_filters_evidence(monkeypatch):
    def fake_chat_json(*args, **kwargs):
        assert kwargs["temperature"] == 0.1
        return {
            "scores": {
                "correctness": 4,
                "depth": 3,
                "logic": 4,
                "job_fit": 3,
                "fluency": 4,
            },
            "hit_points": ["数组", "链表"],
            "missed_points": ["红黑树", "数组"],
            "keywords": ["HashMap", "数组", "HashMap"],
            "off_topic": False,
            "gave_up": False,
            "comment": "结构说到了，树化细节没展开。",
            "evidence": ["数组加链表", "模型编造的句子"],
        }

    monkeypatch.setattr("app.evaluation.evaluator.llm.chat_json", fake_chat_json)

    result = LLMEvaluator().evaluate(
        QUESTION,
        Answer(text="数组加链表，hash 扰动。"),
        [],
    )

    assert result.turn_index == 1
    assert result.scores == {
        "correctness": 4.0,
        "depth": 3.0,
        "logic": 4.0,
        "job_fit": 3.0,
        "fluency": 4.0,
    }
    assert result.overall == 3.5
    assert result.missed_points == ["红黑树"]
    assert result.keywords == ["HashMap", "数组"]
    # 模型返回了回答里没有的句子，不能写进证据。
    assert result.evidence == ["数组加链表"]
    assert result.comment == "结构说到了，树化细节没展开。"


def test_keyword_evaluator_comment_is_actionable():
    result = KeywordEvaluator().evaluate(
        QUESTION,
        Answer(text="数组加链表。"),
        [],
    )

    assert len(result.comment) > 40
    assert "建议" in result.comment
    assert "占位评估：" in result.comment


def test_clean_comment_strips_stacked_prefixes():
    assert _clean_comment("[兜底] 占位评估：建议先给结论，再展开要点。") == "建议先给结论，再展开要点。"


def test_positive_comment_text_skips_leading_suggestions():
    assert _positive_comment_text("建议先给结论，再展开要点。") == ""
    assert _positive_comment_text("能说出要点。建议继续补充作用。") == "能说出要点"


def test_positive_comment_text_distinguishes_feedback_from_instructions():
    assert _positive_comment_text("可以准确区分线程与进程。") == "可以准确区分线程与进程。"
    assert _positive_comment_text("先给出结论，再用项目解释了缓存失效的原因。")
    assert _positive_comment_text("可以补充一个项目例子。") == ""
    assert _positive_comment_text("可以先了解线程调度。") == ""
    assert _positive_comment_text("先了解线程调度。") == ""
    assert _positive_comment_text("先给出结论，再补充一个例子。") == ""


def test_valid_topics_filter_current_position():
    meta = {
        "java": {"position": "java_backend", "type": "tech", "topic": "JVM"},
        "web": {"position": "web_frontend", "type": "tech", "topic": "跨域"},
        "scene": {"position": "java_backend", "type": "scene", "topic": "系统设计"},
        "common": {"position": "common", "type": "tech", "topic": "共用"},
        "behavior": {"position": "java_backend", "type": "behavior", "topic": "团队协作"},
    }

    assert _valid_topics(meta, "java_backend") == {"JVM", "系统设计", "共用"}


def test_fallback_problem_does_not_mix_gave_up_and_missed_points():
    evaluation = TurnEvaluation(
        question_id="q1",
        turn_index=1,
        scores={},
        overall=1.0,
        missed_points=["要点"],
        gave_up=True,
    )

    problems = _fallback_problems(SimpleNamespace(), [(evaluation, SimpleNamespace(text="不会"))])

    assert problems[0].issue == "没有作答，无法体现掌握程度"


def test_evaluator_falls_back_when_comment_is_empty(monkeypatch):
    def fake_chat_json(*args, **kwargs):
        return {
            "scores": {"correctness": 4, "depth": 3, "logic": 4, "job_fit": 3, "fluency": 4},
            "hit_points": ["数组"],
            "missed_points": [],
            "keywords": ["HashMap"],
            "off_topic": False,
            "gave_up": False,
            "comment": "   ",
            "evidence": ["数组"],
        }

    monkeypatch.setattr("app.evaluation.evaluator.llm.chat_json", fake_chat_json)

    result = LLMEvaluator().evaluate(QUESTION, Answer(text="数组加链表。"), [])

    assert result.turn_index == 1
    assert result.comment.startswith("[兜底]")
    assert "建议" in result.comment


def test_evaluator_falls_back_when_llm_fails(monkeypatch):
    def fail(*args, **kwargs):
        raise llm.LLMError("模型暂时不可用")

    monkeypatch.setattr("app.evaluation.evaluator.llm.chat_json", fail)

    result = LLMEvaluator().evaluate(
        QUESTION,
        Answer(text="数组加链表和红黑树，hash 扰动。"),
        [],
    )

    assert result.turn_index == 1
    assert result.comment.startswith("[兜底]")
    assert set(result.scores) == {"correctness", "depth", "logic", "job_fit", "fluency"}
    assert all(1 <= score <= 5 for score in result.scores.values())


def test_report_uses_llm_summary_when_available(monkeypatch):
    record = _sample_record()
    summary = {
        "highlights": ["项目里给出了 QPS 从 300 到 1200 的具体数据"],
        "problems": [
            {
                "question_id": "java-tech-003",
                "quote": "方法区，应该是这样",
                "issue": "只说了堆和栈，方法区、程序计数器等没有展开",
            }
        ],
        "suggestions": [
            {"priority": "P0", "text": "把 JVM 运行时数据区的五个部分完整说出来"},
            {"priority": "P1", "text": "技术题先说结论再展开"},
        ],
    }

    monkeypatch.setattr("app.evaluation.report.llm.chat_json", lambda *a, **k: summary)

    report = build_report(record, load_weights("java_backend"))

    assert report.report_id == "r_66a078f2e87e"
    # 各维度按题组（主 65% + 追问 35%）先合并再求均，避免重复追问拉偏总分
    assert report.total_score == 47
    assert report.degraded is False
    assert report.highlights == summary["highlights"]
    assert report.problems[0].quote == "方法区，应该是这样"
    assert [item.priority for item in report.suggestions] == ["P0", "P1"]
    assert len(report.per_question) == 8
    assert report.weak_topics == ["JVM", "Java 基础", "并发", "集合框架", "系统设计"]
    assert report.tier_trace == record.tier_trace


def test_report_falls_back_when_summary_call_fails(monkeypatch):
    record = _sample_record()

    def fail(*args, **kwargs):
        raise llm.LLMError("汇总接口超时")

    monkeypatch.setattr("app.evaluation.report.llm.chat_json", fail)

    report = build_report(record, load_weights("java_backend"))

    assert report.degraded is True
    # 汇总失败不影响总分、逐题结果和薄弱考点。
    assert report.total_score == 47
    assert len(report.per_question) == 8
    assert report.weak_topics == ["JVM", "Java 基础", "并发", "集合框架", "系统设计"]
    assert report.highlights or report.problems or report.suggestions
    assert all(problem.quote for problem in report.problems)


def test_report_fallback_highlights_ignore_weak_comments(monkeypatch):
    record = _sample_record()
    first = record.questions[0]
    first.score = 4.0
    for evaluation in record.evaluations:
        if evaluation.question_id == first.question_id:
            evaluation.comment = "能说出运行时数据区的组成。建议继续补充每个区域的作用。"
        elif evaluation.comment:
            evaluation.comment = "能提到部分要点，但漏掉了关键机制。建议先给结论再展开。"

    def fail(*args, **kwargs):
        raise llm.LLMError("汇总接口超时")

    monkeypatch.setattr("app.evaluation.report.llm.chat_json", fail)

    report = build_report(record, load_weights("java_backend"))

    assert report.degraded is True
    # 低分题的点评是在说问题，不能原样当成亮点；高分点评只保留建议之前的积极部分。
    assert report.highlights == ["能说出运行时数据区的组成"]


def test_report_fallback_adds_suggestion_for_low_score_without_missed_points(monkeypatch):
    record = _sample_record()
    for evaluation in record.evaluations:
        evaluation.missed_points = []
        evaluation.gave_up = False
        evaluation.off_topic = False
        evaluation.overall = 2.0
    for question in record.questions:
        question.score = 2.0

    def fail(*args, **kwargs):
        raise llm.LLMError("汇总接口超时")

    monkeypatch.setattr("app.evaluation.report.llm.chat_json", fail)

    report = build_report(record, load_weights("java_backend"))

    assert report.degraded is True
    assert report.suggestions
    assert any("重答" in item.text for item in report.suggestions)


def test_report_rejects_invented_quote(monkeypatch):
    record = _sample_record()
    summary = {
        "highlights": [],
        "problems": [
            {
                "question_id": "java-tech-003",
                "quote": "这句话学生没有说过",
                "issue": "编造的问题",
            }
        ],
        "suggestions": [],
    }

    monkeypatch.setattr("app.evaluation.report.llm.chat_json", lambda *a, **k: summary)

    report = build_report(record, load_weights("java_backend"))

    # 引用不是学生原话时，整份摘要作废，退回逐题兜底。
    assert report.degraded is True
    assert "编造的问题" not in [problem.issue for problem in report.problems]
