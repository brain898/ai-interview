"""RAG-06 正式面试接入：项目环节使用题卡检索并消费本轮评分依据。"""
from __future__ import annotations

import random

from fastapi.testclient import TestClient

from app import main
from app.evaluation import report
from app.interview.engine import InterviewSession
from app.interview.question_bank import QuestionBank
from app.interview.speaker import TemplateSpeaker
from app.rag.project_index import ProjectTurnRetriever, load_project_index
from app.rag.project_questions import (
    SelectedQuestion,
    load_rubrics,
    topic_reference,
)
from app.schemas import Answer, InterviewerMessage, Question, SessionRecord, TurnEvaluation

BANK = QuestionBank.load()
RUBRICS = load_rubrics(BANK)
INTRO = "我是软件工程专业大二学生，做过一个校园二手交易平台项目。"
MOVE_ON = "这里回答一个技术点"
WAIT = {
    "question_id": "java-tech-006",
    "follow_up_index": 1,
    "point_id": "cache_wait",
    "quote_from": "intro",
    "student_quote": "热点商品过期时我用锁做重建",
    "question": "你们的其他请求没拿到重建锁时怎么处理？",
}


class RecordingEvaluator:
    """固定高分且不遗漏要点，回答后直接换题；记录每轮收到的题目和片段。"""

    def __init__(self):
        self.calls: list[dict] = []

    def evaluate(self, question, answer, chunks):
        self.calls.append({
            "question": question,
            "answer": answer.text,
            "chunks": list(chunks),
        })
        return TurnEvaluation(
            question_id=question.id, turn_index=len(self.calls), scores={}, overall=4.0,
            keywords=["校园二手交易平台"] if question.id == "self_intro" else [],
        )


class RecordingRetriever:
    def __init__(self):
        self.calls: list[tuple[str, str, int]] = []

    def __call__(self, query: str, position: str, top_k: int):
        self.calls.append((query, position, top_k))
        return []


def selected_card() -> SelectedQuestion:
    """真实题库、评分映射和小节组成的一道项目题卡。"""
    parent = BANK.by_id["java-tech-006"]
    rubric = next(item for item in RUBRICS
                  if item.question_id == parent.id and item.point_id == WAIT["point_id"])
    chapters = topic_reference(parent.position, parent.topic)
    reference = tuple(chapters[name] for name in
                      ("核心讲解", "常见误区", "优秀回答范例", "打分要点")) + rubric.evidence
    question = parent.model_copy(update={
        "question": WAIT["question"],
        "key_points": list(rubric.key_points),
        "follow_ups": [],
    })
    return SelectedQuestion(question, rubric, WAIT["student_quote"], "intro", reference)


def move_to_project(session: InterviewSession) -> InterviewerMessage:
    session.start()
    message = session.answer(Answer(text=INTRO))
    for _ in range(8):
        if session.stage == "project":
            return message
        message = session.answer(Answer(text=MOVE_ON))
    raise AssertionError("没有进入项目环节")


def make_session(project_retriever=None, evaluator=None, retriever=None) -> InterviewSession:
    return InterviewSession(
        position="java_backend", bank=BANK, evaluator=evaluator or RecordingEvaluator(),
        speaker=TemplateSpeaker(), retriever=retriever, project_retriever=project_retriever,
        seed=1,
    )


def test_project_stage_asks_card_question_and_passes_rubric_reference():
    selected = selected_card()
    calls: list[dict] = []

    def project_retriever(**kwargs):
        calls.append(kwargs)
        return selected

    evaluator = RecordingEvaluator()
    retriever = RecordingRetriever()
    session = make_session(project_retriever, evaluator, retriever)
    message = move_to_project(session)

    assert len(calls) == 1
    assert calls[0]["intro"] == INTRO
    assert calls[0]["recent"] == ""
    assert calls[0]["project"] == "校园二手交易平台"
    assert len(calls[0]["exclude"]) == 4
    assert selected.question.id not in calls[0]["exclude"]
    assert message.text.endswith(selected.question.question)
    assert session.current.id == selected.question.id
    assert session.current.question == selected.question.question
    assert session.current.key_points == selected.question.key_points
    assert session.records[-1].stage == "project"
    assert session.decisions[-1]["action"] == "project_card"
    assert WAIT["point_id"] in session.decisions[-1]["reason"]

    retriever.calls.clear()
    session.answer(Answer(text="其他请求限时等待结果，超过上限就返回稍后重试。"))

    assert retriever.calls == []
    assert evaluator.calls[-1]["question"].key_points == selected.question.key_points
    assert evaluator.calls[-1]["chunks"] == list(selected.reference)
    assert any(item["action"] == "next" and item["question_id"] == selected.question.id
               for item in session.decisions)


