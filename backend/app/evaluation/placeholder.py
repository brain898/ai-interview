"""占位用的关键词评估器。

只看参考要点与当轮实际问句里的词有没有出现在回答里，不调大模型。用途：
1. 单测里给出可预期的分数；
2. 答辩现场大模型调用失败时兜底。

跑题也只按词判断，宁可漏判不错判：
- 自我介绍：学校、专业、项目、经历这类词一个都没提到，算跑题。
- 技术、项目、场景题：没提到任何计算机相关的词（题库词表、当轮实际问句词、常见技术词或英文术语），算跑题。
- 追问轮：先判断是否回应了当轮实际问句，不因为没有复述主问题已讲过的要点而判跑题或重复扣分。
- 行为题不判，正常回答本来就不用技术词。
"""
from __future__ import annotations

import re

from ..schemas import Answer, Chunk, EvalContext, Question, TurnEvaluation

GIVE_UP_PHRASES = ("不会", "不知道", "不清楚", "没了解过", "没学过", "忘了")
QUOTED_NAME = re.compile(r"[「“\"]([^」”\"]{2,20})[」”\"]")
PROJECT_PATTERN = re.compile(
    r"(?:做过|做了|开发了|负责过?|参与了?)(?:一个|一款)?"
    r"([^，。,.；;「」“”\"]{2,16}?(?:系统|平台|小程序|网站|App|app)|[^，。,.；;「」“”\"]{2,16}?(?=项目))")

# 自我介绍里只要出现一个，就不算跑题
INTRO_SIGNALS = ("大学", "学院", "学校", "专业", "大一", "大二", "大三", "大四", "研一", "研二", "研三",
                 "本科", "硕士", "年级", "毕业", "项目", "实习", "比赛", "竞赛", "开发", "负责", "做过",
                 "技术栈", "求职", "岗位", "方向", "我叫", "名字")

# 题库词表之外的常见技术词，回答里出现一个就算沾边
TECH_TERMS = ("性能", "内存", "线程", "进程", "并发", "锁", "数据库", "缓存", "接口", "请求", "服务器",
              "前端", "后端", "框架", "算法", "数据结构", "哈希", "网络", "协议", "部署", "代码", "函数", "变量",
              "对象", "页面", "组件", "浏览器", "存储", "索引", "查询", "事务", "日志", "测试",
              "用户", "系统", "模块", "架构", "延迟", "优化", "异步", "同步", "队列", "集群",
              "失效", "击穿", "穿透", "雪崩", "过期", "回源", "降级", "限流", "重试", "超时", "幂等",
              "指标", "基线", "压测", "排查", "定位", "修复", "版本", "状态", "路由", "构建", "项目", "负责")

ASCII_WORD = re.compile(r"[A-Za-z][A-Za-z0-9.+#-]{2,}")
OFF_TOPIC_TYPES = ("tech", "project", "scene")


def extract_projects(text: str) -> list[str]:
    """从自我介绍里抽项目名。优先取引号里的名字，其次按「做过一个……项目/系统」的说法抽。"""
    names = [n for n in QUOTED_NAME.findall(text)]
    names += [n.strip() for n in PROJECT_PATTERN.findall(text) if n.strip() not in names]
    return list(dict.fromkeys(n for n in names if n))


def _terms(point: str) -> list[str]:
    """把「数组 + 链表 + 红黑树」拆成 [数组, 链表, 红黑树]。"""
    parts = re.split(r"[\s+＋、，,./与和及（）()？?：:！!「」“”\"-]+", point)
    return [p for p in parts if len(p) >= 2]


def build_vocab(questions) -> set[str]:
    """把题库里技术、项目、场景题的考点、要点、追问触发词和题干里的英文词汇总成一张词表。"""
    vocab: set[str] = set()
    for q in questions:
        if q.type not in OFF_TOPIC_TYPES:
            continue
        vocab.update(_terms(q.topic))
        for p in q.key_points:
            vocab.update(_terms(p))
        for fu in q.follow_ups:
            vocab.update(t for t in fu.trigger if len(t) >= 2)
        vocab.update(ASCII_WORD.findall(q.question))
    return {v.lower() for v in vocab}


def intro_off_topic(text: str) -> bool:
    return not any(s in text for s in INTRO_SIGNALS)


def answer_off_topic(question: Question, low: str, vocab: set[str],
                     actual_question: str = "") -> bool:
    """回答里一个技术相关的词都没有，就算跑题。low 是转成小写的回答。"""
    if question.type not in OFF_TOPIC_TYPES:
        return False
    if ASCII_WORD.search(low):
        return False
    extra = {t.lower() for t in _terms(actual_question)} if actual_question else set()
    words = vocab | set(TECH_TERMS) | set(build_vocab([question])) | extra
    return not any(w in low for w in words)


