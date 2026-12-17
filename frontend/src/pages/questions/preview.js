// UI-01 独立预览挂载：不经过 router.js 和 App.vue，只验证题库浏览页本身。
// 在 frontend 运行 npm run dev 后打开：
//   /src/pages/questions/preview.html
//   /src/pages/questions/preview.html?mode=empty（空结果）
//   /src/pages/questions/preview.html?mode=slow（加载态）
//   /src/pages/questions/preview.html?mode=fail-once（题目失败后重试成功）
//   /src/pages/questions/preview.html?mode=race（旧请求晚返回，验证忽略过期响应）
//   /src/pages/questions/preview.html?mode=positions-error（岗位加载失败）
// 兼容旧地址 ?empty=1。
import { createApp, h } from 'vue'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import '../../styles/tokens.css'
import QuestionsPage from './QuestionsPage.vue'
import { sampleSource as sampleData } from './sampleSource.js'

const params = new URLSearchParams(location.search)
const mode = params.get('empty') === '1' ? 'empty' : (params.get('mode') ?? 'sample')
const modeLabels = {
  empty: '空结果',
  slow: '加载中',
  'fail-once': '失败重试',
  race: '快速切换',
  'positions-error': '岗位失败',
}
const wait = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds))
let questionRequests = 0

const sampleSource = {
  kind: 'sample',
  label: sampleData.label,
  loadPositions: async () => {
    if (mode === 'slow') await wait(900)
    if (mode === 'positions-error') throw new Error('岗位样例加载失败，请重试')
    return sampleData.positions
  },
  loadQuestions: async ({ position, type }) => {
    questionRequests += 1
    if (mode === 'slow') await wait(900)
    if (mode === 'race') await wait(questionRequests === 1 ? 2000 : 100)
    if (mode === 'empty') return []
    if (mode === 'fail-once' && questionRequests === 1) {
      throw new Error('题目样例加载失败，请重试')
    }
    return sampleData.questions.filter(item => {
      const inPosition = item.position === position || item.position === 'common'
      return inPosition && (type === 'all' || item.type === type)
    })
  },
}

const note = ['独立预览', modeLabels[mode], '页面样例数据（非真实接口）']
  .filter(Boolean)
  .join(' · ')

const app = createApp({
  render: () =>
    h('div', { class: 'preview' }, [
      h('p', { class: 'preview-note' }, note),
      h(QuestionsPage, { source: sampleSource }),
    ]),
})
app.use(ElementPlus)
app.mount('#app')
