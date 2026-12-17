# 前端

Vue 3、Vue Router 4、Vite 和 Element Plus。开发时，Vite 将 `/api` 转发到本地 8000 端口。请按根目录 README 先启动后端。

```bash
npm ci
npm run dev
npm run build
```

- `src/App.vue` 负责导航与页面容器，`src/router.js` 注册路由。`/interview/:sessionId` 与 `/report/:sessionId` 通过属性传入会话编号。
- `src/pages/home/` 调用 `interviewApi.positions()` 和 `interviewApi.start()`。备选岗位来自后端，卡片标签取本地题库的前三个不同技术考点。换题库后重启 Vite 或重新构建可更新标签。
- `src/pages/questions/` 的题库浏览页通过 `src/api/questions.js` 调用 `GET /api/questions`，岗位来自现有 `/api/positions`；筛选、详情、加载、空、失败和重试都在页内处理。`src/pages/questions/preview.html` 是不经过公共路由的页面样例预览入口。
- `src/userId.js` 导出 `getUserId()`，创建面试和查询历史时共用。历史和报告路由暂用公共占位页，页面接入时替换路由的 component 即可。
- `src/styles/tokens.css` 定义颜色、字号和间距。`src/components/common/` 下的 PageHeader 接收 title 和默认插槽，EmptyState 接收 description、action 并触发 action 事件，ErrorBlock 接收 message 并触发 retry 事件。
- 样例别名指向仓库的接口样例目录，例如 `import report from '@samples/report.json'`。
