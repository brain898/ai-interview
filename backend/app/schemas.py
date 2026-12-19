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


Action = Literal[
    "open", "ask", "follow_up_bank", "follow_up_missing", "pull_back",
    "next_stage", "reverse_qa", "answer_reverse", "end",
]

Tier = Literal["friendly", "probing", "pressure"]


class InterviewerMessage(BaseModel):
    role: Literal["interviewer"] = "interviewer"
    text: str
    stage: str
    action: Action
    question_id: str | None = None
    tier: Tier
    finished: bool = False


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


class QuestionSummary(BaseModel):
    """一道主问题（含它的追问）的结果。"""
    question_id: str
    stage: str
    topic: str
    score: float
    follow_ups: int
    question: str = ""


class TierChange(BaseModel):
    after_question: int
    tier: Tier
    reason: str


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


class PerQuestion(BaseModel):
    question_id: str
    question: str
    topic: str
    score: float
    comment: str
    references: list[str] = []  # 评估时参考的知识库小节，如「Redis · 常见误区」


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
