// 按浏览器实际支持的格式创建录音，避免把 MP4 改名为 WebM 上传。
const formats = [
  ['audio/webm;codecs=opus', 'webm'],
  ['audio/webm', 'webm'],
  ['audio/wav', 'wav'],
  ['audio/mpeg', 'mp3'],
]
const maxBytes = 10 * 1024 * 1024

export function microphoneError(error) {
  switch (error.name) {
    case 'NotAllowedError':
    case 'SecurityError': return '请允许麦克风权限，或改用文字输入'
    case 'NotFoundError': return '未找到麦克风，请改用文字输入'
    case 'NotReadableError': return '麦克风被占用，请关闭其他录音应用'
    default: return '录音中断，请重新录音或改用文字输入'
  }
}

export function recordingFormat() {
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) return null
  return formats.find(([mime]) => window.MediaRecorder?.isTypeSupported?.(mime))
}

// 取最近的麦克风峰值画波形。设备没有音频分析能力时仍可正常录音。
export function monitorLevel(stream, update) {
  let context
  try {
    context = new AudioContext()
    const analyser = context.createAnalyser()
    analyser.fftSize = 1024
    context.createMediaStreamSource(stream).connect(analyser)
    const samples = new Uint8Array(analyser.fftSize)
    const timer = setInterval(() => {
      if (context.state !== 'running') return
      analyser.getByteTimeDomainData(samples)
      let peak = 0
      for (const sample of samples) peak = Math.max(peak, Math.abs(sample - 128))
      update(Math.min(1, Math.sqrt(peak / 64)))
    }, 90)
    return () => { clearInterval(timer); context.close() }
  } catch {
    context?.close()
    return () => {}
  }
}

export function capture(stream, [mimeType, extension], onFinish, onError) {
  const recorder = new MediaRecorder(stream, { mimeType, audioBitsPerSecond: 64000 })
  const chunks = []
  let size = 0
  recorder.ondataavailable = ({ data }) => {
    size += data.size
    if (size > maxBytes) onError('录音超过 10 MB，请重新录音')
    else if (data.size) chunks.push(data)
  }
  recorder.onerror = () => onError('录音中断，请重新录音')
  recorder.onstop = () => {
    if (!size) onError('没有录到声音，请重新录音')
    else onFinish(new File(chunks, `answer.${extension}`, { type: mimeType }))
  }
  stream.getAudioTracks()[0].onended = () => onError('麦克风已断开，请重新录音')
  recorder.start(500)
  return recorder
}
