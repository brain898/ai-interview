"""面试引擎单测。不调大模型：评估用占位评估器或手写的假评估器，措辞用模板。

运行：在 backend 目录下 python -m pytest -q
"""
from __future__ import annotations

import pytest

from app.evaluation.placeholder import KeywordEvaluator
from app.interview import rules
from app.interview.engine import InterviewSession, QuestionRecord
from app.interview.policy import decide
from app.interview.projects import extract_project_hooks
from app.interview.question_bank import QuestionBank
from app.interview.speaker import TemplateSpeaker
from app.schemas import Answer, FollowUp, Question, TurnEvaluation

BANK = QuestionBank.load()
INTRO = "我是软件工程专业大二学生，做过一个校园二手交易平台项目。"
OFF_TOPIC = "我们了解新一代青年如何弘扬奋斗精神，与两弹一星精神、载人航天精神。"

Q = Question(id="t-1", position="java_backend", type="tech", topic="集合框架", difficulty=2,
             question="HashMap 底层结构？", key_points=["数组", "红黑树"],
             follow_ups=[FollowUp(trigger=["红黑树"], question="为什么用红黑树？")])


def ev(overall=3.0, missed=None, keywords=None, off_topic=False, gave_up=False, hit=None):
    return TurnEvaluation(question_id="t-1", turn_index=1, scores={}, overall=overall,
                          missed_points=missed or [], keywords=keywords or [], hit_points=hit or [],
                          off_topic=off_topic, gave_up=gave_up)


class FixedEvaluator:
    """每一轮都给同一个分数、不漏要点，用来测升档。"""

    def __init__(self, overall: float):
        self.overall = overall

    def evaluate(self, question, answer, chunks):
        return TurnEvaluation(question_id=question.id, turn_index=0, scores={}, overall=self.overall)


def new_session(evaluator=None, **kw) -> InterviewSession:
    return InterviewSession(position="java_backend", bank=BANK, evaluator=evaluator or KeywordEvaluator(),
                            speaker=TemplateSpeaker(), seed=1, **kw)


# ---------------------------------------------------------------- 决策规则

def test_give_up_moves_on():
    d = decide(Q, ev(overall=1.0, gave_up=True), answer_text="不会", follow_ups_done=0, limit=2,
               used_follow_ups=set(), pulled_back=False)
    assert d.action == "next"


@pytest.mark.parametrize(("overall", "hit"), [(2.75, ["数组"]), (2.0, []), (1.75, ["数组"])])
def test_give_up_flag_alone_does_not_prevent_follow_up(overall, hit):
    d = decide(Q, ev(overall=overall, gave_up=True, hit=hit, missed=["红黑树"]),
               answer_text="细节记不清了", follow_ups_done=0, limit=2,
               used_follow_ups=set(), pulled_back=False)
    assert d.action == "follow_up_missing"


def test_trigger_word_uses_bank_follow_up():
    d = decide(Q, ev(), answer_text="底层是数组，长了变成红黑树", follow_ups_done=0, limit=2,
               used_follow_ups=set(), pulled_back=False)
    assert d.action == "follow_up_bank" and d.follow_up_text == "为什么用红黑树？"


def test_used_follow_up_not_repeated_then_missing_point():
    d = decide(Q, ev(missed=["红黑树"]), answer_text="红黑树", follow_ups_done=1, limit=2,
               used_follow_ups={"为什么用红黑树？"}, pulled_back=False)
    assert d.action == "follow_up_missing" and d.follow_up_text == "红黑树"


def test_limit_reached_moves_on():
    d = decide(Q, ev(missed=["红黑树"]), answer_text="数组", follow_ups_done=2, limit=2,
               used_follow_ups=set(), pulled_back=False)
    assert d.action == "next"


def test_off_topic_pulled_back_only_once():
    first = decide(Q, ev(off_topic=True), answer_text="我喜欢打篮球", follow_ups_done=0, limit=2,
                   used_follow_ups=set(), pulled_back=False)
    second = decide(Q, ev(off_topic=True), answer_text="我喜欢打篮球", follow_ups_done=1, limit=2,
                    used_follow_ups=set(), pulled_back=True)
    assert first.action == "pull_back" and second.action == "next"


def test_off_topic_after_pull_back_moves_on_even_with_missed_points():
    d = decide(Q, ev(off_topic=True, missed=["红黑树"]), answer_text="我喜欢打篮球", follow_ups_done=1,
               limit=3, used_follow_ups=set(), pulled_back=True)
    assert d.action == "next"


# ---------------------------------------------------------------- 跑题

