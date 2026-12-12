"""模块之间传的数据格式，和 docs/接口约定.md 第一节一一对应。改这里之前先改文档。"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Position = Literal["java_backend", "web_frontend", "common"]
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
