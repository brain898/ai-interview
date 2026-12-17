"""后端入口。启动：在 backend 目录下运行 uvicorn app.main:app --reload --port 8000"""
from __future__ import annotations

import logging
import math

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from . import llm
from .api.questions import create_questions_router
from .asr.routes import router as asr_router
from .config import get, settings
from .evaluation.placeholder import KeywordEvaluator
from .interview import rules
from .interview.engine import InterviewSession
from .interview.question_bank import QuestionBank
from .interview.speaker import POSITION_NAMES, LLMSpeaker
from .rag.routes import router as rag_router
from .schemas import Answer, InterviewerMessage

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="AI 模拟面试")
app.include_router(asr_router)
if get("RAG_DEBUG_ENABLED") == "1":
    app.include_router(rag_router)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])

BANK = QuestionBank.load()
# 面试记录先放内存，重启就没了。存 SQLite 由报告模块（负责人项旭）接手时一起做。
SESSIONS: dict[str, InterviewSession] = {}
QTYPE_NAMES = {"tech": "技术题", "project": "项目深挖模板", "scene": "场景题", "behavior": "行为题"}
app.include_router(create_questions_router(BANK, POSITION_NAMES, QTYPE_NAMES))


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
    s = InterviewSession(position=req.position, bank=BANK, evaluator=KeywordEvaluator(BANK.questions),
                         speaker=LLMSpeaker(), pressure=req.pressure)
    opening = s.start()
    SESSIONS[s.session_id] = s
    return MessageResponse(session_id=s.session_id, message=opening)


def _get(session_id: str) -> InterviewSession:
    s = SESSIONS.get(session_id)
    if s is None:
        raise HTTPException(404, "找不到这场面试，可能是后端重启过，请重新开始")
    return s


@app.post("/api/interviews/{session_id}/answer", response_model=MessageResponse)
def answer(session_id: str, ans: Answer):
    s = _get(session_id)
    if not ans.text.strip():
        raise HTTPException(400, "回答是空的")
    if ans.input_type == "voice":
        if (not ans.asr or not ans.asr.raw_text.strip() or not ans.asr.provider.strip()
                or ans.duration_sec is None or not math.isfinite(ans.duration_sec) or ans.duration_sec < 0.001):
            raise HTTPException(400, "录音信息不完整，请重新录音")
        ans.asr.edited = ans.text.strip() != ans.asr.raw_text.strip()
    elif ans.asr is not None or ans.duration_sec is not None:
        raise HTTPException(400, "文字回答请移除录音信息")
    # 同一场面试串行推进。检查和写入必须在同一把锁内，防止重试答到下一题。
    with s.lock:
        if s.finished:
            raise HTTPException(409, "这场面试已经结束")
        if ans.expected_turns is not None and ans.expected_turns != len(s.turns):
            raise HTTPException(409, "面试已更新，请核对最新问题")
        return MessageResponse(session_id=session_id, message=s.answer(ans))


@app.get("/api/interviews/{session_id}")
def get_interview(session_id: str):
    s = _get(session_id)
    with s.lock:
        return s.snapshot()
