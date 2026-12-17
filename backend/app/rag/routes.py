"""检索调试接口。"""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ..schemas import Chunk
from . import _position_ids, search

logger = logging.getLogger(__name__)
MAX_TOP_K = 20
_FIELD_ERRORS = {
    "query": "query 必须是非空字符串",
    "position": "position 必须是非空岗位 ID",
    "top_k": f"top_k 必须是 1 到 {MAX_TOP_K} 之间的整数",
}


class _SearchRequest(BaseModel):
    model_config = ConfigDict(strict=True)

    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    position: str = Field(min_length=1)
    top_k: int = Field(default=5, ge=1, le=MAX_TOP_K)


class _ErrorResponse(BaseModel):
    detail: str


class _SearchRoute(APIRoute):
    """统一调试路由的请求校验错误格式。"""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        route_handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await route_handler(request)
            except RequestValidationError as exc:
                field = exc.errors()[0]["loc"][-1]
                detail = _FIELD_ERRORS.get(field, "请求体必须是包含查询和岗位的 JSON 对象")
                raise HTTPException(status_code=400, detail=detail) from exc

        return handle


router = APIRouter(route_class=_SearchRoute)


@router.post(
    "/api/rag/search",
    response_model=list[Chunk],
    responses={
        400: {"model": _ErrorResponse, "description": "请求参数无效"},
        "4XX": {"model": _ErrorResponse, "description": "请求错误"},
        503: {"model": _ErrorResponse, "description": "知识库暂不可用"},
    },
)
def search_knowledge(req: _SearchRequest) -> list[Chunk]:
    try:
        if req.position not in _position_ids():
            raise HTTPException(status_code=400, detail="position 必须是岗位清单中的 ID")
        return search(req.query, req.position, req.top_k)
    except (OSError, ValueError) as exc:
        logger.exception("检索语料读取失败")
        raise HTTPException(status_code=503, detail="知识库暂不可用，请稍后重试") from exc
