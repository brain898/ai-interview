"""INT-01 阶段 A：用替身核对面试引擎的检索注入点与降级边界。

不访问网络、不调用大模型。评估器只记录收到的片段，检索器按用例返回
真实片段、空片段或抛出异常。

运行（在 backend 目录）：
    python -B -m pytest -p no:cacheprovider -q tests/test_int_retrieval.py
"""
from __future__ import annotations

import logging

from app.interview import rules
from app.interview.engine import InterviewSession
from app.interview.question_bank import QuestionBank
from app.interview.speaker import TemplateSpeaker
from app.rag import search
from app.schemas import Answer, Chunk, Question, TurnEvaluation

BANK = QuestionBank.load()
INTRO = "我是软件工程专业大二学生，做过一个校园二手交易平台项目。"
CHUNK = Chunk(
    chunk_id="java_backend/Redis.md#Redis#核心讲解",
    position="java_backend",
    topic="Redis",
    section="核心讲解",
    text="缓存击穿是指热点 key 过期后，大量请求并发回源。",
    score=0.615,
    source="knowledge_base/knowledge/java_backend/Redis.md",
)


class RecordingEvaluator:
    """记录每轮题目、回答和片段，返回固定评估结果，避免依赖真实评估器。"""

    def __init__(self):
        self.calls: list[dict] = []

    def evaluate(self, question: Question, answer: Answer, chunks: list[Chunk]) -> TurnEvaluation:
        self.calls.append({
            "question": question,
            "answer": answer.text,
            "chunks": list(chunks),
        })
        return TurnEvaluation(
            question_id=question.id,
            turn_index=len(self.calls),
            scores={dim: 3.0 for dim in ("correctness", "depth", "logic", "job_fit", "fluency")},
            overall=3.0,
            keywords=["校园二手交易平台"] if question.id == "self_intro" else [],
        )


class RecordingRetriever:
    def __init__(self, chunks: list[Chunk]):
        self.chunks = chunks
        self.calls: list[tuple[str, str, int]] = []

    def __call__(self, query: str, position: str, top_k: int) -> list[Chunk]:
        self.calls.append((query, position, top_k))
        return list(self.chunks)


def make_session(retriever, evaluator=None) -> InterviewSession:
    return InterviewSession(
        position="java_backend",
        bank=BANK,
        evaluator=evaluator or RecordingEvaluator(),
        speaker=TemplateSpeaker(),
        retriever=retriever,
        seed=1,
    )


def test_intro_does_not_retrieve_and_normal_round_forwards_chunks():
    evaluator = RecordingEvaluator()
    retriever = RecordingRetriever([CHUNK])
    session = make_session(retriever, evaluator)

    session.start()
    session.answer(Answer(text=INTRO))

    assert evaluator.calls[0]["question"].id == "self_intro"
    assert retriever.calls == []

    asked = session.current
    assert asked is not None and asked.id != "self_intro"
    answer_text = "热点商品过期后会并发回源，需要考虑缓存击穿。"
    session.answer(Answer(text=answer_text))

    assert retriever.calls == [(f"{asked.topic} {asked.question} {answer_text}", "java_backend", 4)]
    assert evaluator.calls[-1]["question"].id == asked.id
    assert evaluator.calls[-1]["chunks"] == [CHUNK]


def test_empty_retrieval_still_reaches_evaluator_and_interview_continues():
    evaluator = RecordingEvaluator()
    retriever = RecordingRetriever([])
    session = make_session(retriever, evaluator)
    session.start()
    session.answer(Answer(text=INTRO))

    message = session.answer(Answer(text="这里回答一个技术点"))

    assert message is not None
    assert len(retriever.calls) == 1
    assert evaluator.calls[-1]["chunks"] == []


def test_reverse_qa_round_does_not_retrieve_or_evaluate():
    evaluator = RecordingEvaluator()
    retriever = RecordingRetriever([CHUNK])
    session = make_session(retriever, evaluator)
    session.start()
    session.stage_index = next(
        index for index, (name, _, _) in enumerate(rules.STAGES) if name == "reverse_qa"
    )
    session.current = Question(
        id="reverse_qa",
        position="common",
        type="behavior",
        topic="反问",
        difficulty=1,
        question="你有什么想问我的吗？",
    )

    message = session.answer(Answer(text="我想问一下团队的技术栈。"))

    assert message.action == "answer_reverse"
    assert retriever.calls == []
    assert evaluator.calls == []


def test_real_search_results_reach_evaluator():
    evaluator = RecordingEvaluator()
    session = make_session(search, evaluator)
    session.start()
    session.answer(Answer(text=INTRO))

    session.answer(Answer(text="反复查询不存在的商品"))

    chunks = evaluator.calls[-1]["chunks"]
    assert chunks, "真实检索没有返回片段"
    assert all(chunk.position == "java_backend" for chunk in chunks)
    assert chunks[0].source.startswith("knowledge_base/knowledge/java_backend/")


class ListHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record):
        self.messages.append(record.getMessage())


def test_retrieval_failure_degrades_to_empty_chunks_and_logs():
    evaluator = RecordingEvaluator()

    def failing_retriever(query: str, position: str, top_k: int) -> list[Chunk]:
        raise OSError("模拟知识库读取失败")

    session = make_session(failing_retriever, evaluator)
    session.start()
    session.answer(Answer(text=INTRO))
    handler = ListHandler()
    log = logging.getLogger("app.interview.engine")
    log.addHandler(handler)
    try:
        message = session.answer(Answer(text="这里回答一个技术点"))
    finally:
        log.removeHandler(handler)

    assert message is not None
    assert evaluator.calls[-1]["chunks"] == []
    assert any("检索失败" in item for item in handler.messages)
