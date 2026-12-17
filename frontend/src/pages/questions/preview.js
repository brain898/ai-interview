// UI-01 独立预览挂载：不经过 router.js 和 App.vue，只验证题库浏览页本身。
// 在 frontend 运行 npm run dev 后打开：
//   /src/pages/questions/preview.html
//   /src/pages/questions/preview.html?empty=1（空题目列表，验证空状态）
import { createApp, h } from 'vue'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import '../../styles/tokens.css'
import QuestionsPage from './QuestionsPage.vue'
import { sampleSource } from './sampleSource.js'

const empty = new URLSearchParams(location.search).get('empty') === '1'
const source = empty ? { ...sampleSource, questions: [] } : sampleSource

const app = createApp({
  render: () =>
    h('div', { class: 'preview' }, [
      h('p', { class: 'preview-note' }, '独立预览 · 页面样例数据（非真实接口）'),
      h(QuestionsPage, { source }),
    ]),
})
app.use(ElementPlus)
app.mount('#app')
