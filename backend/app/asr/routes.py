"""同步路由由 FastAPI 放在线程池运行，音频解码和本地推理不阻塞事件循环。"""
from fastapi import APIRouter, HTTPException, UploadFile

from ..schemas import AsrResult
from .audio import AudioError, MAX_BYTES
from .service import transcribe

router = APIRouter()


@router.post("/api/asr", response_model=AsrResult)
def recognize(audio: UploadFile):
    try:
        return transcribe(audio.file.read(MAX_BYTES + 1), audio.filename or "")
    except AudioError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
