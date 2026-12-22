# AI 模拟面试与能力提升软件

**在线体验**　[https://interview.wzye.top/](https://interview.wzye.top/)

2026 软服实验室新生实训作品。学生选岗位，用语音或文字和 AI 面试官面一场，面试官会根据回答追问，结束后生成多维度评估报告。

> 2026-12-22 更新。已支持可选 PDF/文本简历脱敏解析与编辑、三种面试模式（练习/标准/压力，与题目难度解耦）、「自我介绍 → 项目深挖 → 场景延伸 → 行为考察 → 技术考察 → 反问」个性化对话链、追问实际问句上下文评分、文字和语音面试（含中英文混合转写）、大模型逐题评估与报告（「简历与表现」证据对照与单题重新作答）、历史记录、题库浏览页与题型筛选。技术题、场景题按岗位和考点锁定四节正文评分；项目环节优先使用题卡检索（BM25 + 向量 RRF），未命中或服务失败时退回项目深挖流程。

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
| 后端 | Python 3.10+、FastAPI、pypdf（本地文本型 PDF 简历解析） |
| 大模型 | DeepSeek（阿里云百炼，OpenAI 兼容接口） |
| 语音识别 | 默认阿里云百炼 qwen3-asr-flash，可选 DeepSeek ASR；离线时用本地 Paraformer 或 faster-whisper |
| 知识库检索 | 技术题、场景题按岗位和考点锁定正文；项目环节题卡检索使用 BM25 + 向量 + RRF，未命中退回项目深挖；词项检索用于调试、报告和单题重答参考 |
| 存储 | SQLite（面试快照、评估报告、历史记录、独立单题重答记录） |

## 目录结构

```
backend/
  app/
    main.py            接口入口
    api/               题库浏览接口
    interview/         面试引擎：环节、追问、难度档位
    evaluation/        回答评估与报告
    rag/               知识库检索
    asr/               语音识别
    schemas.py         模块间数据模型
  tests/               单元测试
frontend/              网页（/questions 为题库浏览页）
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

   打开 <http://localhost:5173>；题库浏览页为 <http://localhost:5173/questions>。

4. 跑测试：`cd backend && python -m pytest -q`。

## 题库浏览与检索

**题库浏览。** `/questions` 从 `/api/positions` 读取岗位，按岗位和题型调用 `GET /api/questions`；列表支持展开参考要点和追问，并处理加载、空结果、失败和重试。题目数据直接来自 `knowledge_base/question_bank/`，不会打包进前端。接口的 `position`、`type` 参数、排序和错误格式见[接口约定](docs/接口约定.md#二后端接口)，样例见[questions.json](docs/接口样例/questions.json)。

**知识库参考。** 技术题、场景题在题目问出时按岗位和考点读取核心讲解、常见误区、优秀回答范例和打分要点四个小节，后续追问复用同一份正文，学生回答不参与检索。自我介绍、行为题和反问不使用知识库参考。

**项目题卡检索。** 项目环节先按「自我介绍 + 最近回答」检索题卡索引（两岗共 155 条主问和追问文本）。查询编码需要 `RAG_EMBED_API_KEY`（默认硅基流动兼容接口，模型 `BAAI/bge-m3`，可配 `RAG_EMBED_BASE_URL`、`RAG_EMBED_MODEL`、`RAG_EMBED_USE_PROXY`），向量和 BM25 结果用 RRF 融合，再由模型从候选中选题并校验学生原话和评分要点。向量或索引异常时先退 BM25；模型没有选中合适题卡时直接退回 `project_dive` 项目深挖流程，不中断面试。题库变更后需在 `backend` 目录运行 `python -m app.rag.project_index` 重建索引；索引文件为 `knowledge_base/project_question_index.json`。

**调试与回退。** 检索调试路由默认关闭，启动后端前设置 `RAG_DEBUG_ENABLED=1` 后可调用 `POST /api/rag/search` 查询知识库片段；面试引擎在项目深挖未命中题卡时也使用本地词项检索。请求格式见[接口约定](docs/接口约定.md#二后端接口)。

## 语音输入

用 Chrome 或 Edge 打开本机的 `http://localhost:5173`，远程访问请使用 HTTPS。在面试页点「录音」，允许麦克风权限。点「完成录音」后上传到后端识别，校对输入框中的文字再发送。「取消」可放弃本次录音。语音识别失败时可以直接打字。

- **百炼识别** 默认使用 `qwen3-asr-flash`。与文字模型共用百炼地址和密钥时，`ASR_BASE_URL` 和 `ASR_API_KEY` 留空即可。使用独立语音服务时，两项都填写。云端识别会将音频发送到所配置的服务。
- **离线识别** 在装好后端依赖的同一 Python 环境中，联网时先运行下方命令缓存模型。需要全程本地转写时，在根目录 `.env` 设置 `ASR_PROVIDER=whisper-local` 并重启后端。优先云端的模式下，识别失败也会尝试使用这份缓存。已有本地模型时，可将 `WHISPER_MODEL` 设成包含 `model.bin` 的 faster-whisper 模型目录。

```bash
python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8')"
```

识别接口接收 WebM、WAV、MP3，单次最长 3 分钟，最大 10 MB。识别时不会临时下载权重。缺少云端密钥和本地模型时仍可文字面试。详见[语音输入测试记录](docs/测试记录/2026-12-14-语音输入与表达统计.md)。

### 中英文和混合回答

原来的录音按钮、`POST /api/asr` 请求和响应字段保持不变。说完再转写，保留原语种，英文缩写和大小写可在发送前校对。每次只选一个云端服务，失败后仅在本机重试。

**本地双语模式**适合演示。在项目根目录执行以下命令，首次准备约 82 MB 的模型，不需要 API 密钥。下载脚本固定模型版本，校验 SHA256。已有的完整缓存可离线复用。

```bash
python -m pip install -r backend/requirements.txt
python scripts/prepare_bilingual_asr.py
```

在根目录 `.env` 设置 `ASR_PROVIDER=paraformer-local` 后重启后端。模型默认保存在用户目录下的 `.cache/ai-interview/paraformer-zh-en`。也可在准备模型前设置 `PARAFORMER_DIR`，相对路径从项目根目录计算。模型来源为 [sherpa-onnx Paraformer 量化模型](https://huggingface.co/csukuangfj/sherpa-onnx-paraformer-zh-small-2024-03-09)。

**兼容旧配置**。未设置 `ASR_PROVIDER` 时仍默认走百炼 `qwen-asr`。云端不可用时先尝试已准备好的本机 Paraformer，再尝试已缓存的 Whisper。显式选择本地模式时不向云端传音频。Whisper 使用多语言模型，按窗口检测语言，避免使用仅支持英语的 `.en` 权重。

**可选 DeepSeek**。在后端的 `.env` 设置 `ASR_PROVIDER=deepseek-asr` 和独立的 `DEEPSEEK_ASR_API_KEY`，重启生效。只向 [DeepSeek ASR](https://api-docs.deepseek.com/zh-cn/guides/asr/) 发送音频，不会复用百炼密钥。服务单次上限为 120 秒，本项目对超过 119 秒的录音在低音量处切段，分段失败时在本机重试整段。请勿提交密钥。

详见[双语转录测试记录](docs/测试记录/2026-12-17-中英双语转录.md)。

## 团队

| 成员 | 负责 |
| --- | --- |
| 叶文哲（队长） | 面试引擎、面试页、模块集成 |
| 杨礼 | 题库与知识库、检索、题库浏览页 |
| 杨智瑜 | 前端骨架、选岗位页、语音输入 |
| 项旭 | 评估与报告、历史记录、测试 |