class KeywordEvaluator:
    def __init__(self, questions=None):
        """questions 传入整个题库时，跑题判断用全题库词表；不传只用当前题和常见技术词。"""
        self._turn = 0
        self._vocab = build_vocab(questions or [])

    def evaluate(self, question: Question, answer: Answer, chunks: list[Chunk],
                 context: EvalContext | None = None) -> TurnEvaluation:
        self._turn += 1
        text = answer.text.strip()
        low = text.lower()
        actual_q = context.actual_question if context and context.actual_question else question.question
        is_follow_up = bool(context and context.is_follow_up)
        covered = set(context.covered_points) if context else set()

        if question.id == "self_intro":
            projects = extract_projects(text)
            if intro_off_topic(text):
                comment = ("自我介绍没有提到学校、专业、项目或求职方向，面试官很难抓重点。建议按"
                           "“学校专业—项目经历—本人职责—求职方向”重新组织，并补充一个具体结果。")
            elif projects:
                comment = (f"自我介绍提到了{'、'.join(projects[:2])}，但经历还不够具体。建议补充你在项目中"
                           "负责的部分、使用的技术和可量化结果，让面试官能判断你的实际贡献。")
            else:
                comment = ("自我介绍交代了基本背景，但项目或经历不够具体。建议补充项目名称、本人负责的"
                           "部分、遇到的难点和最终结果，避免只罗列课程和奖项。")
            return TurnEvaluation(
                question_id="self_intro", turn_index=self._turn,
                scores={d: 3 for d in ("correctness", "depth", "logic", "job_fit", "fluency")},
                overall=3, keywords=projects, off_topic=intro_off_topic(text),
                comment="占位评估：" + comment, asked_question=actual_q,
            )

        hit, missed = [], []
        for p in question.key_points:
            terms = _terms(p) or [p]
            if any(t.lower() in low for t in terms):
                hit.append(p)
            elif p not in covered:
                missed.append(p)

        gave_up = len(text) < 6 or (len(text) < 40 and any(s in text for s in GIVE_UP_PHRASES))
        keywords = sorted(
            {t for fu in question.follow_ups for t in fu.trigger if t.lower() in low}
            | {t for p in hit for t in _terms(p) if t.lower() in low}
            | {t for t in TECH_TERMS if t in low}
        )[:12]

        off_topic = not gave_up and answer_off_topic(question, low, self._vocab, actual_question=actual_q)

        # 追问轮按实际问句相关性评分，不因未重复主问题已覆盖要点而压低分数
        if is_follow_up and not gave_up and not off_topic:
            q_terms = {t.lower() for t in _terms(actual_q) if len(t) >= 2}
            chunk_terms = {t.lower() for c in chunks for t in _terms(c.topic + " " + c.section) if len(t) >= 2}
            relevant_hits = sum(1 for t in (q_terms | chunk_terms | set(TECH_TERMS)) if t in low)
            follow_ratio = min(1.0, 0.35 + 0.15 * min(4, relevant_hits) + (0.2 if hit else 0.0))
            base = round(1 + 4 * follow_ratio, 1)
        else:
            remaining_total = len(hit) + len(missed)
            ratio = (len(hit) / remaining_total) if remaining_total else 0.6
            base = 1.0 if gave_up else round(1 + 4 * ratio, 1)

        length_bonus = 0.5 if len(text) > 120 else 0.0
        scores = {
            "correctness": min(5.0, base),
            "depth": min(5.0, max(1.0, round(base - 0.5 + length_bonus, 1))),
            "logic": 1.0 if gave_up else (3.5 if len(text) >= 40 and not off_topic else 3.0),
            "job_fit": 1.0 if gave_up else (3.5 if not off_topic and is_follow_up else 3.0),
            "fluency": 3.0,
        }
        overall = round(sum(scores[d] for d in ("correctness", "depth", "logic", "job_fit")) / 4, 2)

        if gave_up:
            comment = ("这道题基本没有作答。建议先复述题目，按“结论—要点—例子”分点回答；即使不确定，"
                       "也先把掌握的部分讲出来，再说明哪里不熟。")
        elif off_topic:
            comment = ("回答没有落在当前问题上。先直接回应问题本身，再补充相关经历；如果要举例，"
                       "说清例子和题目考点的关系，避免答非所问。")
        elif is_follow_up:
            comment = ("针对本轮追问给出了相关思路。建议进一步补充具体触发条件、实现机制与边界处理，"
                       "并结合真实场景说明为什么这样做。")
        elif not question.key_points:
            comment = "回答已给出基本思路。建议补充一个具体例子、取舍依据和结果，让回答更有说服力。"
        elif missed:
            covered_text = "、".join(hit[:3]) if hit else "没有覆盖参考要点"
            comment = (f"能提到{covered_text}，但漏掉了{'、'.join(missed[:3])}。建议先给结论，再逐点展开，"
                       "并说明每个要点的作用或使用场景，避免只停留在名词。")
        else:
            comment = (f"要点覆盖较完整（{len(hit)}/{len(question.key_points)}）。建议再补一个项目中的具体例子，"
                       "说明你在实际场景中如何使用这些知识，以及遇到过什么取舍。")
        return TurnEvaluation(
            question_id=question.id, turn_index=self._turn, scores=scores, overall=overall,
            hit_points=hit, missed_points=missed, keywords=keywords, gave_up=gave_up, off_topic=off_topic,
            comment="占位评估：" + comment, asked_question=actual_q,
        )
