"""面试引擎：一场模拟面试的状态机。

新版标准流程（schema_version = 2）：
    自我介绍 -> 项目深挖（有边界的连续对话）-> 场景延伸 -> 行为考察 -> 技术考察（4 题）-> 候选人反问 -> 报告

一轮的流程：
    学生回答 -> 组装本轮真实问句上下文 -> 知识库检索 -> 逐题评估
             -> 规则决策（项目深挖状态机 / 通用追问策略）
             -> 面试官措辞（按所选风格：练习 / 标准 / 压力）-> 返回给前端

题库、评估器、措辞器、知识库检索器和项目题卡检索器都通过构造参数传入，单测可替换。
项目环节先尝试题卡检索；没有命中时退回 `project_dive` 生成的项目深挖问题。
兼容旧快照（schema_version = 1）：沿用旧阶段顺序恢复，不套用新下标。
"""
from __future__ import annotations

import inspect
import logging
import random
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from threading import Lock
from typing import Callable, Protocol

from ..asr import analyze_expression
from ..rag.knowledge import TOPIC_SECTIONS, read_topic
from ..rag.project_questions import ContextTurn, SelectedQuestion
from ..schemas import (
    Answer,
    Chunk,
    EvalContext,
    InterviewerMessage,
    PriorQA,
    ProjectState,
    Question,
    ResumeProfile,
    TurnEvaluation,
)
from . import rules
from .policy import decide
from .project_dive import (
    has_substantive_project_detail,
    init_project_state,
    is_no_experience_answer,
    next_project_question,
    pick_adapted_behavior_question,
    pick_adapted_scene_question,
    should_stop_project_dive,
    update_project_state,
)
from .projects import extract_project_hooks
from .question_bank import QuestionBank
from .speaker import SpeakContext, TemplateSpeaker
from .tech_selector import pick_tech_question

logger = logging.getLogger(__name__)
log = logger


class Evaluator(Protocol):
    def evaluate(self, question: Question, answer: Answer, chunks: list[Chunk],
                 context: EvalContext | None = None) -> TurnEvaluation: ...


class Speaker(Protocol):
    def say(self, ctx: SpeakContext) -> str: ...


Retriever = Callable[[str, str, int], list[Chunk]]
RETRIEVE_TOP_K = 4
KnowledgeReader = Callable[[str, str], dict[str, Chunk]]
ProjectRetriever = Callable[..., SelectedQuestion | Question | None]

SELF_INTRO = Question(
    id="self_intro", position="common", type="behavior", topic="自我介绍",
    difficulty=1, question="请做一个简单的自我介绍",
    key_points=["学校专业", "做过的项目或经历", "个人负责的部分和结果", "求职方向"],
)
SELF_INTRO_PULL_BACK = "请做一个自我介绍，讲清学校专业、做过的项目或经历、你负责的部分和结果"
OFF_TOPIC_NOTE = (
    "候选人被拉回后仍然答非所问。先用一句话点明上一个问题没有回答，不展开；"
    "下面要问的是另一道题，不要说「换个问法」「换个角度」"
)


@dataclass
class QuestionRecord:
    """一道主问题（含其追问）的全过程。"""
    question_id: str
    stage: str
    topic: str
    question: str = ""
    turn_scores: list[float] = field(default_factory=list)
    follow_ups: int = 0
    hit_points: set[str] = field(default_factory=set)      # 这道题各轮累计答到的要点
    asked_points: set[str] = field(default_factory=set)    # 已经针对追问过的遗漏要点
    selection_source: str = ""                             # 选题来源类别
    selection_reason: str = ""                             # 简短选择理由

    @property
    def score(self) -> float:
        return round(rules.group_score(self.turn_scores), 2)


def _call_evaluator(evaluator: Evaluator, question: Question, answer: Answer,
                    chunks: list[Chunk], context: EvalContext | None) -> TurnEvaluation:
    """兼容接收 3 参数的旧评估器替身与接收 context 的新评估器。"""
    fn = evaluator.evaluate
    try:
        sig = inspect.signature(fn)
        params = sig.parameters
        accepts_ctx = "context" in params or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        )
    except (TypeError, ValueError):
        accepts_ctx = True
    if accepts_ctx:
        return fn(question, answer, chunks, context=context)
    return fn(question, answer, chunks)


