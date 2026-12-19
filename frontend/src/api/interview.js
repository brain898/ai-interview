// 面试相关接口（叶文哲）。格式见 docs/接口约定.md 第二节。选岗页也从这里调 positions 和 start。

export class ApiError extends Error {
  constructor(status, detail) {
    super(detail)
    this.status = status
  }
}

async function request(method, path, body) {
  let res
  try {
    res = await fetch(path, {
      method,
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new ApiError(0, '连不上后端，请确认后端已启动')
  }
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new ApiError(res.status, data.detail || `请求失败（${res.status}）`)
  return data
}

export const interviewApi = {
  positions: () => request('GET', '/api/positions'),
  start: ({ position, pressure = false, userId = 'anonymous' }) =>
    request('POST', '/api/interviews', { position, pressure, mode: 'mock', user_id: userId }),
  // answer 是一轮回答，格式见接口约定第一节第 3 条
  answer: (sessionId, answer) => request('POST', `/api/interviews/${sessionId}/answer`, answer),
  finish: (sessionId) => request('POST', `/api/interviews/${sessionId}/finish`),
  record: (sessionId) => request('GET', `/api/interviews/${sessionId}`),
}
