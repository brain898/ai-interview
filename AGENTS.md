# 协作规则

这份文件写给团队成员，也写给大家用的 AI 编程工具（Claude Code、Cursor、Codex 等会自动读它）。让 AI 写代码前，确认它读过这份文件。

## 项目是什么

AI 模拟面试网页：学生选岗位，和 AI 面试官用文字或语音面一场，面试官会追问，结束后出多维度评分报告。软服实验室新生实训作品，12-23 12:00 提交，13:00 答辩。

技术栈：后端 Python + FastAPI，前端 Vue 3 + Vite + Element Plus，图表用 ECharts，存储用 SQLite。

## 谁负责哪里

只改自己负责的目录。要改别人的目录，先在群里说，或者提 PR 请负责人审。

| 负责人 | GitHub | 后端 | 前端页面 | 其他 |
| --- | --- | --- | --- | --- |
| 叶文哲 | brain898 | `backend/app/interview/`、`backend/app/main.py`、`backend/app/llm.py`、`backend/app/config.py` | `pages/interview/` | `docs/接口约定.md`、本文件、合并 PR |
| 杨礼 | MSN77559 | `backend/app/rag/` | `frontend/src/pages/questions/` | `knowledge_base/` |
| 杨智瑜 | yzy66767 | `backend/app/asr/` | 前端骨架（路由、布局、`src/styles/`、`src/components/common/`）、`pages/home/`、录音组件 `src/components/voice/` | 无 |
| 项旭 | xiangxu513 | `backend/app/evaluation/`、`backend/app/storage/` | `pages/report/`、`pages/history/` | `docs/测试记录/` |

`backend/app/schemas.py` 是大家共用的数据格式，改它要同时改 `docs/接口约定.md` 和 `docs/接口样例/`，并且由叶文哲审。

## 开发前先读

1. `docs/接口约定.md`：模块之间传什么数据、有哪些接口、各自先做什么。
2. `docs/接口样例/`：每种数据的样例 JSON。别人的模块没写完时，拿它当假数据。
3. 前端页面另外读 `docs/前端规范.md`。

## 代码规则

- 调大模型一律用 `backend/app/llm.py` 的 `chat()` 或 `chat_json()`，不要另写调用代码。
- API Key 只放 `.env`，不写进代码，不提交。`.env.example` 里只放占位符。
- 岗位不写死，从 `knowledge_base/positions.json` 读。
- 大模型调用失败时要有兜底，不能让整场面试报错中断（具体做法见接口约定）。
- 文件一律 UTF-8 编码。代码注释和文档用中文。
- 不引入接口约定里没有的新依赖、新数据库、新中间件。真需要，先在群里说。

## Git 流程

1. 每天开工前 `git pull`，拿到 main 的最新代码。
2. 新建自己的分支：`git checkout -b <GitHub用户名>/<做什么>`，例：`MSN77559/java-question-bank`。
3. 小步提交，一次提交只做一件事。提交信息用中文写清做了什么，例：`题库：补充 Java 集合框架 8 道题`。
4. 推到 GitHub 后开 Pull Request 合到 main，叶文哲审完合并。不要直接推 main。
5. 用自己的账号提交，提交记录是评分依据之一。

## 怎么算做完

三条都满足才算做完：

1. 代码已经合进 main；
2. 自己完整跑通过一次（后端在 `backend` 目录下 `python -m pytest -q` 全部通过，页面在浏览器里点过）；
3. 在 `docs/测试记录/` 里写了怎么测的、结果如何、出过什么问题。

AI 写的代码，自己要读懂。答辩时老师会追问实现细节，讲不清楚的代码不要提交。

## 运行

见 `README.md` 的「运行」一节。
