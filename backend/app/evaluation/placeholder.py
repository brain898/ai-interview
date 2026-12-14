"""占位用的关键词评估器。

只看参考要点里的词有没有出现在回答里，不调大模型。用途：
1. 负责人项旭的大模型评估器写好之前，让引擎能跑通整场面试；
2. 单测里给出可预期的分数；
3. 答辩现场大模型调用失败时兜底。

跑题也只按词判断，宁可漏判不错判：
- 自我介绍：学校、专业、项目、经历这类词一个都没提到，算跑题。
- 技术、项目、场景题：没提到任何计算机相关的词（题库里的要点、考点、触发词，
  加上常见技术词和英文术语），算跑题。说得空泛但沾边的不算。
- 行为题不判，正常回答本来就不用技术词。

接口和正式评估器一样：evaluate(question, answer, chunks) -> TurnEvaluation。
"""
from __future__ import annotations

import re

from ..schemas import Answer, Chunk, Question, TurnEvaluation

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
              "用户", "系统", "模块", "架构", "延迟", "优化", "异步", "同步", "队列", "集群")

ASCII_WORD = re.compile(r"[A-Za-z][A-Za-z0-9.+#-]{2,}")
OFF_TOPIC_TYPES = ("tech", "project", "scene")


def extract_projects(text: str) -> list[str]:
    """从自我介绍里抽项目名。优先取引号里的名字，其次按「做过一个……项目/系统」的说法抽。"""
    names = [n for n in QUOTED_NAME.findall(text)]
    names += [n.strip() for n in PROJECT_PATTERN.findall(text) if n.strip() not in names]
    return list(dict.fromkeys(n for n in names if n))


def _terms(point: str) -> list[str]:
    """把「数组 + 链表 + 红黑树」拆成 [数组, 链表, 红黑树]。"""
    parts = re.split(r"[\s+＋、，,/与和及（）()]+", point)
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


def answer_off_topic(question: Question, low: str, vocab: set[str]) -> bool:
    """回答里一个技术相关的词都没有，就算跑题。low 是转成小写的回答。"""
    if question.type not in OFF_TOPIC_TYPES:
        return False
    if ASCII_WORD.search(low):
        return False
    words = vocab | set(TECH_TERMS) | set(build_vocab([question]))
    return not any(w in low for w in words)


class KeywordEvaluator:
    def __init__(self, questions=None):
        """questions 传入整个题库时，跑题判断用全题库词表；不传只用当前题和常见技术词。"""
        self._turn = 0
        self._vocab = build_vocab(questions or [])

    def evaluate(self, question: Question, answer: Answer, chunks: list[Chunk]) -> TurnEvaluation:
        self._turn += 1
        text = answer.text.strip()
        low = text.lower()

        if question.id == "self_intro":
            projects = extract_projects(text)
            return TurnEvaluation(question_id="self_intro", turn_index=self._turn,
                                  scores={d: 3 for d in ("correctness", "depth", "logic", "job_fit", "fluency")},
                                  overall=3, keywords=projects, off_topic=intro_off_topic(text),
                                  comment="占位评估：自我介绍只提取项目名和判断跑题")

        hit, missed = [], []
        for p in question.key_points:
            terms = _terms(p) or [p]
            (hit if any(t.lower() in low for t in terms) else missed).append(p)
        ratio = len(hit) / len(question.key_points) if question.key_points else 0.6

        gave_up = len(text) < 6 or (len(text) < 40 and any(s in text for s in GIVE_UP_PHRASES))
        keywords = sorted({t for fu in question.follow_ups for t in fu.trigger if t.lower() in low}
                          | {t for p in hit for t in _terms(p) if t.lower() in low})

        off_topic = not gave_up and answer_off_topic(question, low, self._vocab)

        base = 1 if gave_up else round(1 + 4 * ratio, 1)
        length_bonus = 0.5 if len(text) > 120 else 0
        scores = {
            "correctness": base,
            "depth": max(1.0, round(base - 0.5 + length_bonus, 1)),
            "logic": 1.0 if gave_up else 3.0,
            "job_fit": 1.0 if gave_up else 3.0,
            "fluency": 3.0,
        }
        overall = round(sum(scores[d] for d in ("correctness", "depth", "logic", "job_fit")) / 4, 2)
        return TurnEvaluation(
            question_id=question.id, turn_index=self._turn, scores=scores, overall=overall,
            hit_points=hit, missed_points=missed, keywords=keywords, gave_up=gave_up, off_topic=off_topic,
            comment=f"占位评估：命中 {len(hit)}/{len(question.key_points)} 个要点",
        )
