"""项目追问试点：题卡索引、选题约束和本轮评分输入。"""
from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from app import llm
from app.evaluation.placeholder import KeywordEvaluator
from app.interview import rules
from app.interview.engine import InterviewSession
from app.interview.question_bank import QuestionBank
from app.interview.speaker import TemplateSpeaker
from app.rag.project_questions import (
    DIMENSION,
    MODEL,
    Candidate,
    ContextTurn,
    Entry,
    ProjectQuestionError,
    QuestionIndex,
    SelectedQuestion,
    entries_for,
    load_rubrics,
    next_project_turn,
    project_query,
    select_question,
    topic_reference,
)
from app.schemas import Answer, Question

BANK = QuestionBank.load()
RUBRICS = load_rubrics(BANK)
INTRO = "我的商品详情加了 Redis，热点商品过期时我用锁做重建。"
RECENT = "我已经说明过，热门商品只让拿到锁的那个请求回源。"
WAIT = {
    "question_id": "java-tech-006",
    "follow_up_index": 1,
    "point_id": "cache_wait",
    "quote_from": "intro",
    "student_quote": "热点商品过期时我用锁做重建",
    "question": "你们的其他请求没拿到重建锁时怎么处理？",
}
WAIT_CANDIDATE = Candidate(BANK.by_id["java-tech-006"], 1, 0.9)


def _unit(index: int) -> list[float]:
    vector = [0.0] * DIMENSION
    vector[index] = 1.0
    return vector


UNIT = _unit(0)
OTHER = _unit(1)


@pytest.fixture(scope="module")
def index() -> QuestionIndex:
    """只让 Redis 的复合追问得 1 分，其余题卡同分。"""
    rows = entries_for(BANK)
    vectors = [
        UNIT if row.question_id == "java-tech-006" and row.follow_up_index == 1 else OTHER
        for row in rows
    ]
    return QuestionIndex(BANK, rows, vectors)


def ask_returning(selection: dict | None):
    def ask(messages):
        return {"selection": selection}

    return ask


# ---------------------------------------------------------------- 题卡索引

def test_entries_cover_all_tech_and_scene_questions():
    rows = entries_for(BANK)

    assert len(rows) == 155
    assert sum(row.follow_up_index is None for row in rows) == 76
    assert sum(row.follow_up_index is not None for row in rows) == 79
    assert {row.position for row in rows} == {"java_backend", "web_frontend"}
    assert {BANK.by_id[row.question_id].type for row in rows} == {"tech", "scene"}

    target = next(row for row in rows
                  if row.question_id == "java-tech-006" and row.follow_up_index == 1)
    parent = BANK.by_id["java-tech-006"]
    assert "Redis" in target.text
    assert parent.question in target.text
    assert parent.follow_ups[1].question in target.text
    assert "父题：" in target.text and "追问：" in target.text


def test_topic_reference_is_exact_and_complete():
    expected = {"核心讲解", "常见误区", "优秀回答范例", "打分要点"}
    for question in BANK.questions:
        if question.type in ("tech", "scene"):
            assert set(topic_reference(question.position, question.topic)) == expected

    assert topic_reference("web_frontend", "Redis") == {}
    assert topic_reference("java_backend", "redis") == {}
    assert topic_reference("../java_backend", "Redis") == {}


def test_search_deduplicates_cards_and_keeps_matched_follow_up(index):
    query = project_query(INTRO, "")
    ranked = index.search("java_backend", query, mode="all_vector", query_vector=UNIT)

    assert len(ranked) == 5
    assert len({hit.question.id for hit in ranked}) == 5
    assert ranked[0].question.id == "java-tech-006"
    assert ranked[0].matched_follow_up == 1
    assert all(hit.question.position == "java_backend" for hit in ranked)
    assert all(hit.question.type in ("tech", "scene") for hit in ranked)

    excluded = index.search("java_backend", query, mode="all_vector",
                            query_vector=UNIT, exclude=["java-tech-006"])
    assert all(hit.question.id != "java-tech-006" for hit in excluded)

    main_only = index.search("java_backend", query, mode="main_vector", query_vector=UNIT)
    assert all(hit.matched_follow_up is None for hit in main_only)


