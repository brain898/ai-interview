# 题库

字段和题量要求见 [接口约定](../../docs/接口约定.md#1-题目杨礼)。题库按岗位加载，共用行为题位于 [common.json](common.json)。

两岗各有 30 道技术题、10 个项目模板和 8 道场景题，另有 10 道共用行为题。难度 1/2/3 的技术题分布为 Java 7/13/10、Web 8/13/9。按题目 ID 可从考点清单回查技术题和场景题的正文。 [考点清单](../README.md)

两岗单场配额均通过。题库契约与题量测试共 16 项通过。

## 项目追问试点

两岗各有 38 道技术与场景题，共 76 道主问题、79 条追问，合计 155 条可检索文本。每道主问题和每条追问分别编码，追问带上考点与父题问句。先按岗位过滤，再按余弦相似度排序；同一题目 ID 只保留最高分，记录命中的追问下标，最多返回前 5 张不同题卡。两岗的项目模板均可用于收集项目细节。

[试点评分映射](../project_follow_up_rubrics.json) 覆盖 14 张题卡、23 个可评分范围，以题目 ID、从零开始的追问下标和本轮评分点 ID 定位。主问题用 `null` 表示下标。`original` 用于发现原问句的改动，`focus` 约束问句，`key_points` 只列该轮需要回答的内容。`evidence` 引用与该题岗位、考点完全一致的正文小节及原文。复合追问可以有多个独立的评分点，例如 Redis 拿锁后二查与未获锁时的处理。

检索入口为对照保留 `lexical`、`bm25`、`main_vector`、`all_vector`、`rrf` 和 `bm25_rerank` 模式。当前默认用 `rrf`：BM25 与全量向量各取前五张题卡，按名次做 RRF。`bm25_rerank` 先取稠密前 20 张题卡，再用 BM25 重排。

默认题卡向量在 [project_question_index.json](../project_question_index.json)，加载时核对模型、题库指纹、行数和向量维数。查询向量编码读取 `RAG_EMBED_API_KEY`、`RAG_EMBED_BASE_URL`、`RAG_EMBED_MODEL`，密钥只放 `.env`；重建索引在 `backend` 目录运行 `python -m app.rag.project_index`。
