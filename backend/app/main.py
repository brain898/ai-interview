"""后端入口。启动：在 backend 目录下运行 uvicorn app.main:app --reload --port 8000"""
from __future__ import annotations

import logging
import math
import re

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from . import llm, rag
from .api.questions import create_questions_router
from .asr.routes import router as asr_router
from .config import get, settings
from .evaluation.evaluator import LLMEvaluator
from .evaluation.routes import router as report_router
from .interview import rules
from .interview.engine import InterviewSession, QuestionRecord, SELF_INTRO
from .interview.projects import extract_project_hooks
from .interview.question_bank import QuestionBank
from .interview.resume import (
    ResumeValidationError,
    parse_resume_pdf,
    parse_resume_text,
    sanitize_profile,
)
from .interview.speaker import POSITION_NAMES, LLMSpeaker
from .rag.project_index import ProjectTurnRetriever
from .rag.routes import router as rag_router
from .schemas import (
    Answer,
    Chunk,
    InterviewerMessage,
    InterviewStyle,
    ProjectState,
    Question,
    ResumeParseResponse,
    ResumeProfile,
    TurnEvaluation,
)
from .storage import db as store

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="AI 模拟面试")
app.include_router(asr_router)
app.include_router(report_router)
if get("RAG_DEBUG_ENABLED") == "1":
    app.include_router(rag_router)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])

BANK = QuestionBank.load()
PROJECT_TURNS = ProjectTurnRetriever(BANK)
# 进行中的面试放内存，每轮回答后同步写 SQLite；后端重启后由 _get 从快照恢复。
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


# ---------------------------------------------------------------- 可选简历解析

@app.post("/api/resume/parse", response_model=ResumeParseResponse)
async def parse_resume(request: Request):
    """解析可选简历（PDF 上传或粘贴文本），返回已脱敏的结构化结果。原始文件与原文不落盘。"""
    content_type = (request.headers.get("content-type") or "").lower()
    try:
        if content_type.startswith("application/json"):
            body = await request.json()
            if not isinstance(body, dict):
                raise ResumeValidationError(400, "请求体格式不正确")
            text = str(body.get("text") or "")
            position = str(body.get("position") or "")
            return parse_resume_text(text, source_type="text", position=position)

        form = await request.form()
        position = str(form.get("position") or "")
        upload = form.get("file")
        text_val = form.get("text")
        if upload is not None and hasattr(upload, "read"):
            raw_bytes = await upload.read()
            filename = getattr(upload, "filename", "") or ""
            return parse_resume_pdf(raw_bytes, filename=filename, position=position)
        if text_val is not None:
            return parse_resume_text(str(text_val), source_type="text", position=position)
        raise ResumeValidationError(400, "请上传 PDF 简历或粘贴简历文本")
    except ResumeValidationError as exc:
        raise HTTPException(exc.status_code, exc.message) from exc


# ---------------------------------------------------------------- 模拟面试

class StartRequest(BaseModel):
    position: str
    mode: str = "mock"
    style: InterviewStyle | None = None
    pressure: bool | None = None
    user_id: str = "anonymous"
    resume_profile: ResumeProfile | None = None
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

    user_id = (req.user_id or "anonymous").strip() or "anonymous"
    resolved_style = rules.resolve_style(style=req.style, pressure=req.pressure)

    # 简历只接受已确认的脱敏事实；兼容旧 resume_text 参数但即时脱敏结构化且不保留原文
    clean_profile: ResumeProfile | None = None
    if req.resume_profile is not None:
        clean_profile = sanitize_profile(req.resume_profile)
        if not any([
            clean_profile.education, clean_profile.skills, clean_profile.projects,
            clean_profile.internships, clean_profile.competitions, clean_profile.other_practices,
        ]):
            clean_profile = None
    elif req.resume_text and req.resume_text.strip():
        try:
            clean_profile = parse_resume_text(
                req.resume_text, source_type="text", position=req.position, use_llm=False
            ).profile
        except ResumeValidationError as exc:
            raise HTTPException(exc.status_code, exc.message) from exc

    history_count = store.count_sessions(user_id, req.position)
    weak_topics = store.weak_topics(user_id, req.position)
    s = InterviewSession(
        position=req.position,
        bank=BANK,
        evaluator=LLMEvaluator(BANK.questions),
        speaker=LLMSpeaker(),
        retriever=rag.search,
        project_retriever=PROJECT_TURNS,
        style=resolved_style,
        pressure=(resolved_style == "pressure"),
        history_count=history_count,
        weak_topics=weak_topics,
        resume_profile=clean_profile,
    )
    opening = s.start()
    SESSIONS[s.session_id] = s
    try:
        store.save_session(s.session_id, s.snapshot(), user_id)
    except Exception:
        logging.exception("保存面试记录失败：session_id=%s", s.session_id)
    return MessageResponse(session_id=s.session_id, message=opening)