def test_next_project_turn_gets_project_answer_history_and_used_point():
    selected = selected_card()
    calls: list[dict] = []
    template = next(question for question in BANK.questions
                    if question.position == "java_backend" and question.type == "project")
    fallback = template.model_copy(update={"question": template.question.replace(
        "{project}", "校园二手交易平台")})

    def project_retriever(**kwargs):
        calls.append(kwargs)
        return selected if len(calls) == 1 else fallback

    session = make_session(project_retriever)
    move_to_project(session)
    project_answer = "其他请求限时等待结果，超过上限就返回稍后重试。"
    session.answer(Answer(text=project_answer))

    assert len(calls) == 2
    assert calls[1]["intro"] == INTRO
    assert calls[1]["recent"] == project_answer
    assert calls[1]["project"] == "校园二手交易平台"
    assert [turn.role for turn in calls[1]["history"]] == ["interviewer"]
    assert selected.question.question in calls[1]["history"][0].text
    assert calls[1]["used_points"] == (
        (selected.question.id, selected.rubric.follow_up_index, WAIT["point_id"]),
    )
    assert selected.question.id in calls[1]["exclude"]
    assert session.current.id == fallback.id
    assert session.current.question == fallback.question
    assert session.records[-1].stage == "project"


def test_project_question_and_pull_back_keep_selected_wording():
    selected = selected_card()

    class RewritingSpeaker(TemplateSpeaker):
        def say(self, ctx):
            if ctx.stage == "project" and ctx.action in ("ask", "next_stage", "pull_back"):
                return "模型改成了另一个问题？"
            return super().say(ctx)

    class OffTopicEvaluator(RecordingEvaluator):
        def evaluate(self, question, answer, chunks):
            result = super().evaluate(question, answer, chunks)
            return result.model_copy(update={"off_topic": question.id == selected.question.id})

    session = make_session(lambda **kwargs: selected, OffTopicEvaluator())
    session.speaker = RewritingSpeaker()
    message = move_to_project(session)
    assert message.text.endswith(selected.question.question)
    pulled_back = session.answer(Answer(text="我想聊一下我的学校。"))
    assert pulled_back.action == "pull_back"
    assert pulled_back.text.endswith(selected.question.question)
    assert session.current.key_points == selected.question.key_points


def test_project_stage_falls_back_to_template_when_card_lookup_fails(caplog):
    def project_retriever(**kwargs):
        raise RuntimeError("模拟题卡检索故障")

    session = make_session(project_retriever)
    with caplog.at_level("ERROR", logger="app.interview.engine"):
        move_to_project(session)

    assert session.current.type == "project"
    assert "校园二手交易平台" in session.current.question
    assert session.stage == "project"
    assert session.records[-1].stage == "project"
    assert "项目题卡检索失败" in caplog.text


def test_project_card_state_survives_restart_and_uses_spoken_question():
    selected = selected_card()
    session = make_session(lambda **kwargs: selected)
    move_to_project(session)
    data = session.snapshot()
    record = SessionRecord(**data)

    text = report._question_texts(record, report._load_question_meta())[selected.question.id]
    assert selected.question.question in text
    assert BANK.by_id[selected.question.id].question not in text

    resumed = main._resume_session(data)

    assert resumed.current.id == selected.question.id
    assert resumed.current.question == selected.question.question
    assert resumed.current.key_points == selected.question.key_points
    assert resumed.current.follow_ups == []
    assert resumed._project_reference == list(selected.reference)
    assert resumed._used_project_points == [
        (selected.question.id, selected.rubric.follow_up_index, WAIT["point_id"]),
    ]
    assert resumed._self_intro == INTRO
    assert resumed._current_project_card is not None


def test_project_turn_retriever_uses_default_index_rubrics_and_encoder():
    index = load_project_index(BANK)
    target = next(position for position, row in enumerate(index.entries)
                  if row.question_id == WAIT["question_id"]
                  and row.follow_up_index == WAIT["follow_up_index"])
    vector = index.vectors[target]
    retriever = ProjectTurnRetriever(
        BANK,
        encoder=lambda texts: [vector],
        ask=lambda messages: {"selection": WAIT},
    )

    selected = retriever(
        position="java_backend", intro=WAIT["student_quote"], recent="",
        project="商品详情", exclude=set(), difficulty=(1, 2), rng=random.Random(1),
    )

    assert isinstance(selected, SelectedQuestion)
    assert selected.question.id == WAIT["question_id"]
    assert selected.rubric.point_id == WAIT["point_id"]
    assert selected.reference


def test_project_turn_retriever_falls_back_when_index_is_missing(tmp_path, caplog):
    retriever = ProjectTurnRetriever(
        BANK, index_path=tmp_path / "missing-index.json",
        encoder=lambda texts: [], ask=lambda messages: {"selection": None},
    )
    with caplog.at_level("ERROR", logger="app.rag.project_index"):
        result = retriever(
            position="java_backend", intro=INTRO, recent="", project="校园二手交易平台",
            exclude=set(), difficulty=(1, 2), rng=random.Random(1),
        )

    assert isinstance(result, Question)
    assert result.type == "project"
    assert "校园二手交易平台" in result.question
    assert "加载失败" in caplog.text


def test_start_interview_wires_project_turn_retriever(monkeypatch):
    captured: dict = {}

    class FakeSession:
        def __init__(self, **kwargs):
            captured.update(kwargs)
            self.session_id = "s_test"

        def start(self):
            return InterviewerMessage(text="开场", stage="self_intro", action="open", tier="friendly")

    monkeypatch.setattr(main, "InterviewSession", FakeSession)
    monkeypatch.setattr(main, "SESSIONS", {})
    with TestClient(main.app) as client:
        response = client.post("/api/interviews", json={"position": "java_backend"})

    assert response.status_code == 200
    assert captured["project_retriever"] is main.PROJECT_TURNS