def test_search_validates_mode_vector_and_query(index):
    with pytest.raises(ValueError):
        index.search("java_backend", INTRO, mode="unknown")
    with pytest.raises(ProjectQuestionError):
        index.search("java_backend", INTRO, mode="all_vector", query_vector=[1.0])
    assert index.search("java_backend", "  ", mode="all_vector", query_vector=UNIT) == []
    assert index.search("java_backend", INTRO, mode="all_vector",
                        query_vector=UNIT, top_k=0) == []
    assert index.search("unknown", INTRO, mode="all_vector", query_vector=UNIT) == []


def test_lexical_search_finds_redis_card(index):
    ranked = index.search("java_backend", "商品详情 Redis 热点商品过期 锁 重建", mode="lexical")
    assert "java-tech-006" in [hit.question.id for hit in ranked]


def test_bm25_and_rerank_combine_both_signals():
    lexical = Question(
        id="test-lexical", position="java_backend", type="tech", topic="Redis",
        difficulty=1, question="热点商品过期后怎样合并重建请求",
    )
    dense = Question(
        id="test-dense", position="java_backend", type="tech", topic="并发",
        difficulty=1, question="线程池参数如何设置",
    )
    bank = QuestionBank([lexical, dense])
    entries = [
        Entry(lexical.id, lexical.position, None, f"{lexical.topic}\n{lexical.question}"),
        Entry(dense.id, dense.position, None, f"{dense.topic}\n{dense.question}"),
    ]
    query = "热点商品过期后 合并 重建"
    custom = QuestionIndex(bank, entries, [OTHER, UNIT])

    dense_hits = custom.search("java_backend", query, mode="all_vector", query_vector=UNIT)
    assert [hit.question.id for hit in dense_hits] == [dense.id, lexical.id]

    bm25_hits = custom.search("java_backend", query, mode="bm25")
    assert [hit.question.id for hit in bm25_hits] == [lexical.id]

    reranked = custom.search("java_backend", query, mode="bm25_rerank", query_vector=UNIT)
    assert [hit.question.id for hit in reranked] == [lexical.id, dense.id]
    assert all(hit.question.position == "java_backend" for hit in reranked)

    fused = custom.search("java_backend", query, mode="rrf", query_vector=UNIT)
    assert [hit.question.id for hit in fused] == [lexical.id, dense.id]


def test_index_build_load_and_stale_fingerprint(index, tmp_path):
    path = tmp_path / "question-index.json"
    built = QuestionIndex.build(BANK, path, lambda batch: [OTHER for _ in batch])

    assert len(built.entries) == 155
    assert not list(tmp_path.glob("*.building"))
    loaded = QuestionIndex.load(BANK, path)
    assert loaded.entries == built.entries
    assert loaded.vectors == built.vectors

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["model"] == MODEL
    assert len(payload["vectors"]) == 155
    payload["fingerprint"] = "changed"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ProjectQuestionError):
        QuestionIndex.load(BANK, path)


# ---------------------------------------------------------------- 评分映射

def test_redis_composite_follow_up_has_two_scoped_points():
    redis_points = {
        (rubric.follow_up_index, rubric.point_id): rubric
        for rubric in RUBRICS
        if rubric.question_id == "java-tech-006"
    }
    wait = redis_points[(1, "cache_wait")]
    recheck = redis_points[(1, "cache_recheck")]

    assert wait.original == BANK.by_id["java-tech-006"].follow_ups[1].question
    assert recheck.original == wait.original
    assert wait.key_points == ("其他请求限时等待结果，并交代超时处理",)
    assert recheck.key_points == ("锁内二次检查缓存，避免前一个请求回填后重复回源",)
    assert wait.evidence != recheck.evidence
    assert all(chunk.position == "java_backend" and chunk.topic == "Redis"
               for chunk in (*wait.evidence, *recheck.evidence))


