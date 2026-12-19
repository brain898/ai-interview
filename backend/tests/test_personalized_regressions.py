"""第二次独立验收的反例，以及避免误删、误跳题和错误归因的对照组。"""
import re

import pytest
from fastapi.testclient import TestClient

from app import llm, main
from app.config import settings
from app.evaluation.evaluator import LLMEvaluator
from app.evaluation.report import build_report, load_weights
from app.interview.resume import parse_resume_text, sanitize_profile
from app.schemas import ResumeProfile


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(settings, "llm_api_key", "")
    monkeypatch.setattr(main, "SESSIONS", {})


@pytest.mark.parametrize("header", [
    "Java 开发 | 林小测 | 138 0000 0000",
    "姓名 林小测  联系电话 138 0000 0000",
    "林小测-后端开发-13800000000",
    "林小测 | Java 开发 | 138  0000  0000",
    "Java实习生｜林小测｜+86 138\u3000 \t0000 - 0000",
    "Java 后端-林小测",
    "Java 开发 林小测",
    "专业技能：Java\nJava 开发 | 林小测 | 138 0000 0000",
])
def test_model_input_strips_contacts_in_any_column(header, monkeypatch):
    sent = []

    def capture(messages, **kwargs):
        sent.append(messages[-1]["content"])
        return {"skills": ["Java"]}

    monkeypatch.setattr(llm, "chat_json", capture)
    monkeypatch.setattr(settings, "llm_api_key", "intercepted")
    result = parse_resume_text(header + "\n项目经历：图书管理系统，使用 MySQL。")
    assert not result.degraded and len(sent) == 1
    assert "林小测" not in sent[0] and "13800000000" not in re.sub(r"\D", "", sent[0])
    assert "图书管理系统" in sent[0] and "MySQL" in sent[0]


def test_contact_row_preserves_separate_experience_column():
    text = "林小测｜Java 开发｜138 0000 0000｜项目经历：图书管理系统，负责借阅模块"
    project = parse_resume_text(text, use_llm=False).profile.projects[0]
    assert project.name == "图书管理系统" and "借阅" in project.role


def test_structured_fields_keep_short_words_and_remove_grouped_phone():
    profile = ResumeProfile(projects=[dict(name="校园商城", role="后端开发",
                                           summary="订单模块 +86 138  0000  0000")])
    project = sanitize_profile(profile).projects[0]
    assert (project.name, project.role, project.summary) == ("校园商城", "后端开发", "订单模块")


def start_interview(client, position="java_backend"):
    sid = client.post("/api/interviews", json={"position": position}).json()["session_id"]
    path = f"/api/interviews/{sid}"
    intro = "我是软件工程大二学生，学过Java和数据库，想应聘后端方向。"
    assert client.post(path + "/answer", json={"text": intro}).json()["message"]["stage"] == "project"
    return sid, path


@pytest.mark.parametrize("text", [
    "没有。", "还没做过。", "我目前还没有任何实践经验。", "都没做过", "没做过，也没写过。", "没什么项目",
])
def test_no_experience_only_exempts_the_confirmation(text):
    with TestClient(main.app) as client:
        sid, path = start_interview(client)
        msg = client.post(path + "/answer", json={"text": text}).json()["message"]
        assert "假设" in msg["text"] and msg["stage"] == "project"
        session = main.SESSIONS[sid]
        assert session.turns[-2]["scored"] is False and not session.records[0].turn_scores
        client.post(path + "/answer", json={"text": "没有。"})
        assert len(session.records[0].turn_scores) == 1


@pytest.mark.parametrize("text", [
    "没有做过实习，但我做过校园商城系统，负责订单模块，用了Redis。",
    "没做过商业项目，不过做过校园商城系统，负责订单模块。",
    "我做过校园商城系统，负责订单模块，暂时没有实习经历。",
])
def test_denial_does_not_erase_actual_coursework(text):
    with TestClient(main.app) as client:
        sid, path = start_interview(client)
        msg = client.post(path + "/answer", json={"text": text}).json()["message"]
        state = main.SESSIONS[sid].project_state
        assert state.selected_project == "校园商城系统" and not state.hypothetical_mode
        assert "订单" in state.facts.contribution and "校园商城系统" in msg["text"]


