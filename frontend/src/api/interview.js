// 面试相关接口（叶文哲）。格式见 docs/接口约定.md 第二节。选岗页也从这里调 positions、parseResume 和 start。

export class ApiError extends Error {
  constructor(status, detail) {
    super(detail)
    this.status = status
  }
}

async function request(method, path, body) {
  let res
  try {
    const isForm = typeof FormData !== 'undefined' && body instanceof FormData
    res = await fetch(path, {
      method,
      headers: body && !isForm ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? (isForm ? body : JSON.stringify(body)) : undefined,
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
  parseResumeFile: (file, position = '') => {
    const form = new FormData()
    form.append('file', file)
    if (position) form.append('position', position)
    return request('POST', '/api/resume/parse', form)
  },
  parseResumeText: (text, position = '') =>
    request('POST', '/api/resume/parse', { text, position }),
  start: ({ position, style = 'standard', pressure, userId = 'anonymous', resumeProfile = null }) => {
    const payload = { position, style, mode: 'mock', user_id: userId }
    if (typeof pressure === 'boolean') payload.pressure = pressure
    if (resumeProfile) payload.resume_profile = resumeProfile
    return request('POST', '/api/interviews', payload)
  },
  // answer 是一轮回答，格式见接口约定第一节第 3 条
  answer: (sessionId, answer) => request('POST', `/api/interviews/${sessionId}/answer`, answer),
  finish: (sessionId) => request('POST', `/api/interviews/${sessionId}/finish`),
  record: (sessionId) => request('GET', `/api/interviews/${sessionId}`),
}
