"""INT-02 阶段 A：用片段感知的替身评估器验证遗漏要点能进入追问决策。

正式 LLMEvaluator 尚未合入当前分支，因此这里只验证引擎、评估器和追问
规则之间的数据流，不把替身评估器的行为当作正式模型消费证据。
"""
from __future__ import annotations

from app.interview.engine import InterviewSession
from app.interview.question_bank import QuestionBank
from app.interview.speaker import TemplateSpeaker
from app.rag import search
from app.schemas import Answer, Chunk, Question, TurnEvaluation

INTRO = "我是软件工程专业大二学生，做过一个校园二手交易平台项目。"
Q = Question(
    id="t-int-01",
    position="java_backend",
    type="tech",
    topic="Redis",
    difficulty=2,
    question="缓存击穿怎么处理？",
    key_points=["缓存空值", "互斥锁"],
)
CHUNK = Chunk(
    chunk_id="java_backend/Redis.md#Redis#核心讲解",
    position="java_backend",
    topic="Redis",
    section="核心讲解",
    text="缓存击穿可加互斥锁，拿锁后二次检查缓存。",
    score=0.8,
    source="knowledge_base/knowledge/java_backend/Redis.md",
)


class Retriever:
    def __init__(self, chunks: list[Chunk]):
        self.chunks = chunks

    def __call__(self, query: str, position: str, top_k: int) -> list[Chunk]:
        return list(self.chunks)


class ChunkAwareEvaluator:
    """片段里有互斥锁相关说明时，才把互斥锁判为遗漏要点。"""

    def __init__(self):
        self.calls: list[tuple[str, list[Chunk]]] = []

    def evaluate(self, question: Question, answer: Answer, chunks: list[Chunk]) -> TurnEvaluation:
        self.calls.append((question.id, list(chunks)))
        if question.id == "self_intro":
            return TurnEvaluation(
                question_id=question.id,
                turn_index=len(self.calls),
                scores={dim: 3.0 for dim in ("correctness", "depth", "logic", "job_fit", "fluency")},
                overall=3.0,
                keywords=["校园二手交易平台"],
            )
        missed = ["互斥锁"] if any("互斥" in chunk.text for chunk in chunks) else []
        return TurnEvaluation(
            question_id=question.id,
            turn_index=len(self.calls),
            scores={dim: 3.0 for dim in ("correctness", "depth", "logic", "job_fit", "fluency")},
            overall=3.0,
            missed_points=missed,
        )


def run_session(chunks: list[Chunk]):
    evaluator = ChunkAwareEvaluator()
    session = InterviewSession(
        position="java_backend",
        bank=QuestionBank([Q]),
        evaluator=evaluator,
        speaker=TemplateSpeaker(),
        retriever=Retriever(chunks),
        seed=1,
    )
    session.start()
    session.answer(Answer(text=INTRO))
    assert session.current.id == Q.id
    message = session.answer(Answer(text="用缓存空值处理，加锁之后也要查缓存。"))
    return session, evaluator, message


def run_session_with_real_search():
    evaluator = ChunkAwareEvaluator()
    session = InterviewSession(
        position="java_backend",
        bank=QuestionBank([Q]),
        evaluator=evaluator,
        speaker=TemplateSpeaker(),
        retriever=search,
        seed=1,
    )
    session.start()
    session.answer(Answer(text=INTRO))
    assert session.current.id == Q.id
    message = session.answer(Answer(text="热点商品过期后会并发回源"))
    return session, evaluator, message


def test_chunks_lead_to_missed_point_and_follow_up():
    session, evaluator, message = run_session([CHUNK])

    assert evaluator.calls[-1] == (Q.id, [CHUNK])
    assert message.action == "follow_up_missing"
    assert "互斥锁" in message.text
    assert session.decisions[-1]["action"] == "follow_up_missing"
    assert session.decisions[-1]["reason"] == "漏了要点「互斥锁」，针对追问"


def test_empty_chunks_do_not_add_missed_point():
    session, evaluator, message = run_session([])

    assert evaluator.calls[-1] == (Q.id, [])
    assert message.action != "follow_up_missing"
    assert session.decisions[-1]["action"] == "next"


def test_real_retrieval_chunk_reaches_chunk_aware_evaluator():
    session, evaluator, message = run_session_with_real_search()

    chunks = evaluator.calls[-1][1]
    assert chunks
    assert chunks[0].chunk_id == "java_backend/Redis.md#Redis#核心讲解"
    assert chunks[0].source == "knowledge_base/knowledge/java_backend/Redis.md"
    assert message.action == "follow_up_missing"
    assert session.decisions[-1]["reason"] == "漏了要点「互斥锁」，针对追问"