def test_rubric_rejects_changed_original_or_missing_excerpt(tmp_path):
    data = json.loads((Path(__file__).resolve().parents[2] / "knowledge_base"
                       / "project_follow_up_rubrics.json").read_text(encoding="utf-8"))
    changed_original = [dict(item) for item in data]
    changed_original[0]["original"] += "（已改动）"
    path = tmp_path / "changed-original.json"
    path.write_text(json.dumps(changed_original, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ProjectQuestionError):
        load_rubrics(BANK, path)

    changed_evidence = [dict(item) for item in data]
    changed_evidence[0]["evidence"] = [["核心讲解", "不存在的原文"]]
    path = tmp_path / "changed-evidence.json"
    path.write_text(json.dumps(changed_evidence, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ProjectQuestionError):
        load_rubrics(BANK, path)


# ---------------------------------------------------------------- 选题与引用

def test_selection_uses_only_the_chosen_point():
    captured = []

    def ask(messages):
        captured.append(messages)
        return {"selection": WAIT}

    selected = select_question([WAIT_CANDIDATE], RUBRICS, INTRO, ask=ask)

    assert isinstance(selected, SelectedQuestion)
    assert selected.question.id == "java-tech-006"
    assert selected.question.question == WAIT["question"]
    assert selected.question.key_points == ["其他请求限时等待结果，并交代超时处理"]
    assert "二次检查" not in selected.question.key_points[0]
    assert selected.question.follow_ups == []
    assert BANK.by_id["java-tech-006"].follow_ups
    assert selected.rubric.point_id == "cache_wait"
    assert selected.rubric.original == BANK.by_id["java-tech-006"].follow_ups[1].question
    assert all(chunk.position == "java_backend" and chunk.topic == "Redis"
               for chunk in selected.reference)
    assert {chunk.section for chunk in selected.reference} == {
        "核心讲解", "常见误区", "优秀回答范例", "打分要点",
    }
    assert "key_points" not in json.dumps(captured, ensure_ascii=False)
    assert WAIT["quote_from"] in json.dumps(captured, ensure_ascii=False)

    record = selected.record()
    assert record["original_question"] == BANK.by_id["java-tech-006"].follow_ups[1].question
    assert record["spoken_question"] == WAIT["question"]
    assert record["point_id"] == "cache_wait"
    assert record["key_points"] == selected.question.key_points


def test_selection_accepts_a_recent_answer_quote():
    selection = WAIT | {
        "quote_from": "recent",
        "student_quote": "热门商品只让拿到锁的那个请求回源",
    }
    selected = select_question([WAIT_CANDIDATE], RUBRICS, "另一个项目介绍",
                               RECENT, ask=ask_returning(selection))
    assert selected is not None
    assert selected.quote_from == "recent"
    assert selected.student_quote in RECENT


def test_history_is_context_only_and_never_quoted(index):
    history = (
        ContextTurn("interviewer", "热门商品缓存过期时该怎么处理？"),
        ContextTurn("student", "我用 Redis 做了缓存，并用锁做重建。"),
    )
    captured = []

    def ask(messages):
        captured.append(messages)
        return {"selection": WAIT}

    selected = select_question([WAIT_CANDIDATE], RUBRICS, INTRO, "它目前还会抖动",
                               history=history, ask=ask)

    assert selected is not None
    payload = json.loads(captured[0][1]["content"])
    assert payload["history"] == [
        {"role": "interviewer", "text": history[0].text},
        {"role": "student", "text": history[1].text},
    ]
    assert history[0].text in project_query(INTRO, "它目前还会抖动", history)
    assert "history 是更早的对话" in captured[0][0]["content"]
    # 历史只帮助理解指代，学生引文仍必须来自 intro 或 recent。
    assert select_question([WAIT_CANDIDATE], RUBRICS, INTRO, "它目前还会抖动",
                           history=history, ask=ask_returning(
                               WAIT | {"quote_from": "intro",
                                       "student_quote": history[1].text}
                           )) is None

    encoded = []

    def encoder(texts):
        encoded.append(texts)
        return [UNIT]

    selected = next_project_turn(
        index, RUBRICS, position="java_backend", intro=INTRO, recent="它目前还会抖动",
        project="商品详情", exclude=set(), difficulty=(1, 2), encoder=encoder,
        history=history, ask=ask_returning(WAIT), rng=random.Random(1),
    )
    assert isinstance(selected, SelectedQuestion)
    assert history[0].text in encoded[0][0]


def test_unselectable_cards_are_not_sent_to_selector():
    captured = []

    def ask(messages):
        captured.append(messages)
        return {"selection": WAIT}

    missing_topic = BANK.by_id["java-tech-001"].model_copy(update={"topic": "不存在的考点"})
    no_rubric = Candidate(missing_topic, None, 0.8)
    selected = select_question([no_rubric, WAIT_CANDIDATE], RUBRICS, INTRO, ask=ask)

    assert selected is not None
    payload = json.loads(captured[0][1]["content"])
    assert [card["question_id"] for card in payload["cards"]] == ["java-tech-006"]


def test_main_question_uses_bank_points_and_exact_topic_without_manual_mapping():
    question = BANK.by_id["java-tech-001"]
    candidate = Candidate(question, None, 0.8)
    rubrics = [r for r in RUBRICS if r.question_id != question.id]
    intro = "我负责缓存，使用 HashMap 保存了项目里的临时结果。"
    choice = {
        "question_id": question.id, "follow_up_index": None, "point_id": "main",
        "quote_from": "intro", "student_quote": "使用 HashMap 保存了项目里的临时结果",
        "question": "你们用的 HashMap 底层结构是什么？",
    }
    selected = select_question([candidate], rubrics, intro, ask=ask_returning(choice))
    assert selected is not None
    assert selected.question.key_points == question.key_points
    assert all(c.position == question.position and c.topic == question.topic for c in selected.reference)
    assert {c.section for c in selected.reference} == {"核心讲解", "常见误区", "优秀回答范例", "打分要点"}


def test_unmapped_follow_up_uses_verbatim_topic_scoring_points():
    question = BANK.by_id["java-tech-001"]
    rubrics = [r for r in RUBRICS if r.question_id != question.id]
    intro = "项目用 HashMap 保存了临时结果。"
    scoring = topic_reference(question.position, question.topic)["打分要点"].text
    quote = scoring.splitlines()[0].strip().lstrip("-* ").strip()[:40]
    choice = {
        "question_id": question.id, "follow_up_index": 0, "point_id": "follow_up",
        "quote_from": "intro", "student_quote": "项目用 HashMap 保存了临时结果",
        "question": "你们为什么选择 HashMap？", "scoring_quotes": [quote],
    }
    selected = select_question([Candidate(question, 0, 0.8)], rubrics, intro,
                               ask=ask_returning(choice))
    assert selected is not None
    assert selected.question.key_points == [quote]
    assert quote in scoring
    choice["scoring_quotes"] = ["知识库中不存在的评分标准"]
    assert select_question([Candidate(question, 0, 0.8)], rubrics, intro,
                           ask=ask_returning(choice)) is None


@pytest.mark.parametrize("edit", [
    {"question_id": "java-tech-005"},
    {"follow_up_index": 0},
    {"follow_up_index": True},
    {"follow_up_index": 2},
    {"follow_up_index": None},
    {"point_id": "cache_stampede"},
    {"point_id": "unknown"},
    {"quote_from": "recent"},
    {"quote_from": "other"},
    {"student_quote": "项目采用了二段锁"},
    {"student_quote": "热点"},
    {"question": "你们怎么判断？为什么？"},
    {"question": "你们怎么判断"},
    {"question": "第一行？\n第二行？"},
    {"question": "问" * 181 + "？"},
])
def test_selection_rejects_out_of_contract_answers(edit):
    assert select_question([WAIT_CANDIDATE], RUBRICS, INTRO,
                           ask=ask_returning(WAIT | edit)) is None


def test_selection_returns_none_when_model_has_no_choice_or_fails():
    assert select_question([WAIT_CANDIDATE], RUBRICS, INTRO,
                           ask=ask_returning(None)) is None
    assert select_question([WAIT_CANDIDATE], RUBRICS, INTRO,
                           ask=lambda messages: {"unexpected": True}) is None

    def failed(messages):
        raise llm.LLMError("出题服务暂时不可用")

    assert select_question([WAIT_CANDIDATE], RUBRICS, INTRO, ask=failed) is None


def test_used_point_does_not_hide_its_sibling():
    used = [("java-tech-006", 1, "cache_wait")]
    assert select_question([WAIT_CANDIDATE], RUBRICS, INTRO, used_points=used,
                           ask=ask_returning(WAIT)) is None

    recheck = WAIT | {
        "point_id": "cache_recheck",
        "question": "拿到锁后还需要再读一次缓存吗？",
    }
    selected = select_question([WAIT_CANDIDATE], RUBRICS, INTRO, used_points=used,
                               ask=ask_returning(recheck))
    assert selected is not None
    assert selected.rubric.point_id == "cache_recheck"
    assert selected.rubric.original == BANK.by_id["java-tech-006"].follow_ups[1].question


# ---------------------------------------------------------------- 引擎交接

def test_next_project_turn_and_template_fallbacks(index):
    selected = next_project_turn(
        index, RUBRICS, position="java_backend", intro=INTRO, recent="",
        project="商品详情", exclude=set(), difficulty=(1, 2), encoder=lambda _: [UNIT],
        ask=ask_returning(WAIT), rng=random.Random(1),
    )
    assert isinstance(selected, SelectedQuestion)
    assert selected.rubric.point_id == "cache_wait"

    hybrid = next_project_turn(
        index, RUBRICS, position="java_backend", intro=INTRO, recent="",
        project="商品详情", exclude=set(), difficulty=(1, 2), encoder=lambda _: [UNIT],
        ask=ask_returning(WAIT), rng=random.Random(1), mode="bm25_rerank",
    )
    assert isinstance(hybrid, SelectedQuestion)

    fused = next_project_turn(
        index, RUBRICS, position="java_backend", intro=INTRO, recent="",
        project="商品详情", exclude=set(), difficulty=(1, 2), encoder=lambda _: [UNIT],
        ask=ask_returning(WAIT), rng=random.Random(1), mode="rrf",
    )
    assert isinstance(fused, SelectedQuestion)

    degraded = next_project_turn(
        index, RUBRICS, position="java_backend", intro=INTRO, recent="",
        project="商品详情", exclude=set(), difficulty=(1, 2),
        encoder=lambda _: (_ for _ in ()).throw(ProjectQuestionError("编码失败")),
        ask=ask_returning(WAIT), rng=random.Random(1),
    )
    assert isinstance(degraded, SelectedQuestion)

    for ask, encoder in [
        (ask_returning(None), lambda _: [UNIT]),
        (ask_returning(WAIT | {"question_id": "fe-tech-029"}), lambda _: [UNIT]),
        (lambda messages: (_ for _ in ()).throw(llm.LLMError("失败")), lambda _: [UNIT]),
    ]:
        fallback = next_project_turn(
            index, RUBRICS, position="java_backend", intro=INTRO, recent="",
            project="商品详情", exclude=set(), difficulty=(1, 2),
            encoder=encoder, ask=ask, rng=random.Random(1),
        )
        assert isinstance(fallback, Question)
        assert fallback.type == "project"
        assert fallback.id in {question.id for question in BANK.questions}
        assert "{project}" not in fallback.question
        assert "商品详情" in fallback.question


def test_project_turn_uses_template_when_nothing_was_said(index):
    calls = []

    def encoder(texts):
        calls.append(texts)
        raise ProjectQuestionError("空查询不应编码")

    fallback = next_project_turn(
        index, RUBRICS, position="java_backend", intro="", recent="",
        project="商品详情", exclude=set(), difficulty=(1, 2), encoder=encoder,
        ask=lambda messages: pytest.fail("空查询不应调用选题模型"),
        rng=random.Random(1),
    )
    assert isinstance(fallback, Question)
    assert fallback.type == "project"
    assert calls == []


def test_scoped_point_reaches_existing_evaluator():
    selected = select_question([WAIT_CANDIDATE], RUBRICS, INTRO, ask=ask_returning(WAIT))
    assert isinstance(selected, SelectedQuestion)

    real = KeywordEvaluator(BANK.questions)
    captured = []

    class CaptureEvaluator:
        def evaluate(self, question, answer, chunks):
            captured.append((question, answer, chunks))
            return real.evaluate(question, answer, chunks)

    project_stage = next(i for i, (name, _, _) in enumerate(rules.STAGES)
                         if name == "project")

    for response, should_hit in [
        ("其他请求限时等待结果，超过上限就返回稍后重试，不走无上限回源。", True),
        ("拿到锁之后二次检查缓存，避免前一个线程回填以后重复查数据库。", False),
    ]:
        session = InterviewSession(
            position="java_backend", bank=BANK, evaluator=CaptureEvaluator(),
            speaker=TemplateSpeaker(), seed=9,
        )
        session.start()
        session.stage_index = project_stage
        session.stage_asked = 1
        session._start_question(selected.question, "project", list(selected.reference))
        message = session._emit("ask", question_text=session.current.question)
        session.answer(Answer(text=response))

        assert message.text == WAIT["question"]
        assert captured[-1][0].question == message.text
        assert captured[-1][0].key_points == selected.question.key_points
        assert captured[-1][2] == list(selected.reference)
        assert bool(session.evaluations[-1].hit_points) is should_hit
        assert session.evaluations[-1].question_id == "java-tech-006"
