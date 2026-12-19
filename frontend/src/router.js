import { createRouter, createWebHistory } from 'vue-router'
import HomePage from './pages/home/HomePage.vue'

const routes = [
  { path: '/', name: 'home', component: HomePage, meta: { title: '选择面试岗位' } },
  {
    path: '/interview/:sessionId', name: 'interview', props: true,
    component: () => import('./pages/interview/InterviewPage.vue'),
    meta: { title: '模拟面试' },
  },
  { path: '/report/:sessionId', name: 'report', component: () => import('./pages/report/ReportPage.vue'), props: true, meta: { title: '评估报告' } },
  { path: '/history', name: 'history', component: () => import('./pages/history/HistoryPage.vue'), meta: { title: '历史记录' } },
  {
    path: '/questions', name: 'questions',
    component: () => import('./pages/questions/QuestionsPage.vue'),
    meta: { title: '题库浏览' },
  },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

const router = createRouter({ history: createWebHistory(import.meta.env.BASE_URL), routes })
router.afterEach((to, from, failure) => {
  if (failure) return
  document.title = `${to.meta.title} · AI 模拟面试`
  // 只记本标签页从选岗或报告进入的场次，不保存作答和录音。
  if (to.name === 'interview' && ['home', 'report'].includes(from.name)) {
    try {
      sessionStorage.setItem('ai-interview.last-session', to.params.sessionId)
    } catch {
      // 浏览器禁用存储时照常进入面试。
    }
  }
})
export default router