_STAGE_QTYPES = {"tech": "tech", "project": "project", "scene": "scene", "behavior": "behavior"}
_STAGE_SPECS = {name: (name, qtype, quota) for name, qtype, quota in rules.STAGES}
_LEGACY_SPECS = {name: (name, qtype, quota) for name, qtype, quota in rules.LEGACY_STAGES}


def _stages_for_snapshot(data: dict) -> tuple[int, list[tuple[str, str | None, int]]]:
    """按快照版本和 stage_order 恢复原有阶段顺序，绝不把旧阶段下标套进新顺序。"""
    raw_version = data.get("schema_version")
    stage_order = data.get("stage_order")
    if isinstance(stage_order, list) and stage_order:
        specs = _STAGE_SPECS if (raw_version or 2) >= 2 else _LEGACY_SPECS
        stages = [specs[name] for name in stage_order if name in specs]
        if stages:
            return int(raw_version or 2), stages
    if raw_version and int(raw_version) >= 2:
        return int(raw_version), list(rules.STAGES)
    return 1, list(rules.LEGACY_STAGES)


def _infer_style_for_snapshot(data: dict) -> str:
    explicit = data.get("style")
    if explicit in rules.STYLES:
        return explicit
    trace = data.get("tier_trace") or []
    first_reason = str(trace[0].get("reason", "")) if trace and isinstance(trace[0], dict) else ""
    if "打开了压力面" in first_reason or "压力面试" in first_reason:
        return "pressure"
    if "练习面试" in first_reason:
        return "practice"
    # 旧版会话没有 style，非显式压力面统一按标准模式恢复
    return "standard"


def _question_for_snapshot(data: dict, records: list[QuestionRecord],
                           project_hooks: list[str], schema_version: int) -> Question | None:
    """从最后一条面试官消息恢复当前题目，项目题要还原已经替换进去的题干与要点。"""
    turns = data.get("turns", [])
    last = next((t for t in reversed(turns) if t.get("role") == "interviewer"), None)
    qid = last.get("question_id") if last else None
    if qid == "self_intro":
        return SELF_INTRO
    if qid == "reverse_qa":
        return Question(id="reverse_qa", position="common", type="behavior", topic="反问",
                        difficulty=1, question="你有什么想问我的吗？")
    if not qid:
        return None
    saved = next((r for r in records if r.question_id == qid), None)
    saved_question = saved.question if saved else ""
    bank_q = BANK.by_id.get(qid)
    card_state = data.get("project_card_state")
    if not isinstance(card_state, dict):
        legacy_state = data.get("project_state")
        if isinstance(legacy_state, dict) and any(
            key in legacy_state for key in ("intro", "used_points", "reference", "current_card")
        ):
            card_state = legacy_state
    current_card = (card_state or {}).get("current_card") or {}
    if bank_q is not None and current_card.get("question_id") == qid:
        return bank_q.model_copy(update={
            "question": current_card.get("spoken_question", bank_q.question),
            "key_points": list(current_card.get("key_points", [])),
            "follow_ups": [],
        })
    if bank_q is None:
        return Question(id=qid, position=data.get("position", ""),
                        type=_STAGE_QTYPES.get(data.get("stage", ""), "behavior"),
                        topic=records[-1].topic if records else "", difficulty=2,
                        question=saved_question or last.get("text") or "请继续回答")
    updates: dict = {}
    if saved_question:
        updates["question"] = saved_question
    elif "{project}" in bank_q.question:
        used = max(0, sum(1 for r in records if r.stage == "project") - 1)
        project = project_hooks[used % len(project_hooks)] if project_hooks else "你做过的一个项目"
        updates["question"] = bank_q.question.replace("{project}", project)
    if schema_version >= 2 and data.get("stage") == "project":
        updates["key_points"] = rules.project_key_points(data["position"], saved.selection_source if saved else "")
    return bank_q.model_copy(update=updates) if updates else bank_q


