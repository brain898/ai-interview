"""题库浏览接口。数据直接复用 main.py 已加载的 QuestionBank，不另建数据源。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ..interview.question_bank import QuestionBank
from ..schemas import Question


def create_questions_router(
    bank: QuestionBank,
    position_names: dict[str, str],
    type_names: dict[str, str],
) -> APIRouter:
    """生成题目列表路由。

    position 和 type 均可省略。position 只接受岗位清单中的岗位 id，
    查询时同时包含 position 为 common 的共用题；type 取 Question 的四种题型。
    """
    router = APIRouter()
    position_order = {name: index for index, name in enumerate(position_names)}
    type_order = {name: index for index, name in enumerate(type_names)}
    common_rank = len(position_order)

    @router.get("/api/questions", response_model=list[Question])
    def list_questions(
        position: str | None = None,
        type_: str | None = Query(default=None, alias="type"),
    ) -> list[Question]:
        if position is not None and position not in position_names:
            raise HTTPException(400, f"岗位 {position} 不存在，可选：{list(position_names)}")
        if type_ is not None and type_ not in type_names:
            raise HTTPException(400, f"题型 {type_} 不存在，可选：{list(type_names)}")

        questions = bank.questions
        if position is not None:
            questions = [item for item in questions if item.position in (position, "common")]
        if type_ is not None:
            questions = [item for item in questions if item.type == type_]

        def sort_key(item: Question) -> tuple[int, int, str]:
            # 当前岗位题在前、共用题在后；同组按题型顺序，再按题目 ID 升序。
            if position is not None:
                position_rank = 0 if item.position == position else 1
            else:
                position_rank = position_order.get(item.position, common_rank)
            return position_rank, type_order.get(item.type, len(type_order)), item.id

        return sorted(questions, key=sort_key)

    return router