@dataclass
class InterviewSession:
    position: str
    bank: QuestionBank
    evaluator: Evaluator
    speaker: Speaker
    knowledge_reader: KnowledgeReader = read_topic
    project_retriever: ProjectRetriever | None = None
    retriever: Retriever | None = None
    history_count: int = 0                 # 同用户同岗位历史完成次数，只影响起始难度，不切换压力面
    pressure: bool = False                 # 旧参数兼容；style 显式传入时优先使用 style
    style: str | None = None               # practice / standard / pressure
    weak_topics: list[str] = field(default_factory=list)   # 历史薄弱考点
    resume_profile: ResumeProfile | None = None            # 已确认的脱敏简历结构
    stages: list[tuple[str, str | None, int]] | None = None
    schema_version: int = rules.SCHEMA_VERSION
    seed: int | None = None

    session_id: str = field(default_factory=lambda: "s_" + uuid.uuid4().hex[:12])
    created_at: str = field(default_factory=lambda: datetime.now().astimezone().isoformat(timespec="seconds"))
    tier: str = "probing"
    difficulty: int = 1
    stage_index: int = 0
    stage_asked: int = 0
    current: Question | None = None
    finished: bool = False
    turns: list[dict] = field(default_factory=list)
    evaluations: list[TurnEvaluation] = field(default_factory=list)
    records: list[QuestionRecord] = field(default_factory=list)
    tier_trace: list[dict] = field(default_factory=list)
    decisions: list[dict] = field(default_factory=list)
    project_hooks: list[str] = field(default_factory=list)
    project_state: ProjectState | None = None

    _asked: set[str] = field(default_factory=set)
    _used_follow_ups: set[str] = field(default_factory=set)
    _used_tech_topics: set[str] = field(default_factory=set)
    _pulled_back: bool = False
    _hint_given: bool = False
    _current_project_angle: str = ""
    _intro_text: str = ""
    _self_intro: str = ""                  # 兼容旧快照与旧的续面逻辑
    _rng: random.Random = field(default_factory=random.Random)
    _knowledge_reference: list[Chunk] = field(default_factory=list)
    _project_reference: list[Chunk] | None = None
    _used_project_points: list[tuple[str, int | None, str]] = field(default_factory=list)
    _current_project_card: dict | None = None
    _pending_project_reference: list[Chunk] | None = None
    lock: Lock = field(default_factory=Lock, init=False, repr=False, compare=False)

    def __post_init__(self):
        if self.seed is not None:
            self._rng = random.Random(self.seed)
        if self.stages is None:
            self.stages = list(rules.STAGES)
        resolved_style = rules.resolve_style(style=self.style, pressure=self.pressure)
        self.style = resolved_style
        self.pressure = resolved_style == "pressure"
        self.tier = rules.style_to_tier(resolved_style)
        self.difficulty = rules.start_difficulty(self.history_count, resolved_style)
        style_label = rules.STYLE_LABELS.get(resolved_style, resolved_style)
        reason = f"选择{style_label}（该岗位已练 {self.history_count} 次，起始难度 {self.difficulty} 档）"
        self.tier_trace.append({
            "after_question": 0,
            "tier": self.tier,
            "style": resolved_style,
            "difficulty": self.difficulty,
            "reason": reason,
        })

    # ------------------------------------------------------------------ 对外方法

    def start(self) -> InterviewerMessage:
        self.current = SELF_INTRO
        self.stage_asked = 1
        return self._emit("open")

    def answer(self, ans: Answer) -> InterviewerMessage:
        if self.finished:
            raise RuntimeError("面试已经结束")
        if self.current is None:
            raise RuntimeError("还没开始，请先调用 start()")

        # 评分看校对后的回答，语速和口头禅只看实际说过的部分。
        asr = ans.asr if ans.input_type == "voice" else None
        duration = ans.duration_sec if asr else None
        stats = analyze_expression(asr.raw_text if asr else ans.text, duration)
        actual_question = self._last_interviewer_question()
        turn = {
            "role": "student",
            "text": ans.text,
            "input_type": ans.input_type,
            "duration_sec": duration,
            "question_id": self.current.id,
            "asked_question": actual_question,
            "expression_stats": stats.model_dump(),
        }
        if asr:
            turn["asr"] = asr.model_dump()

        stage = self.stage
        if stage == "reverse_qa":
            self.turns.append(turn)
            self.finished = True
            return self._emit("answer_reverse", reverse_question=ans.text, finished=True)

        # 项目阶段的纯经历确认轮（如声明无项目/课设/练习，或仅选定待聊项目）保留对话，不参与计分与评估
        if (
            stage == "project"
            and self.current.type == "project"
            and self.schema_version >= 2
            and self._is_experience_confirmation_turn(ans.text)
        ):
            turn["scored"] = False
            self.turns.append(turn)
            return self._handle_project_confirmation_turn(ans, elapsed_delta_sec=stats.duration_sec)

        eval_ctx = self._build_eval_context(actual_question)
        chunks = self._retrieve(stage, ans.text, actual_question)
        if chunks:
            turn["references"] = [c.chunk_id for c in chunks]
        ev = _call_evaluator(self.evaluator, self.current, ans, chunks, eval_ctx)
        if not ev.asked_question:
            ev = ev.model_copy(update={"asked_question": actual_question})
        self.turns.append(turn)
        self.evaluations.append(ev)

        if stage == "self_intro":
            return self._handle_self_intro(ans, ev)

        if stage == "project" and self.current.type == "project" and self.schema_version >= 2:
            return self._handle_project_turn(ans, ev, elapsed_delta_sec=stats.duration_sec)

        return self._handle_standard_turn(ans, ev)

    def finish_early(self) -> InterviewerMessage:
        if self.finished:
            raise RuntimeError("面试已经结束")
        if not any(r.turn_scores for r in self.records):
            raise ValueError("请至少回答一道面试题后再结束")
        question_id = self.current.id if self.current else ""
        while self.records and not self.records[-1].turn_scores:
            self.records.pop()
        if self.stage == "project" and self.project_state is not None and not self.project_state.stop_reason:
            self.project_state.stop_reason = "候选人提前结束"
        self.finished = True
        self.current = None
        self.decisions.append({"question_id": question_id, "action": "end", "reason": "学生提前结束"})
        return self._emit("end", finished=True)

    # ------------------------------------------------------------------ 各阶段处理

    def _handle_self_intro(self, ans: Answer, ev: TurnEvaluation) -> InterviewerMessage:
        # 自我介绍不追问，但跑题拉回一次；拉回后仍跑题，点明一句后进入下一环节（项目深挖或旧版技术题）
        if ev.off_topic and not self._pulled_back:
            self._pulled_back = True
            self.decisions.append({"question_id": SELF_INTRO.id, "action": "pull_back",
                                   "reason": "自我介绍跑题，拉回"})
            return self._emit("pull_back", question_text=SELF_INTRO_PULL_BACK)

        next_stage_name = self.stages[min(self.stage_index + 1, len(self.stages) - 1)][0]
        if ev.off_topic:
            next_label = rules.STAGE_NAMES.get(next_stage_name, next_stage_name)
            self.decisions.append({"question_id": SELF_INTRO.id, "action": "next",
                                   "reason": f"拉回后仍然跑题，进入{next_label}"})

        self._intro_text = ans.text
        self._self_intro = ans.text
        self.project_hooks = extract_project_hooks(ans.text, ev.keywords)
        if self.schema_version >= 2:
            self.project_state = init_project_state(
                ans.text, ev.keywords, self.resume_profile, self.position
            )
            if self.project_state.candidate_projects:
                self.project_hooks = list(self.project_state.candidate_projects)
            elif self.project_state.selected_project:
                self.project_hooks = [self.project_state.selected_project]
        return self._advance(note=OFF_TOPIC_NOTE if ev.off_topic else "")

    def _is_experience_confirmation_turn(self, text: str) -> bool:
        """判断当前项目轮次是否属于经历确认（不参与评分、评价及薄弱点计算）。"""
        state = self.project_state
        if state is None:
            return False
        cleaned = (text or "").strip()
        if not cleaned:
            return False
        if any(s in cleaned for s in ("跳过", "换个话题", "换下一题", "不想聊这个", "先跳过",
                                      "直接下一个", "不用聊项目", "略过")):
            return False
        if self._current_project_angle == "coursework_probe" and state.source == "coursework" and not state.selected_project:
            if is_no_experience_answer(cleaned):
                return True
            if not has_substantive_project_detail(cleaned):
                if extract_project_hooks(cleaned, []):
                    return True
        if self._current_project_angle == "confirm_project" and state.needs_confirmation:
            if not has_substantive_project_detail(cleaned):
                return True
        return False

    def _handle_project_confirmation_turn(self, ans: Answer, elapsed_delta_sec: float) -> InterviewerMessage:
        """处理不计分的经历确认轮次，并将接下来的假设题或首个实质项目问句设为计分主问。"""
        rec = self.records[-1]
        state = self.project_state
        assert state is not None

        _, _, entered_hyp = update_project_state(
            state, ans.text, self.resume_profile, elapsed_delta_sec,
            current_angle=self._current_project_angle,
        )
        angle, next_q = next_project_question(
            state, self.resume_profile, self.position, self.style or "standard", is_opening=False
        )
        state.questions_asked += 1
        if angle not in state.asked_angles:
            state.asked_angles.append(angle)
        self._current_project_angle = angle

        # 经历确认轮次不计入 follow_ups 和 turn_scores；下一句实质问题成为本题首个计分主问
        if not rec.turn_scores:
            rec.question = next_q
            if entered_hyp:
                rec.selection_source = "project_hypothetical"
                rec.selection_reason = "无项目经历，使用岗位假设场景考察"
            elif state.selected_project:
                rec.selection_reason = f"确认讨论项目「{state.selected_project}」后展开"
            self.current = self.current.model_copy(update={
                "question": next_q,
                "key_points": rules.project_key_points(self.position, rec.selection_source),
            })

        reason = (
            "候选人确认暂无项目或课程实践经历，转入假设场景作为首个计分主问"
            if entered_hyp
            else f"经历确认完成，开始围绕「{state.selected_project or '选定经历'}」正式提问"
        )
        self.decisions.append({
            "question_id": self.current.id,
            "action": "clarify_project",
            "reason": reason,
        })
        return self._emit("clarify_project", follow_up_text=next_q, last_answer=ans.text,
                          project_name=state.selected_project)

    def _handle_project_turn(self, ans: Answer, ev: TurnEvaluation,
                             elapsed_delta_sec: float) -> InterviewerMessage:
        rec = self.records[-1]
        rec.turn_scores.append(ev.overall)
        rec.hit_points.update(ev.hit_points)
        state = self.project_state
        if state is None:
            state = init_project_state(self._intro_text, [], self.resume_profile, self.position)
            self.project_state = state

        # 跑题拉回规则：保留已有「跑题拉回一次，拉回后再跑题换阶段」规则
        explicit_skip_probe = any(s in ans.text for s in ("跳过", "换个话题", "不想聊这个", "先跳过"))
        if ev.off_topic and not ev.gave_up and not explicit_skip_probe:
            if not self._pulled_back:
                self._pulled_back = True
                rec.follow_ups += 1
                self.decisions.append({
                    "question_id": self.current.id,
                    "action": "pull_back",
                    "reason": "项目回答跑题，拉回当前项目问题",
                })
                return self._emit("pull_back", question_text=self._last_interviewer_question())
            state.stop_reason = "跑题拉回后仍未回应"
            self.decisions.append({
                "question_id": self.current.id,
                "action": "next",
                "reason": "项目深挖结束：跑题拉回后仍未回应",
            })
            self._close_question()
            return self._advance(note=OFF_TOPIC_NOTE)

        # 如果前面刚拉回过、这一轮正常作答了，重置 _pulled_back 供后续有效提问独立判断
        self._pulled_back = False

        # 更新项目事实五槽位、技术词、追问缺口与无新增计数
        new_info, explicit_skip, entered_hyp = update_project_state(
            state, ans.text, self.resume_profile, elapsed_delta_sec,
            current_angle=self._current_project_angle,
        )
        # 无经历进入假设场景不算低分放弃
        effective_gave_up = ev.gave_up and not entered_hyp and not new_info

        stop_reason = should_stop_project_dive(
            state,
            explicit_skip=explicit_skip,
            gave_up=effective_gave_up,
            off_topic_twice=False,
        )
        if stop_reason:
            state.stop_reason = stop_reason
            self.decisions.append({
                "question_id": self.current.id,
                "action": "next",
                "reason": f"项目深挖结束：{stop_reason}",
            })
            self._close_question()
            return self._advance()

        # 生成下一轮单焦点项目追问
        angle, next_q = next_project_question(
            state, self.resume_profile, self.position, self.style or "standard", is_opening=False
        )
        state.questions_asked += 1
        if angle not in state.asked_angles:
            state.asked_angles.append(angle)
        self._current_project_angle = angle
        rec.follow_ups += 1

        action = "clarify_project" if angle.startswith(("confirm_project", "discrepancy:")) else "follow_up_project"
        self.decisions.append({
            "question_id": self.current.id,
            "action": action,
            "reason": f"项目深挖追问（{angle}，第 {state.questions_asked}/{state.max_questions} 次）",
        })
        return self._emit(action, follow_up_text=next_q, last_answer=ans.text,
                          project_name=state.selected_project)

    def _handle_standard_turn(self, ans: Answer, ev: TurnEvaluation) -> InterviewerMessage:
        rec = self.records[-1]
        rec.turn_scores.append(ev.overall)
        rec.hit_points.update(ev.hit_points)
        pending = [p for p in ev.missed_points if p not in rec.hit_points and p not in rec.asked_points]
        limit = rules.follow_up_limit(self.style or self.tier, self.current.core)
        d = decide(
            self.current,
            ev.model_copy(update={"missed_points": pending}),
            answer_text=ans.text,
            follow_ups_done=rec.follow_ups,
            limit=limit,
            used_follow_ups=self._used_follow_ups,
            pulled_back=self._pulled_back,
            style=self.style or "standard",
            hint_given=self._hint_given,
        )
        self.decisions.append({"question_id": self.current.id, "action": d.action, "reason": d.reason})

        if d.action == "next":
            note = OFF_TOPIC_NOTE if ev.off_topic and self._pulled_back else ""
            self._close_question()
            return self._advance(note=note)

        rec.follow_ups += 1
        if d.action == "pull_back":
            self._pulled_back = True
            return self._emit("pull_back", question_text=self.current.question)
        if d.action == "follow_up_hint":
            self._hint_given = True
            return self._emit("follow_up_hint", follow_up_text=d.follow_up_text, last_answer=ans.text)
        if d.action == "follow_up_bank":
            self._used_follow_ups.add(d.follow_up_text)
        if d.action == "follow_up_missing":
            rec.asked_points.add(d.follow_up_text)
        return self._emit(d.action, follow_up_text=d.follow_up_text, last_answer=ans.text)

    # ------------------------------------------------------------------ 内部辅助

    @property
    def stage(self) -> str:
        return self.stages[self.stage_index][0]

    def _last_interviewer_question(self) -> str:
        for turn in reversed(self.turns):
            if turn.get("role") == "interviewer":
                return turn.get("text", "")
        return self.current.question if self.current else ""

    def _build_eval_context(self, actual_question: str) -> EvalContext | None:
        if self.current is None or self.current.id == "self_intro":
            return None
        qid = self.current.id
        prior_qa: list[PriorQA] = []
        last_q_text = ""
        for t in self.turns:
            if t.get("question_id") != qid:
                continue
            if t.get("role") == "interviewer":
                last_q_text = t.get("text", "")
            elif t.get("role") == "student" and t.get("scored", True):
                asked = t.get("asked_question") or last_q_text or self.current.question
                prior_qa.append(PriorQA(question=asked, answer=t.get("text", "")))
        covered = sorted(self.records[-1].hit_points) if self.records and self.records[-1].question_id == qid else []
        return EvalContext(
            main_question=self.current.question,
            actual_question=actual_question or self.current.question,
            is_follow_up=len(prior_qa) > 0,
            prior_qa=prior_qa,
            covered_points=covered,
            turn_index=len(self.evaluations) + 1,
        )

    def _load_question_reference(self, q: Question | None, stage: str) -> list[Chunk]:
        """选题时按岗位和考点锁定正文，回答内容不参与读取。"""
        if q is None or stage not in ("tech", "scene"):
            return []
        try:
            sections = self.knowledge_reader(q.position, q.topic)
            if any(name not in sections or sections[name].position != q.position
                   or sections[name].topic != q.topic for name in TOPIC_SECTIONS):
                logger.warning("考点正文缺失或不匹配：%s/%s", q.position, q.topic)
                return []
            return [sections[name] for name in TOPIC_SECTIONS]
        except Exception:
            logger.exception("考点正文读取失败：%s/%s", q.position, q.topic)
            return []

    def _retrieve(self, stage: str | None = None, answer_text: str = "",
                  actual_question: str = "") -> list[Chunk]:
        """返回本轮评分参考。

        - 不传 stage 时沿用旧调用方式，返回当前锁定的正文或项目题卡依据。
        - 技术题、场景题使用选题时按岗位和考点锁定的四节正文，不让回答内容改变评分依据。
        - 项目题卡选中时使用题卡评分依据；项目深挖未命中题卡时退回知识库检索。
        - 自我介绍、行为题不检索；检索失败只记日志，不打断面试。
        """
        if stage is None:
            if self._project_reference is not None:
                return list(self._project_reference)
            return list(self._knowledge_reference)

        if stage in ("tech", "scene"):
            return list(self._knowledge_reference)

        if self._project_reference is not None:
            return list(self._project_reference)

        if self.retriever is None or stage in ("self_intro", "behavior") or self.current is None:
            return []
        q = self.current
        # 检索同时包含当轮实际问句与主问题，确保追问（如「缓存失效后怎么办」）命中准确知识片段
        parts = [q.topic]
        if actual_question and actual_question != q.question:
            parts.append(actual_question)
        parts.append(q.question)
        parts.append(answer_text)
        query = " ".join(p for p in parts if p)
        try:
            chunks = list(self.retriever(query, self.position, RETRIEVE_TOP_K))
        except Exception as exc:
            logger.warning("知识库检索失败，本轮不带参考：%s", type(exc).__name__)
            return []
        return sorted(chunks, key=lambda c: c.topic != q.topic)

    def _close_question(self):
        """一道主问题结束：每满 UPGRADE_EVERY 道检查一次难度升档。只调难度，绝不切换用户所选风格。"""
        scored = [r for r in self.records if r.turn_scores]
        n = len(scored)
        if n and n % rules.UPGRADE_EVERY == 0 and self.difficulty < 3:
            recent = scored[-rules.UPGRADE_EVERY:]
            avg = round(sum(r.score for r in recent) / len(recent), 2)
            if avg >= rules.UPGRADE_THRESHOLD:
                self.difficulty = rules.next_difficulty(self.difficulty)
                self.tier_trace.append({
                    "after_question": n,
                    "tier": self.tier,
                    "style": self.style,
                    "difficulty": self.difficulty,
                    "reason": f"最近 {rules.UPGRADE_EVERY} 题均分 {avg}，题目难度升至 {self.difficulty} 档",
                })

    def _advance(self, note: str = "") -> InterviewerMessage:
        """问本环节的下一题；本环节问够了就进入下一个环节。题库里没题的环节直接跳过。"""
        changed_stage = False
        while True:
            name, qtype, quota = self.stages[self.stage_index]
            if self.stage_asked < quota:
                if name == "reverse_qa":
                    self.stage_asked += 1
                    self.current = Question(
                        id="reverse_qa", position="common", type="behavior",
                        topic="反问", difficulty=1, question="你有什么想问我的吗？",
                    )
                    return self._emit("reverse_qa", note=note)

                q, sel_source, sel_reason = self._pick_for_stage(name, qtype)
                if q is not None:
                    self.stage_asked += 1
                    self._start_question(q, name, selection_source=sel_source, selection_reason=sel_reason)
                    proj_name = self.project_state.selected_project if self.project_state else ""
                    return self._emit(
                        "next_stage" if changed_stage else "ask",
                        question_text=self.current.question,
                        note=note,
                        project_name=proj_name,
                    )

            if self.stage_index + 1 >= len(self.stages):
                self.finished = True
                return self._emit("end", finished=True, note=note)
            self.stage_index += 1
            self.stage_asked = 0
            changed_stage = True

    def _pick_for_stage(self, stage_name: str, qtype: str | None) -> tuple[Question | None, str, str]:
        if not qtype:
            return None, "", ""
        lo, hi = rules.difficulty_range(self.difficulty)

        # 项目环节先问题卡，命中就用题卡的问句和评分依据；未命中走 main 的 project_dive。
        if stage_name == "project":
            card_q, card_source, card_reason = self._pick_project_card()
            if card_q is not None:
                return card_q, card_source, card_reason

        # 旧版快照恢复时沿用旧抽题方式
        if self.schema_version < 2:
            q = self.bank.pick(
                position=self.position, qtype=qtype, difficulty=(lo, hi),
                exclude=self._asked, prefer_topics=self.weak_topics, rng=self._rng,
            )
            return q, "legacy", ""

        if stage_name == "project":
            return self._pick_project_opener()

        if stage_name == "scene":
            return pick_adapted_scene_question(
                self.bank, self.position, self.project_state, self.resume_profile, self._asked, self._rng
            )

        if stage_name == "behavior":
            return pick_adapted_behavior_question(
                self.bank, self.position, self.project_state, self._asked, self._rng
            )

        if stage_name == "tech":
            q, src, reason = pick_tech_question(
                bank=self.bank,
                position=self.position,
                slot_index=self.stage_asked,
                difficulty=(lo, hi),
                exclude_ids=self._asked,
                used_topics=self._used_tech_topics,
                project_state=self.project_state,
                resume=self.resume_profile,
                intro_text=self._intro_text,
                weak_topics=self.weak_topics,
                rng=self._rng,
            )
            if q is not None:
                self._used_tech_topics.add(q.topic)
            return q, src, reason

        q = self.bank.pick(
            position=self.position, qtype=qtype, difficulty=(lo, hi),
            exclude=self._asked, prefer_topics=self.weak_topics, rng=self._rng,
        )
        return q, "default", ""

    def _pick_project_opener(self) -> tuple[Question | None, str, str]:
        state = self.project_state
        if state is None:
            state = init_project_state(self._intro_text, [], self.resume_profile, self.position)
            self.project_state = state

        # 选用题库中的项目深挖主模板（优先 001）保留稳定 question_id 与 topic
        pool = [q for q in self.bank.questions
                if q.type == "project" and q.position == self.position and q.id not in self._asked]
        if not pool:
            return None, "", ""
        base_q = pool[0]
        angle, opening_q = next_project_question(
            state, self.resume_profile, self.position, self.style or "standard", is_opening=True
        )
        state.questions_asked = 1
        if angle not in state.asked_angles:
            state.asked_angles.append(angle)
        self._current_project_angle = angle
        reason_map = {
            "self_intro": f"紧接自我介绍中提到的项目「{state.selected_project}」展开",
            "resume": f"自我介绍未提项目，从简历项目「{state.selected_project}」切入",
            "coursework": "未提及具体项目，先询问课程设计、作业或个人练习",
            "hypothetical": "无项目经历，使用岗位假设场景考察",
        }
        source = f"project_{state.source or 'dive'}"
        q = base_q.model_copy(update={
            "question": opening_q,
            "key_points": rules.project_key_points(self.position, source),
        })
        return q, source, reason_map.get(state.source, "项目深挖主问")

    def _start_question(self, q: Question, stage: str,
                        reference: list[Chunk] | None = None, *,
                        selection_source: str = "", selection_reason: str = ""):
        self._asked.add(q.id)
        if "{project}" in q.question:
            used = sum(1 for r in self.records if r.stage == "project")
            hooks = self.project_hooks
            project = hooks[used % len(hooks)] if hooks else "你做过的一个项目"
            q = q.model_copy(update={"question": q.question.replace("{project}", project)})
        self.current = q
        self._pulled_back = False
        self._hint_given = False
        self._knowledge_reference = self._load_question_reference(q, stage)
        if reference is not None:
            self._project_reference = list(reference)
        elif stage == "project" and self._pending_project_reference is not None:
            self._project_reference = list(self._pending_project_reference)
        else:
            self._project_reference = None
            self._current_project_card = None
        self._pending_project_reference = None
        self.records.append(QuestionRecord(
            question_id=q.id,
            stage=stage,
            topic=q.topic,
            question=q.question,
            selection_source=selection_source,
            selection_reason=selection_reason,
        ))
        if selection_reason:
            self.decisions.append({
                "question_id": q.id,
                "action": "select",
                "reason": f"[{selection_source}] {selection_reason}",
            })

    def _project_context(self) -> tuple[tuple[ContextTurn, ...], str]:
        """取项目环节的最近回答和更早对话；进入项目环节前两者都为空。"""
        start = next((index for index, turn in enumerate(self.turns)
                      if turn["role"] == "interviewer" and turn.get("stage") == "project"), None)
        if start is None:
            return (), ""
        last_student = next((index for index in range(len(self.turns) - 1, start, -1)
                             if self.turns[index]["role"] == "student"), None)
        if last_student is None:
            return (), ""
        history = tuple(
            ContextTurn("interviewer" if turn["role"] == "interviewer" else "student", turn["text"])
            for turn in self.turns[start:last_student]
        )
        return history[-6:], self.turns[last_student]["text"]

    def _pick_project_card(self) -> tuple[Question | None, str, str]:
        """项目题卡优先：命中 SelectedQuestion 时使用题卡问句和评分依据。

        未命中（没有题卡、题卡检索返回模板或运行失败）时返回 None，由
        `_pick_for_stage` 退回 main 的 project_dive 新流程。
        """
        self._pending_project_reference = None
        if self.project_retriever is None:
            return None, "", ""
        history, recent = self._project_context()
        used = sum(1 for record in self.records if record.stage == "project")
        hooks = self.project_hooks
        project = hooks[used % len(hooks)] if hooks else "你做过的一个项目"
        lo, hi = rules.difficulty_range(self.difficulty)
        try:
            result = self.project_retriever(
                position=self.position,
                intro=self._intro_text or self._self_intro,
                recent=recent,
                project=project,
                exclude=set(self._asked),
                difficulty=(lo, hi),
                history=history,
                used_points=tuple(self._used_project_points),
                rng=self._rng,
            )
        except Exception:
            logger.exception("项目题卡检索失败，改用新项目深挖流程：position=%s", self.position)
            return None, "", ""
        if not isinstance(result, SelectedQuestion):
            return None, "", ""
        if result.question.id in self._asked:
            logger.warning("题卡返回已经问过的题目，改用新项目深挖流程：%s", result.question.id)
            return None, "", ""
        self._used_project_points.append(
            (result.question.id, result.rubric.follow_up_index, result.rubric.point_id)
        )
        reason = (f"题卡命中评分范围「{result.rubric.point_id}」"
                  f"（{result.rubric.original}），学生原话引用自{result.quote_from}")
        self.decisions.append({
            "question_id": result.question.id,
            "action": "project_card",
            "reason": reason,
        })
        self._current_project_card = result.record()
        self._pending_project_reference = list(result.reference)
        return result.question, "project_card", reason

    def _emit(self, action: str, *, finished: bool = False, **ctx_kwargs) -> InterviewerMessage:
        ctx = SpeakContext(
            action=action,
            tier=self.tier,
            style=self.style or "standard",
            position=self.position,
            stage=self.stage,
            history=self.turns[-6:],
            **ctx_kwargs,
        )
        if self._current_project_card is not None and action in ("ask", "next_stage", "pull_back"):
            # 项目题卡已由选题模型改写，保持问句与本轮评分范围一致。
            text = TemplateSpeaker().say(ctx)
        else:
            text = self.speaker.say(ctx)
        msg = InterviewerMessage(
            text=text,
            stage=self.stage,
            action=action,
            question_id=self.current.id if self.current else None,
            tier=self.tier,
            style=self.style or "standard",
            difficulty=self.difficulty,
            finished=finished,
        )
        self.turns.append({
            "role": "interviewer",
            "text": text,
            "action": action,
            "stage": self.stage,
            "question_id": msg.question_id,
            "tier": self.tier,
        })
        return msg

    def snapshot(self) -> dict:
        """给前端、SQLite 持久化和评估报告用的完整记录。不含原始简历文件或 PII。"""
        return {
            "session_id": self.session_id,
            "position": self.position,
            "created_at": self.created_at,
            "finished": self.finished,
            "stage": self.stage,
            "tier": self.tier,
            "style": self.style or "standard",
            "difficulty": self.difficulty,
            "schema_version": self.schema_version,
            "stage_order": [name for name, _, _ in self.stages],
            "resume_profile": self.resume_profile.model_dump() if self.resume_profile else None,
            "project_state": self.project_state.model_dump() if self.project_state else None,
            "turns": self.turns.copy(),
            "evaluations": [e.model_dump() for e in self.evaluations],
            "questions": [{
                "question_id": r.question_id,
                "stage": r.stage,
                "topic": r.topic,
                "question": r.question,
                "score": r.score,
                "follow_ups": r.follow_ups,
                "selection_source": r.selection_source,
                "selection_reason": r.selection_reason,
            } for r in self.records],
            "tier_trace": self.tier_trace.copy(),
            "decisions": self.decisions.copy(),
            "knowledge_reference": [chunk.model_dump() for chunk in self._knowledge_reference],
            "project_card_state": {
                "intro": self._intro_text or self._self_intro,
                "used_points": [list(point) for point in self._used_project_points],
                "reference": ([chunk.model_dump() for chunk in self._project_reference]
                              if self._project_reference is not None else None),
                "current_card": self._current_project_card,
            },
        }