def _resume_session(data: dict) -> InterviewSession:
    """后端重启后，用 SQLite 快照重建面试引擎状态，让未完成的面试可以继续回答。"""
    session_id = data.get("session_id", "")
    position = data.get("position", "")
    user_id = store.get_session_user(session_id) or "anonymous"
    schema_version, stages = _stages_for_snapshot(data)
    restored_style = _infer_style_for_snapshot(data)
    resume_raw = data.get("resume_profile")
    resume_profile = ResumeProfile(**resume_raw) if isinstance(resume_raw, dict) else None

    s = InterviewSession(
        position=position,
        bank=BANK,
        evaluator=LLMEvaluator(BANK.questions),
        speaker=LLMSpeaker(),
        retriever=rag.search,
        project_retriever=PROJECT_TURNS,
        style=restored_style,
        pressure=(restored_style == "pressure"),
        history_count=store.count_sessions(user_id, position),
        weak_topics=store.weak_topics(user_id, position),
        resume_profile=resume_profile,
        stages=stages,
        schema_version=schema_version,
    )
    s.session_id = session_id
    s.created_at = data.get("created_at", s.created_at)
    s.finished = bool(data.get("finished", False))
    s.tier = data.get("tier", s.tier)
    s.style = restored_style
    s.difficulty = int(data.get("difficulty") or s.difficulty)
    s.tier_trace = list(data.get("tier_trace", []))
    s.turns = list(data.get("turns", []))
    s.evaluations = [TurnEvaluation(**item) for item in data.get("evaluations", [])]
    s.decisions = list(data.get("decisions", []))
    s.stage_index = next((i for i, (name, _, _) in enumerate(s.stages)
                          if name == data.get("stage")), 0)

    proj_raw = data.get("project_state")
    legacy_card_state = (
        isinstance(proj_raw, dict)
        and "selected_project" not in proj_raw
        and any(key in proj_raw for key in ("intro", "used_points", "reference", "current_card"))
    )
    if isinstance(proj_raw, dict) and not legacy_card_state:
        s.project_state = ProjectState(**proj_raw)
        if s.project_state.asked_angles:
            s._current_project_angle = s.project_state.asked_angles[-1]

    for item in data.get("questions", []):
        rec = QuestionRecord(
            question_id=item["question_id"],
            stage=item["stage"],
            topic=item.get("topic", ""),
            question=item.get("question", ""),
            follow_ups=int(item.get("follow_ups", 0)),
            selection_source=item.get("selection_source", ""),
            selection_reason=item.get("selection_reason", ""),
        )
        s.records.append(rec)
        if rec.stage == "tech" and rec.topic:
            s._used_tech_topics.add(rec.topic)

    for ev in s.evaluations:
        rec = next((r for r in s.records if r.question_id == ev.question_id), None)
        if rec is not None:
            rec.turn_scores.append(ev.overall)
            rec.hit_points.update(ev.hit_points)

    last_intro = next((t["text"] for t in reversed(s.turns)
                       if t.get("role") == "student" and t.get("question_id") == "self_intro"), "")
    s._intro_text = last_intro
    intro_keywords = next((ev.keywords for ev in reversed(s.evaluations) if ev.question_id == "self_intro"), [])
    s.project_hooks = extract_project_hooks(last_intro, intro_keywords)
    if s.project_state and s.project_state.selected_project and s.project_state.selected_project not in s.project_hooks:
        s.project_hooks.insert(0, s.project_state.selected_project)

    for item in s.decisions:
        action = item.get("action")
        if action == "follow_up_bank":
            q = BANK.by_id.get(item.get("question_id"))
            match = re.search(r"回答提到「(.+?)」", item.get("reason", ""))
            if q and match:
                used = next((fu.question for fu in q.follow_ups
                             if match.group(1) in fu.trigger and fu.question not in s._used_follow_ups), None)
                if used:
                    s._used_follow_ups.add(used)
        elif action == "follow_up_missing":
            match = re.search(r"漏了要点「(.+?)」", item.get("reason", ""))
            rec = next((r for r in s.records if r.question_id == item.get("question_id")), None)
            if match and rec is not None:
                rec.asked_points.add(match.group(1))

    s._asked = {r.question_id for r in s.records} | {"self_intro", "reverse_qa"}
    stage = data.get("stage", "")
    s.stage_asked = 1 if stage in ("self_intro", "reverse_qa") else sum(1 for r in s.records if r.stage == stage)
    s.current = _question_for_snapshot(data, s.records, s.project_hooks, schema_version)

    # 恢复项目题卡状态，兼容旧分支把题卡状态放在 project_state 里的快照。
    card_state = data.get("project_card_state")
    if not isinstance(card_state, dict):
        legacy_state = data.get("project_state")
        if isinstance(legacy_state, dict) and any(
            key in legacy_state for key in ("intro", "used_points", "reference", "current_card")
        ):
            card_state = legacy_state
    if isinstance(card_state, dict):
        s._used_project_points = [
            (str(item[0]), item[1], str(item[2]))
            for item in card_state.get("used_points", [])
            if isinstance(item, (list, tuple)) and len(item) == 3
        ]
        reference = card_state.get("reference")
        s._project_reference = ([Chunk(**item) for item in reference]
                                if reference is not None else None)
        s._current_project_card = card_state.get("current_card")
        if not s._intro_text:
            s._intro_text = str(card_state.get("intro") or "")
    if "knowledge_reference" in data:
        s._knowledge_reference = [Chunk(**item) for item in (data.get("knowledge_reference") or [])]
    else:
        s._knowledge_reference = s._load_question_reference(s.current, s.stage)
    s._self_intro = s._intro_text
    current_id = s.current.id if s.current else None
    s._pulled_back = any(d.get("action") == "pull_back" and d.get("question_id") == current_id
                         for d in s.decisions)
    s._hint_given = any(d.get("action") == "follow_up_hint" and d.get("question_id") == current_id
                        for d in s.decisions)
    s.evaluator._turn = len(s.evaluations)
    return s


