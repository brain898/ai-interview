# AI 模拟面试与能力提升软件

2026 软服实验室新生实训作品。学生选岗位，用语音或文字和 AI 面试官面一场，面试官会根据回答追问，结束后生成多维度评估报告。

> 当前是骨架版（2026-12-11）：文字面试的完整流程已经跑通；语音输入、正式评估、报告页、知识库检索还在开发。

## 提交材料位置

| 材料 | 路径 |
| --- | --- |
| 项目源代码 | `backend/`（后端）、`frontend/`（前端） |
| 本地知识库资料 | `knowledge_base/`（题库 `question_bank/`，知识库 `knowledge/`） |
| 工程开发过程文档 | `docs/`（需求、设计、接口约定、测试记录、会议纪要） |

## 技术栈

| 部分 | 选型 |
| --- | --- |
| 前端 | Vue 3 + Vite + Element Plus |
| 后端 | Python 3.10+、FastAPI |
| 大模型 | DeepSeek（阿里云百炼，OpenAI 兼容接口） |
| 语音识别 | 阿里云百炼 qwen3-asr-flash；断网时用本地 faster-whisper |
| 知识库检索 | BM25 + 向量混合检索（开发中） |
| 存储 | SQLite（开发中） |

## 目录结构

```
backend/
  app/
    main.py            接口入口
    interview/         面试引擎：环节、追问、难度档位
    evaluation/        回答评估与报告
    rag/               知识库检索
    asr/               语音识别
  tests/               单元测试
frontend/              网页
knowledge_base/
  positions.json       岗位清单
  question_bank/       题库（JSON）
  knowledge/           知识库（Markdown）
AGENTS.md              协作规则：谁负责哪里、Git 流程、怎么算做完（AI 工具也读它）
docs/                  过程文档
  接口约定.md          模块之间的数据格式和接口，开发前先读
  前端规范.md          页面结构、视觉规则、各页面做什么
  接口样例/            各数据格式的样例 JSON，开发时当假数据用
scripts/               联调脚本、语音识别实测
```

## 运行

需要 Python 3.10 以上和 Node.js 18 以上。

1. 配置密钥：复制 `.env.example` 为 `.env`，填入大模型的 `LLM_API_KEY`。
2. 启动后端：

   ```bash
   cd backend
   pip install -r requirements.txt
   uvicorn app.main:app --reload --port 8000
   ```

   打开 <http://127.0.0.1:8000/api/health>，看到 `"ok": true` 即可。

3. 启动前端（另开一个终端）：

   ```bash
   cd frontend
   npm install
   npm run dev
   ```

   打开 <http://localhost:5173>。

4. 跑测试：`cd backend && python -m pytest -q`。

## 团队

| 成员 | 负责 |
| --- | --- |
| 叶文哲（队长） | 面试引擎、面试页、模块集成 |
| 杨礼 | 题库与知识库、检索、题库浏览页 |
| 杨智瑜 | 前端骨架、选岗位页、语音输入 |
| 项旭 | 评估与报告、历史记录、测试 |
