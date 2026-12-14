"""后端入口。启动：在 backend 目录下运行 uvicorn app.main:app --reload --port 8000"""
from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from . import llm
from .asr.routes import router as asr_router
from .config import settings
from .evaluation.placeholder import KeywordEvaluator
from .interview import rules
from .interview.engine import InterviewSession
from .interview.question_bank import QuestionBank
from .interview.speaker import POSITION_NAMES, LLMSpeaker
from .schemas import Answer, InterviewerMessage

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="AI 模拟面试")
app.include_router(asr_router)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])

BANK = QuestionBank.load()
# 面试记录先放内存，重启就没了。存 SQLite 由报告模块（负责人项旭）接手时一起做。
SESSIONS: dict[str, InterviewSession] = {}
QTYPE_NAMES = {"tech": "技术题", "project": "项目深挖模板", "scene": "场景题", "behavior": "行为题"}


@app.get("/api/health")
def health():
    return {"ok": True, "llm": settings.llm_model, "questions": len(BANK.questions)}


@app.get("/api/positions")
def positions():
    return [{"id": k, "name": v} for k, v in POSITION_NAMES.items()]


# ---------------------------------------------------------------- 最小闭环演示

class ChatRequest(BaseModel):
    messages: list[dict]


@app.post("/api/chat")
def chat(req: ChatRequest):
    try:
        return {"reply": llm.chat(req.messages)}
    except llm.LLMError as e:
        raise HTTPException(502, str(e))


# ---------------------------------------------------------------- 模拟面试

class StartRequest(BaseModel):
    position: str
    mode: str = "mock"
    pressure: bool = False
    user_id: str = "anonymous"
    resume_text: str | None = None


class MessageResponse(BaseModel):
    session_id: str
    message: InterviewerMessage


@app.post("/api/interviews", response_model=MessageResponse)
def start_interview(req: StartRequest):
    if req.position not in POSITION_NAMES:
        raise HTTPException(400, f"岗位 {req.position} 不存在，可选：{list(POSITION_NAMES)}")
    if req.mode != "mock":
        raise HTTPException(400, "专项练习模式还没做，目前只支持 mock")
    lacking = BANK.shortage(req.position, rules.QUOTAS)
    if lacking:
        parts = "，".join(f"{QTYPE_NAMES.get(t, t)}有 {have} 道、需要 {need} 道"
                         for t, (have, need) in lacking.items())
        raise HTTPException(409, f"{POSITION_NAMES[req.position]}的题库不够面一场：{parts}")
    # TODO(项旭)：从历史记录读该用户在该岗位练过几次、上次的薄弱考点
    s = InterviewSession(position=req.position, bank=BANK, evaluator=KeywordEvaluator(),
                         speaker=LLMSpeaker(), pressure=req.pressure)
    SESSIONS[s.session_id] = s
    return MessageResponse(session_id=s.session_id, message=s.start())


def _get(session_id: str) -> InterviewSession:
    s = SESSIONS.get(session_id)
    if s is None:
        raise HTTPException(404, "找不到这场面试，可能是后端重启过，请重新开始")
    return s


@app.post("/api/interviews/{session_id}/answer", response_model=MessageResponse)
def answer(session_id: str, ans: Answer):
    s = _get(session_id)
    if s.finished:
        raise HTTPException(409, "这场面试已经结束")
    if not ans.text.strip():
        raise HTTPException(400, "回答是空的")
    return MessageResponse(session_id=session_id, message=s.answer(ans))


@app.get("/api/interviews/{session_id}")
def get_interview(session_id: str):
    return _get(session_id).snapshot()
