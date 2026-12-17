// 题库浏览相关接口。格式见 docs/接口约定.md 第二节。
import { ApiError } from './interview'

async function request(path) {
  let res
  try {
    res = await fetch(path)
  } catch {
    throw new ApiError(0, '连不上后端，请确认后端已启动')
  }
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new ApiError(res.status, data.detail || `请求失败（${res.status}）`)
  return data
}

export const questionsApi = {
  // position、type 均可省略；type 为 all 时不传，让后端返回全部题型。
  list: ({ position, type } = {}) => {
    const params = new URLSearchParams()
    if (position) params.set('position', position)
    if (type && type !== 'all') params.set('type', type)
    const query = params.toString()
    return request(`/api/questions${query ? `?${query}` : ''}`)
  },
}
