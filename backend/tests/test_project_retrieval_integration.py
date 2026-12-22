"""正式面试的项目题卡触发、精确评分依据和续面恢复。"""
from __future__ import annotations

from app import main
from app.evaluation import report
from app.interview import rules
from app.interview.engine import InterviewSession
from app.interview.question_bank import QuestionBank
from app.interview.speaker import TemplateSpeaker
from app.rag.knowledge import TOPIC_SECTIONS
from app.rag.project_index import ProjectTurnRetriever, load_project_index
from app.schemas import Answer, SessionRecord, TurnEvaluation

BANK = QuestionBank.load()
INTRO = "我是软件工程专业大二学生，做过商品项目。我的商品详情加了 Redis，热点商品过期时我用锁做重建。"
CHOICE = {
    "question_id": "java-tech-006", "follow_up_index": 1, "point_id": "cache_wait",
    "quote_from": "intro", "student_quote": "热点商品过期时我用锁做重建",
    "question": "你们的其他请求没拿到重建锁时怎么处理？",
}


class RecordingEvaluator:
    def __init__(self):
        self.calls = []

    def evaluate(self, question, answer, chunks):
        self.calls.append((question, list(chunks)))
        return TurnEvaluation(question_id=question.id, turn_index=len(self.calls), scores={}, overall=4)


def test_project_stage_calls_vector_retriever_and_restores_scoped_reference(monkeypatch):
    index = load_project_index(BANK)
    row = next(i for i, entry in enumerate(index.entries)
               if entry.question_id == CHOICE["question_id"] and entry.follow_up_index == 1)
    encoded = []

    def encoder(texts):
        encoded.extend(texts)
        return [index.vectors[row]]

    retriever = ProjectTurnRetriever(BANK, encoder=encoder, ask=lambda _: {"selection": CHOICE})
    evaluator = RecordingEvaluator()
    session = InterviewSession(position="java_backend", bank=BANK, evaluator=evaluator,
                               speaker=TemplateSpeaker(), project_retriever=retriever)
    session.start()
    session._self_intro = INTRO
    session.stage_index = next(i for i, (name, _, _) in enumerate(rules.STAGES) if name == "project")
    session.stage_asked = 0

    message = session._advance()
    assert encoded == [INTRO]
    assert message.stage == "project" and message.text.endswith(CHOICE["question"])
    assert session.current.id == CHOICE["question_id"]
    reference = session._retrieve()
    assert all(c.position == "java_backend" and c.topic == "Redis" for c in reference)
    assert set(TOPIC_SECTIONS) <= {c.section for c in reference}

    resumed = main._resume_session(session.snapshot())
    assert resumed.current.question == CHOICE["question"]
    assert resumed.current.key_points == session.current.key_points
    assert resumed._retrieve() == reference
    assert resumed._self_intro == INTRO
    assert resumed.project_retriever is main.PROJECT_TURNS
    record = SessionRecord(**session.snapshot())
    shown = report._question_texts(record, report._load_question_meta())[CHOICE["question_id"]]
    assert CHOICE["question"] in shown
    assert BANK.by_id[CHOICE["question_id"]].question not in shown

    session.answer(Answer(text="没拿到锁的请求限时等待，超时就稍后重试。"))
    assert evaluator.calls[-1][0].id == CHOICE["question_id"]
    assert evaluator.calls[-1][1] == reference


def test_legacy_snapshot_recovers_exact_topic_without_answer_search(monkeypatch):
    session = InterviewSession(position="java_backend", bank=BANK, evaluator=RecordingEvaluator(),
                               speaker=TemplateSpeaker())
    session.start()
    session.stage_index = next(i for i, (name, _, _) in enumerate(rules.STAGES) if name == "tech")
    session._start_question(BANK.by_id["java-tech-006"], "tech")
    session._emit("ask", question_text=session.current.question)
    snapshot = session.snapshot()
    expected = session._retrieve()
    del snapshot["knowledge_reference"]

    resumed = main._resume_session(snapshot)
    assert resumed._retrieve() == expected
    assert [c.section for c in expected] == list(TOPIC_SECTIONS)


def test_legacy_snapshot_recovers_intro_for_project_retrieval():
    session = InterviewSession(position="java_backend", bank=BANK, evaluator=RecordingEvaluator(),
                               speaker=TemplateSpeaker())
    session.start()
    session.answer(Answer(text=INTRO))
    snapshot = session.snapshot()
    del snapshot["project_state"]
    del snapshot["knowledge_reference"]

    resumed = main._resume_session(snapshot)
    assert resumed._self_intro == INTRO