def _get(session_id: str) -> InterviewSession:
    s = SESSIONS.get(session_id)
    if s is not None:
        return s
    data = store.load_session(session_id)
    if data is None:
        raise HTTPException(404, "找不到这场面试，请重新开始")
    s = _resume_session(data)
    return SESSIONS.setdefault(s.session_id, s)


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
    with s.lock:
        if s.finished:
            raise HTTPException(409, "这场面试已经结束")
        if ans.expected_turns is not None and ans.expected_turns != len(s.turns):
            raise HTTPException(409, "面试已更新，请核对最新问题")
        message = s.answer(ans)
        try:
            store.save_session(session_id, s.snapshot())
        except Exception:
            logging.exception("保存面试记录失败：session_id=%s", session_id)
        return MessageResponse(session_id=session_id, message=message)


@app.post("/api/interviews/{session_id}/finish", response_model=MessageResponse)
def finish_interview(session_id: str):
    s = _get(session_id)
    with s.lock:
        if s.finished:
            last = next(t for t in reversed(s.turns) if t["role"] == "interviewer")
            return MessageResponse(
                session_id=session_id,
                message=InterviewerMessage(**last, style=s.style or "standard", difficulty=s.difficulty, finished=True),
            )
        try:
            message = s.finish_early()
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        try:
            store.save_session(session_id, s.snapshot())
        except Exception:
            logging.exception("保存面试记录失败：session_id=%s", session_id)
        return MessageResponse(session_id=session_id, message=message)


@app.get("/api/interviews/{session_id}")
def get_interview(session_id: str):
    s = SESSIONS.get(session_id)
    if s is not None:
        with s.lock:
            return s.snapshot()
    data = store.load_session(session_id)
    if data is not None:
        return data
    raise HTTPException(404, "找不到这场面试，请重新开始")