@pytest.mark.parametrize("position,term,answer", [
    ("java_backend", "库存", "订单表用请求号去重，库存表按商品编号做条件更新，事务失败回滚。"),
    ("web_frontend", "组件", "父组件管理搜索条件和列表状态，子组件发事件，旧请求用序号丢弃。"),
])
def test_hypothetical_rubric_survives_restart_and_retry(position, term, answer, monkeypatch):
    seen = []
    evaluate = LLMEvaluator.evaluate

    def spy(self, question, *args, **kwargs):
        seen.append(question.key_points)
        return evaluate(self, question, *args, **kwargs)

    monkeypatch.setattr(LLMEvaluator, "evaluate", spy)
    with TestClient(main.app) as client:
        sid, path = start_interview(client, position)
        client.post(path + "/answer", json={"text": "暂时没有。"})
        points = main.SESSIONS.pop(sid).current.key_points
        assert term in "".join(points)
        client.post(path + "/answer", json={"text": answer})
        client.post(path + "/finish")
        report = client.post(path + "/report").json()
        q = report["per_question"][0]
        assert term in q["reference_answer"] and "真实项目" not in q["reference_answer"]
        retry = client.post("/api/reports/" + report["report_id"] + "/retry",
                            json={"question_id": q["question_id"], "answer": {"text": answer}})
        assert retry.status_code == 200
        assert seen[-2:] == [points, points]
        assert retry.json()["score_delta"] is None and not retry.json()["added_points"]
        changed = client.post("/api/reports/" + report["report_id"] + "/retry",
                              json={"question_id": q["question_id"], "answer": {"text": "不会"}})
        assert changed.json()["score_delta"] == round(changed.json()["new_score"] - q["score"], 2)


@pytest.mark.parametrize("qid,related,untested", [
    ("fe-tech-011", "Vue", ["Pinia", "Vuex", "Vue 2"]),
    ("fe-tech-009", "Promise", ["Axios"]),
    ("java-tech-007", "Spring IoC", ["Spring Boot", "Spring Cloud", "Spring MVC"]),
    ("java-tech-005", "MySQL", ["PostgreSQL", "SQLite", "NoSQL"]),
])
def test_topic_is_not_evidence_of_a_specific_library(qid, related, untested):
    q = main.BANK.by_id[qid]
    weights = load_weights(q.position)
    record = dict(
        session_id="s_evidence", position=q.position, created_at="2026-12-19", finished=True,
        stage="tech", tier="probing", tier_trace=[], decisions=[],
        resume_profile={"skills": [{"name": name} for name in [related, *untested]]},
        turns=[dict(role="interviewer", question_id=qid, text=q.question),
               dict(role="student", question_id=qid, text="，".join(q.key_points))],
        evaluations=[dict(question_id=qid, turn_index=1, scores=dict.fromkeys(weights, 4), overall=4)],
        questions=[dict(question_id=qid, topic=q.topic, stage="tech", score=4, follow_ups=0)],
    )
    items = {item.claim: item for item in build_report(record, weights).resume_alignment}
    assert items[related].status == "supported"
    for name in untested:
        assert items[name].status == "not_tested"
        assert not items[name].question_ids and not items[name].evidence and not items[name].suggestion

    # 实际追问具体框架时，保留该轮证据，不能借主问高分替追问背书。
    name = untested[0]
    record["turns"].extend([dict(role="interviewer", question_id=qid, text=f"{name} 怎么用？"),
                            dict(role="student", question_id=qid, text="不会")])
    record["evaluations"].append(dict(question_id=qid, turn_index=2, scores=dict.fromkeys(weights, 1),
                                      overall=1, missed_points=["缺少说明"]))
    record["questions"][0].update(score=2.95, follow_ups=1)
    item = next(x for x in build_report(record, weights).resume_alignment if x.claim == name)
    assert item.status == "partial" and len(item.evidence) == 1
    assert name in item.evidence[0] and "1.0" in item.performance
