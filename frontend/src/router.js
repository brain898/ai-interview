import { createRouter, createWebHistory } from 'vue-router'
import HomePage from './pages/home/HomePage.vue'
import PendingPage from './components/common/PendingPage.vue'

const routes = [
  { path: '/', name: 'home', component: HomePage, meta: { title: '选择面试岗位' } },
  {
    path: '/interview/:sessionId', name: 'interview', props: true,
    component: () => import('./pages/interview/InterviewPage.vue'),
    meta: { title: '模拟面试' },
  },
  // 其他模块接入时替换 component，不往队友的页面目录写占位文件。
  { path: '/report/:sessionId', name: 'report', component: () => import('./pages/report/ReportPage.vue'), props: true, meta: { title: '评估报告' } },
  { path: '/history', name: 'history', component: () => import('./pages/history/HistoryPage.vue'), meta: { title: '历史记录' } },
  { path: '/questions', name: 'questions', component: PendingPage, meta: { title: '题库浏览' } },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

const router = createRouter({ history: createWebHistory(import.meta.env.BASE_URL), routes })
router.afterEach(to => { document.title = `${to.meta.title} · AI 模拟面试` })
export default router
