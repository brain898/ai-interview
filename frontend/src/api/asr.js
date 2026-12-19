// 文件名带实际编码的扩展名，multipart 边界交给浏览器填写。
export async function transcribe(file, signal) {
  const data = new FormData()
  data.append('audio', file)
  let response
  try {
    response = await fetch('/api/asr', { method: 'POST', body: data, signal })
  } catch (error) {
    if (signal.aborted) throw error
    throw new Error('网络中断，请重试或改用文字输入', { cause: error })
  }
  const result = await response.json().catch(() => null)
  if (!response.ok) {
    const fallback = response.status === 429 ? '请求过多，请稍后重试' : '识别失败，请重试或改用文字输入'
    const message = typeof result?.detail === 'string' ? result.detail : fallback
    const error = new Error(message)
    error.status = response.status
    throw error
  }
  if (typeof result?.text !== 'string' || !result.text.trim() ||
      typeof result.provider !== 'string' || !result.provider.trim() ||
      !Number.isFinite(result.duration_sec) || result.duration_sec <= 0) {
    throw new Error('未收到有效转写，请重试或改用文字输入')
  }
  return result
}