def test_off_topic_self_intro_is_pulled_back_once():
    s = new_session()
    s.start()
    m1 = s.answer(Answer(text=OFF_TOPIC))
    assert m1.action == "pull_back" and m1.stage == "self_intro"
    assert "无关" in m1.text and "学校专业" in m1.text
    m2 = s.answer(Answer(text=INTRO))
    assert m2.stage == "project" and "没有回答" not in m2.text
    assert "校园二手交易平台" in s.project_hooks


def test_off_topic_self_intro_twice_moves_on_with_remark():
    s = new_session()
    s.start()
    s.answer(Answer(text=OFF_TOPIC))
    m = s.answer(Answer(text=OFF_TOPIC))
    assert m.stage == "project" and m.text.startswith("这个问题你没有回答")
    assert s.decisions[-2]["reason"] == "拉回后仍然跑题，进入项目深挖"


def test_off_topic_tech_answer_is_pulled_back_then_skipped():
    class LowScoreOffTopic(FixedEvaluator):
        def evaluate(self, question, answer, chunks):
            result = super().evaluate(question, answer, chunks)
            return result.model_copy(update={"off_topic": question.type == "tech"})

    s = new_session(LowScoreOffTopic(1.25))
    s.start()
    s.answer(Answer(text=INTRO))
    while s.stage != "tech":
        s.answer(Answer(text="跳过" if s.stage == "project" else "不会"))
    first_q = s.current.id
    m1 = s.answer(Answer(text=OFF_TOPIC))
    assert m1.action == "pull_back" and s.current.id == first_q
    assert "仍然" not in m1.text and "没有回答" not in m1.text
    m2 = s.answer(Answer(text=OFF_TOPIC))
    assert m2.action in ("ask", "next_stage") and s.current.id != first_q
    assert m2.text.startswith("这个问题你没有回答")


def test_explicit_give_up_with_off_topic_flag_moves_on_without_remark():
    class GaveUp(FixedEvaluator):
        def evaluate(self, question, answer, chunks):
            result = super().evaluate(question, answer, chunks)
            return result.model_copy(update={"gave_up": True, "off_topic": question.type == "tech"})

    s = new_session(GaveUp(1.0))
    s.start()
    s.answer(Answer(text=INTRO))
    while s.stage != "tech":
        s.answer(Answer(text="跳过" if s.stage == "project" else "不会"))
    msg = s.answer(Answer(text="不会"))
    assert msg.action == "ask"
    assert "没有回答" not in msg.text


def test_vague_but_technical_answer_is_not_off_topic():
    e = KeywordEvaluator(BANK.questions)
    q = next(q for q in BANK.questions if q.type == "tech")
    for text in ("大概跟性能有关系吧", "用 HashMap 存的", "跟缓存有关，具体我记不清"):
        assert not e.evaluate(q, Answer(text=text), []).off_topic, text
    behavior = next(q for q in BANK.questions if q.type == "behavior")
    assert not e.evaluate(behavior, Answer(text="我会先和队友沟通，弄清楚分歧在哪"), []).off_topic


# ---------------------------------------------------------------- 风格与难度

def test_start_tier_respects_user_style_not_history_count():
    assert rules.start_tier(0, False) == "probing"
    assert rules.start_tier(2, False) == "probing"
    assert rules.start_tier(5, False) == "probing"
    assert rules.start_tier(0, True) == "pressure"
    assert rules.start_tier(5, False, style="practice") == "friendly"


def test_core_question_gets_one_more_follow_up():
    assert rules.follow_up_limit("probing", core=True) == 3


def test_upgrade_after_three_good_answers_raises_difficulty_not_style():
    s = new_session(FixedEvaluator(4.5), style="standard", history_count=0)
    s.start()
    s.answer(Answer(text="我是软件工程大二学生"))
    s.answer(Answer(text="跳过"))  # 结束项目阶段（第 1 题）
    s.answer(Answer(text="场景回答"))  # 第 2 题
    s.answer(Answer(text="行为回答"))  # 第 3 题
    assert s.style == "standard"
    assert s.tier == "probing"
    assert s.difficulty == 2
    assert s.tier_trace[-1]["after_question"] == 3


def test_no_upgrade_and_no_downgrade_on_bad_answers():
    s = new_session(FixedEvaluator(2.0), history_count=1)
    s.start()
    s.answer(Answer(text=INTRO))
    for _ in range(4):
        s.answer(Answer(text="跳过" if s.stage == "project" else "一段回答"))
    assert s.style == "standard"
    assert s.difficulty == 2


# ---------------------------------------------------------------- 完整一场

