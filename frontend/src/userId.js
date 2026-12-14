// 历史记录页与选岗位页共用。浏览器禁用存储时，在本次运行中复用同一个 ID。
const key = 'ai-interview.user_id'
let current

export function getUserId() {
  if (current) return current
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  const id = Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('')
  try {
    current = localStorage.getItem(key) || id
    if (current === id) localStorage.setItem(key, id)
  } catch {
    current = id
  }
  return current
}
