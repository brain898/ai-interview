// 记录当前标签页未结束的面试，切去题库或历史页后再点「模拟面试」可直接回到原会话。
import { readonly, ref } from 'vue'

const KEY = 'ai-interview.active_interview'
const LEGACY_KEY = 'ai-interview.last-session'

function read() {
  try {
    const raw = sessionStorage.getItem(KEY)
    const data = raw ? JSON.parse(raw) : { sessionId: sessionStorage.getItem(LEGACY_KEY) }
    if (typeof data?.sessionId !== 'string' || !/^[\w-]+$/.test(data.sessionId)) return null
    const next = { sessionId: data.sessionId, positionName: typeof data.positionName === 'string' ? data.positionName : '' }
    if (!raw) sessionStorage.setItem(KEY, JSON.stringify(next))
    sessionStorage.removeItem(LEGACY_KEY)
    return next
  } catch {
    // 浏览器禁用存储时仅保存在内存中
  }
  return null
}

const state = ref(read())

export const activeInterview = readonly(state)

export function setActiveInterview(sessionId, positionName = '') {
  if (!sessionId) return
  const next = { sessionId, positionName: positionName || '' }
  state.value = next
  try {
    sessionStorage.setItem(KEY, JSON.stringify(next))
  } catch {}
}

export function clearActiveInterview(sessionId) {
  if (sessionId && state.value?.sessionId !== sessionId) return
  state.value = null
  try {
    sessionStorage.removeItem(KEY)
  } catch {}
}
