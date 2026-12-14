<script setup>
import { ref, watch, onBeforeUnmount } from 'vue'
import { Microphone, Check, Refresh, CircleCheck } from '@element-plus/icons-vue'
import { transcribe } from '../../api/asr'
import { capture, microphoneError, monitorLevel, recordingFormat } from './recorder'

const props = defineProps({ disabled: Boolean, duration: Number })
const emit = defineEmits(['result', 'error', 'busy'])
const phase = ref('idle')
const elapsed = ref(0)
const levels = ref([])
let stream, recorder, releaseMeter, timer, limitTimer, controller, retryFile
// 每次取消使旧的权限回调、录音尾包和识别响应失效。
let revision = 0

function timeLabel(seconds) {
  return [Math.floor(seconds / 60), seconds % 60].map(n => String(n).padStart(2, '0')).join(':')
}

function release() {
  clearInterval(timer)
  clearTimeout(limitTimer)
  releaseMeter?.()
  releaseMeter = null
  if (recorder?.state === 'recording') recorder.stop()
  recorder = null
  stream?.getTracks().forEach(track => track.stop())
  stream = null
}

function reset() {
  revision++
  controller?.abort()
  controller = null
  retryFile = null
  release()
  phase.value = 'idle'
  emit('busy', false)
}

function fail(message, file) {
  reset()
  retryFile = file
  if (file) phase.value = 'retry'
  emit('error', message)
}

async function recognize(file) {
  const id = ++revision
  phase.value = 'upload'
  emit('busy', true)
  controller = new AbortController()
  const request = controller
  const timeout = setTimeout(() => request.abort(), 90000)
  try {
    const result = await transcribe(file, request.signal)
    if (id !== revision) return
    reset()
    emit('result', result)
  } catch (error) {
    if (id !== revision) return
    const message = request.signal.aborted ? '识别超时，请重试或改用文字输入' : error.message
    fail(message, !error.status || error.status >= 500 ? file : null)
  } finally {
    clearTimeout(timeout)
  }
}

function stop() {
  if (phase.value !== 'recording') return
  phase.value = 'upload'
  release()
}

async function start() {
  if (props.disabled) return
  const format = recordingFormat()
  if (!format) {
    fail(window.isSecureContext ? '浏览器不支持录音，请改用文字输入' : '请使用 HTTPS 或本机地址录音')
    return
  }

  const id = ++revision
  retryFile = null
  phase.value = 'request'
  emit('busy', true)
  try {
    const source = await navigator.mediaDevices.getUserMedia({ audio: true })
    if (id !== revision) {
      source.getTracks().forEach(track => track.stop())
      return
    }
    stream = source
    recorder = capture(stream, format, file => {
      if (id !== revision) return
      release()
      recognize(file)
    }, message => { if (id === revision) fail(message) })
    phase.value = 'recording'
    elapsed.value = 0
    levels.value = Array(40).fill(0)
    releaseMeter = monitorLevel(stream, level => {
      levels.value.shift()
      levels.value.push(level)
    })
    const started = performance.now()
    timer = setInterval(() => { elapsed.value = Math.floor((performance.now() - started) / 1000) }, 200)
    // 给最后一帧的编码填充留出余量。
    limitTimer = setTimeout(stop, 179500)
  } catch (error) {
    if (id === revision) fail(microphoneError(error))
  }
}

watch(() => props.disabled, disabled => { if (disabled) reset() })
onBeforeUnmount(reset)
</script>

<template>
  <div class="voice" :class="{ active: phase === 'recording' }">
    <template v-if="phase === 'recording'">
      <span class="time" role="timer" aria-label="录音时长">
        <i></i>{{ timeLabel(elapsed) }}<span class="max">/ 03:00</span>
      </span>
      <span class="waveform" aria-hidden="true">
        <i v-for="(level, i) in levels" :key="i" :style="{ transform: 'scaleY(' + (0.12 + level * 0.88) + ')' }" />
      </span>
      <el-button text @click="reset">取消</el-button>
      <el-button :icon="Check" @click="stop">完成录音</el-button>
    </template>
    <template v-else-if="phase === 'upload' || phase === 'request'">
      <span class="pending" role="status">{{ phase === 'upload' ? '正在转写' : '等待麦克风权限' }}</span>
      <el-button text @click="reset">取消</el-button>
    </template>
    <template v-else>
      <span v-if="duration && phase === 'idle'" class="transcribed" role="status">
        <el-icon><CircleCheck /></el-icon>已转写 {{ timeLabel(Math.round(duration)) }}
      </span>
      <el-button v-if="phase === 'retry'" :icon="Refresh" :disabled="disabled"
                 @click="recognize(retryFile)">重试识别</el-button>
      <el-button :icon="Microphone" :disabled="disabled" @click="start">
        {{ phase === 'retry' ? '重新录音' : '录音' }}
      </el-button>
    </template>
  </div>
</template>

<style scoped>
.voice, .time, .pending, .waveform, .transcribed {
  display: flex;
  align-items: center;
  gap: var(--space-1);
}
.voice {
  min-width: 0;
  flex: 1;
  justify-content: flex-end;
  flex-wrap: wrap;
  font-size: var(--font-small);
}
.voice .el-button { margin: 0; }
.transcribed { margin-right: auto; color: var(--muted); }
.transcribed .el-icon { color: var(--el-color-success); font-size: var(--font-body); }
.max { font-weight: normal; color: var(--muted); }
.active {
  color: var(--el-color-primary-dark-2);
  background: var(--tint);
  border-radius: var(--space-1);
  padding: var(--space-1) var(--space-1) var(--space-1) var(--space-2);
}
.time { font-variant-numeric: tabular-nums; font-weight: 600; }
.time i, .pending::before {
  content: '';
  width: var(--space-1);
  height: var(--space-1);
  border-radius: 50%;
  background: var(--primary);
}
.waveform {
  flex: 1;
  max-width: 400px;
  min-width: 0;
  justify-content: space-evenly;
  margin-right: auto;
  overflow: hidden;
  gap: 0;
  mask-image: linear-gradient(90deg, transparent, var(--ink) 24%);
}
.waveform i {
  background: var(--primary);
  width: 3px;
  border-radius: var(--space-1);
  height: var(--space-3);
}
.pending { color: var(--muted); }
@media (prefers-reduced-motion: no-preference) {
  .waveform i { transition: transform 90ms linear; }
  .pending::before { animation: pulse 1s ease-in-out infinite alternate; }
  @keyframes pulse { to { opacity: .25; } }
}
@media (max-width: 520px) {
  .voice .el-button { font-size: var(--font-small); padding-inline: var(--space-1); }
  .active { padding-left: var(--space-1); }
  .max { display: none; }
  .waveform i:nth-child(-n+28) { display: none; }
}
</style>
