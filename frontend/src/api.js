// 所有后端请求都走这里，接口格式见 docs/接口约定.md 第二节
async function request(method, path, body) {
  const res = await fetch(path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.detail || `请求失败（${res.status}）`)
  return data
}

export const api = {
  positions: () => request('GET', '/api/positions'),
  start: (position, pressure) => request('POST', '/api/interviews', { position, pressure, mode: 'mock' }),
  answer: (sessionId, text) => request('POST', `/api/interviews/${sessionId}/answer`, { text, input_type: 'text' }),
  record: (sessionId) => request('GET', `/api/interviews/${sessionId}`),
}