def test_full_interview_reaches_end_in_stage_order():
    s = new_session()
    msg = s.start()
    assert msg.action == "open"
    msg = s.answer(Answer(text="我是软件工程大二学生，做过一个「校园二手交易平台」项目，用了 Spring Boot 和 Redis。"))
    assert msg.stage == "project"
    assert "校园二手交易平台" in s.project_hooks

    stages_seen, guard = [], 0
    while not msg.finished:
        stages_seen.append(msg.stage)
        reply = "跳过" if msg.stage == "project" else "不会"
        msg = s.answer(Answer(text=reply))
        guard += 1
        assert guard < 50
    order = [st for i, st in enumerate(stages_seen) if i == 0 or stages_seen[i - 1] != st]
    assert order == ["project", "scene", "behavior", "tech", "reverse_qa"]
    assert msg.action == "answer_reverse"
    tech = [r for r in s.records if r.stage == "tech"]
    assert len(tech) == 4 and len({r.question_id for r in tech}) == 4


def test_project_hooks_filter_school_stack_fillers_and_invented_names():
    intro = "浙江工商大学软件工程专业，会 Java、Spring Boot 和「Vue 3」，做过非常多的项目，也做过的一个项目。"
    keywords = ["浙江工商大学", "Spring Boot", "Java", "Vue 3", "非常多的", "的一个", "编造的项目平台"]
    assert extract_project_hooks(intro, keywords) == []
    assert extract_project_hooks("做了一个校园二手交易平台", []) == ["校园二手交易平台"]


def test_project_hooks_follow_intro_order_and_limit_to_three():
    intro = "做了一个校园二手交易平台，参与了「随手记」，也做了一个志愿报名网站和「第四个项目」。"
    assert extract_project_hooks(intro, ["志愿报名网站", "随手记", "校园二手交易平台"]) == [
        "校园二手交易平台", "随手记", "志愿报名网站",
    ]


def test_project_question_uses_hook_from_self_intro():
    s = new_session()
    s.start()
    msg = s.answer(Answer(text="我做过一个「校园二手交易平台」项目。"))
    assert msg.stage == "project"
    assert "校园二手交易平台" in msg.text


def test_follow_up_happens_then_moves_on():
    s = new_session()
    s.start()
    s.answer(Answer(text=INTRO))
    while s.stage != "tech":
        s.answer(Answer(text="跳过" if s.stage == "project" else "不会"))
    first_q = s.current.id
    msg = s.answer(Answer(text="跟哈希有点关系，但是我没说全，大概就这样吧这道题"))
    assert msg.action in ("follow_up_bank", "follow_up_missing")
    assert s.current.id == first_q


def test_weak_topics_are_preferred():
    s = new_session(weak_topics=["Redis"], pressure=True)
    s.start()
    s.answer(Answer(text="我是计算机专业学生，平时主要写基础练习。"))
    while s.stage != "tech":
        s.answer(Answer(text="跳过" if s.stage == "project" else "不会"))
    tech_topics = []
    while s.stage == "tech":
        tech_topics.append(s.current.topic)
        s.answer(Answer(text="不会"))
    assert "Redis" in tech_topics


def test_bank_loads_and_ids_unique():
    assert len(BANK.questions) >= 20
    for pos in ("java_backend", "web_frontend"):
        for t in ("tech", "project", "scene"):
            assert any(q.position == pos and q.type == t for q in BANK.questions), (pos, t)
    assert any(q.type == "behavior" for q in BANK.questions)


@pytest.mark.parametrize(("turn_scores", "score"), [([], 0.0), ([4.0], 4.0), ([4, 2], 3.3), ([4, 1, 3], 3.3)])
def test_question_score_weights_main_answer_and_follow_up_average(turn_scores, score):
    assert QuestionRecord("t-1", "tech", "集合框架", turn_scores=turn_scores).score == score


def test_follow_up_does_not_reask_hit_or_asked_points():
    """第一轮答到了「数组」，追问轮答偏了，也不能再追问「数组」；同一个遗漏要点只追问一次。"""
    q = Question(id="x-1", position="java_backend", type="tech", topic="集合框架", difficulty=1,
                 question="HashMap 底层结构？", key_points=["数组", "红黑树", "扩容"])
    s = new_session(pressure=True)  # 压力档追问上限 3
    s.start()
    s.answer(Answer(text=INTRO))
    s._start_question(q, "tech")
    m1 = s.answer(Answer(text="底层是数组，具体的我再想想"))
    assert m1.action == "follow_up_missing" and "红黑树" in m1.text
    m2 = s.answer(Answer(text="嗯这个我说不太上来，大概跟性能有关系吧"))
    assert m2.action == "follow_up_missing" and "扩容" in m2.text
    m3 = s.answer(Answer(text="嗯这个我说不太上来，大概跟性能有关系吧"))
    assert m3.action in ("ask", "next_stage")  # 要点都追问过了，换题
