"""模块之间传的数据格式，和 docs/接口约定.md 第一节一一对应。改这里之前先改文档。"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# 岗位 id 不写死，以 knowledge_base/positions.json 为准；题库里两个岗位共用的题写 "common"
Position = str
QuestionType = Literal["tech", "project", "scene", "behavior"]
Dimension = Literal["correctness", "depth", "logic", "job_fit", "fluency"]

CONTENT_DIMENSIONS = ("correctness", "depth", "logic", "job_fit")


class FollowUp(BaseModel):
    trigger: list[str]
    question: str


class Question(BaseModel):
    id: str
    position: Position
    type: QuestionType
    topic: str
    difficulty: int = Field(ge=1, le=3)
    core: bool = False
    question: str
    key_points: list[str] = []
    follow_ups: list[FollowUp] = []
    source: str = ""


class Chunk(BaseModel):
    chunk_id: str
    position: str
    topic: str
    section: str
    text: str
    score: float
    source: str


class AsrInfo(BaseModel):
    provider: str
    raw_text: str
    edited: bool = False


class Answer(BaseModel):
    text: str
    input_type: Literal["text", "voice"] = "text"
    duration_sec: float | None = None
    asr: AsrInfo | None = None
    expected_turns: int | None = Field(default=None, ge=0)


class TurnEvaluation(BaseModel):
    question_id: str
    turn_index: int
    scores: dict[str, float]
    overall: float
    hit_points: list[str] = []
    missed_points: list[str] = []
    keywords: list[str] = []
    off_topic: bool = False
    gave_up: bool = False
    comment: str = ""
    evidence: list[str] = []
    asked_question: str = ""


Action = Literal[
    "open", "ask", "follow_up_bank", "follow_up_missing", "follow_up_project",
    "follow_up_hint", "clarify_project", "pull_back",
    "next_stage", "reverse_qa", "answer_reverse", "end",
]

Tier = Literal["friendly", "probing", "pressure"]
InterviewStyle = Literal["practice", "standard", "pressure"]


class InterviewerMessage(BaseModel):
    role: Literal["interviewer"] = "interviewer"
    text: str
    stage: str
    action: Action
    question_id: str | None = None
    tier: Tier
    style: InterviewStyle = "standard"
    difficulty: int | None = None
    finished: bool = False


class ResumeSkill(BaseModel):
    """简历中的技术栈与自评程度（已脱敏）。"""
    name: str
    level: str = ""


class ResumeProject(BaseModel):
    """简历中的单段项目经历（已脱敏）。"""
    name: str
    role: str = ""
    summary: str = ""
    tech_stack: list[str] = []
    challenges: list[str] = []
    results: list[str] = []


class ResumeProfile(BaseModel):
    """用户最终确认的脱敏简历事实，不含姓名、电话、邮箱、证件号或详细地址。"""
    education: list[str] = []
    skills: list[ResumeSkill] = []
    projects: list[ResumeProject] = []
    internships: list[str] = []
    competitions: list[str] = []
    other_practices: list[str] = []
    source_type: Literal["pdf", "text", "manual"] = "text"


class ResumeParseResponse(BaseModel):
    """POST /api/resume/parse 的返回。"""
    profile: ResumeProfile
    warnings: list[str] = []
    degraded: bool = False


class ProjectFacts(BaseModel):
    """项目深挖五槽位已知事实。"""
    goal: str = ""
    contribution: str = ""
    architecture: str = ""
    challenge: str = ""
    result: str = ""


class ProjectState(BaseModel):
    """项目深挖阶段的可核实状态，随快照持久化以支持刷新和重启续面。"""
    selected_project: str = ""
    source: Literal["self_intro", "resume", "coursework", "hypothetical", ""] = ""
    candidate_projects: list[str] = []
    needs_confirmation: bool = False
    facts: ProjectFacts = Field(default_factory=ProjectFacts)
    pending_gaps: list[str] = []
    tech_mentioned: list[str] = []
    questions_asked: int = 0
    max_questions: int = 6
    no_new_info_streak: int = 0
    elapsed_sec: float = 0.0
    time_budget_sec: float = 600.0
    stop_reason: str = ""
    asked_angles: list[str] = []
    discrepancies: list[str] = []
    hypothetical_mode: bool = False
    is_solo_project: bool | None = None


class PriorQA(BaseModel):
    """同一题组内此前轮次的实际问句与学生回答。"""
    question: str
    answer: str


class EvalContext(BaseModel):
    """单轮评估上下文：明确当前实际问句与同题组已有问答，避免追问误判跑题。"""
    main_question: str
    actual_question: str
    is_follow_up: bool = False
    prior_qa: list[PriorQA] = []
    covered_points: list[str] = []
    turn_index: int | None = None


# ---------------------------------------------------------------- v0.2 新增（12-12）

class AsrResult(BaseModel):
    """POST /api/asr 的返回，也是 asr.transcribe() 的返回。负责人杨智瑜。"""
    text: str
    duration_sec: float
    provider: str
    latency_ms: int


class ExpressionStats(BaseModel):
    """表达统计，规则计算不调大模型。负责人杨智瑜。"""
    char_count: int
    duration_sec: float
    duration_estimated: bool = False   # 文字输入时为 True，时长按 180 字每分钟估算
    speed_cpm: int
    fillers: dict[str, int] = {}
    hedges: dict[str, int] = {}
    self_weakening: dict[str, int] = {}
    buzzwords: dict[str, int] = {}


class Turn(BaseModel):
    """对话记录里的一条。面试官和学生共用，学生的条目没有 action 和 tier。"""
    role: Literal["interviewer", "student"]
    text: str
    stage: str | None = None
    action: str | None = None
    question_id: str | None = None
    tier: str | None = None
    input_type: Literal["text", "voice"] | None = None
    duration_sec: float | None = None
    asr: AsrInfo | None = None
    expression_stats: ExpressionStats | None = None
    references: list[str] = []  # 学生回答这轮检索到的知识库片段 chunk_id
    asked_question: str = ""    # 学生这轮实际回答的面试官问句
    scored: bool = True         # 经历确认等非考核轮次为 False，仅保留对话不参与评分


class QuestionSummary(BaseModel):
    """一道主问题（含它的追问）的结果。"""
    question_id: str
    stage: str
    topic: str
    score: float
    follow_ups: int
    question: str = ""
    selection_source: str = ""
    selection_reason: str = ""


class TierChange(BaseModel):
    after_question: int
    tier: Tier
    reason: str
    difficulty: int | None = None
    style: InterviewStyle | None = None


class Decision(BaseModel):
    question_id: str
    action: str
    reason: str


class SessionRecord(BaseModel):
    """一场面试的完整记录。GET /api/interviews/{id} 返回它，build_report() 吃它。"""
    session_id: str
    position: str
    created_at: str
    finished: bool
    stage: str
    tier: Tier
    style: InterviewStyle = "standard"
    difficulty: int = 1
    schema_version: int = 1
    stage_order: list[str] = []
    resume_profile: ResumeProfile | None = None
    project_state: ProjectState | None = None
    turns: list[Turn]
    evaluations: list[TurnEvaluation]
    questions: list[QuestionSummary]
    tier_trace: list[TierChange]
    decisions: list[Decision]


class Problem(BaseModel):
    question_id: str
    quote: str
    issue: str


class Suggestion(BaseModel):
    priority: Literal["P0", "P1", "P2"]
    text: str


class ResumeAlignmentItem(BaseModel):
    """报告「简历与表现」单条对照。"""
    claim: str
    category: Literal["skill", "project", "other"] = "skill"
    status: Literal["supported", "partial", "needs_clarification", "not_tested"]
    performance: str
    evidence: list[str] = []
    question_ids: list[str] = []
    suggestion: str = ""


class QuestionRoundDetail(BaseModel):
    """逐题复盘中的单轮问答明细（含主问和每次追问）。"""
    round_index: int
    turn_index: int
    actual_question: str
    answer: str
    score: float
    hit_points: list[str] = []
    missed_points: list[str] = []
    comment: str = ""
    is_follow_up: bool = False
    prior_context: list[PriorQA] = []


class PerQuestion(BaseModel):
    question_id: str
    question: str
    topic: str
    score: float
    comment: str
    references: list[str] = []  # 评估时参考的知识库小节，如「Redis · 常见误区」
    stage: str = ""
    original_answer: str = ""
    hit_points: list[str] = []
    missed_points: list[str] = []
    reference_answer: str = ""
    rounds: list[QuestionRoundDetail] = []
    can_retry: bool = False
    selection_source: str = ""
    selection_reason: str = ""


class Report(BaseModel):
    """评估报告。负责人项旭。"""
    report_id: str
    session_id: str
    position: str
    created_at: str
    total_score: int = Field(ge=0, le=100)
    dimension_scores: dict[str, float]
    weights: dict[str, float]
    tier_trace: list[TierChange]
    highlights: list[str]
    problems: list[Problem] = Field(max_length=5)
    suggestions: list[Suggestion]
    per_question: list[PerQuestion]
    weak_topics: list[str]
    degraded: bool = False   # 汇总那次大模型调用失败、只用逐题结果拼出来的报告为 True
    style: InterviewStyle = "standard"
    resume_alignment: list[ResumeAlignmentItem] = []


class RetryAnswerRequest(BaseModel):
    """报告页单题重新作答请求。"""
    question_id: str
    turn_index: int | None = None
    answer: Answer
    user_id: str = "anonymous"
    client_request_id: str | None = None


class RetryResult(BaseModel):
    """单题重新作答结果，独立保存，不修改原报告和历史统计。"""
    retry_id: str
    report_id: str
    session_id: str
    question_id: str
    turn_index: int
    actual_question: str
    original_answer: str
    new_answer: str
    original_score: float | None = None
    new_score: float
    score_delta: float | None = None
    original_scores: dict[str, float] = {}
    new_scores: dict[str, float] = {}
    added_points: list[str] = []
    remaining_missed_points: list[str] = []
    comment: str = ""
    degraded: bool = False
    created_at: str
