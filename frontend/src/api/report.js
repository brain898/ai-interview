// 报告与历史记录接口（项旭）。格式见 docs/接口约定.md 第二节。
import { ApiError } from './interview'

async function request(method, path) {
  let res
  try {
    res = await fetch(path, { method })
  } catch {
    throw new ApiError(0, '连不上后端，请确认后端已启动')
  }
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new ApiError(res.status, data.detail || `请求失败（${res.status}）`)
  return data
}

export const reportApi = {
  generate: (sessionId) => request('POST', `/api/interviews/${sessionId}/report`),
  get: (reportId) => request('GET', `/api/reports/${reportId}`),
  history: ({ userId = 'anonymous', position } = {}) => {
    const params = new URLSearchParams({ user_id: userId })
    if (position) params.set('position', position)
    return request('GET', `/api/history?${params.toString()}`)
  },
  weakTopics: ({ userId = 'anonymous', position } = {}) => {
    const params = new URLSearchParams({ user_id: userId })
    if (position) params.set('position', position)
    return request('GET', `/api/weak-topics?${params.toString()}`)
  },
}
