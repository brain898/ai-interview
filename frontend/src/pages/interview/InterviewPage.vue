<script setup>
// 面试页（叶文哲）。路由 /interview/:sessionId，路由配置里写 props: true，sessionId 作为属性传进来。
// 进页面先拉会话记录恢复对话，所以刷新页面、从别的页面跳进来都能接着面。
// 不显示环节进度条，环节切换由面试官的话自然带出，保持沉浸感。
import { ref, computed, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { onBeforeRouteLeave, useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import { interviewApi } from '../../api/interview'
import { clearActiveInterview, setActiveInterview } from '../../activeInterview'
import PageHeader from '../../components/common/PageHeader.vue'
import EmptyState from '../../components/common/EmptyState.vue'
import ErrorBlock from '../../components/common/ErrorBlock.vue'
import InterviewerAvatar from './InterviewerAvatar.vue'
import VoiceInput from '../../components/voice/VoiceInput.vue'

const props = defineProps({ sessionId: { type: String, required: true } })
const router = useRouter()

const loading = ref(true)
const loadError = ref(null)      // { status, message }
const positionName = ref('')
const messages = ref([])         // [{ role: 'interviewer' | 'student', text }]
const finished = ref(false)

const input = ref('')
const sending = ref(false)
const finishing = ref(false)
const sendError = ref(null)
const voiceError = ref('')
const recording = ref(false)
const voice = ref(null)          // 本轮累计识别结果，学生清空输入框后作废
const listEl = ref(null)
const speaking = ref(false)       // 头像是否播说话段
let speakTimer = null
let pendingSync = null
let skipLeaveGuard = false
let unmounted = false

const canSend = computed(() => input.value.trim() && !recording.value && !sending.value && !finishing.value && !finished.value)

const hasUnsubmittedAnswer = computed(() => !finished.value && (recording.value || sending.value || input.value.trim()))

function onBeforeUnload(event) {
  if (!hasUnsubmittedAnswer.value) return
  event.preventDefault()
  event.returnValue = true
}

onMounted(() => {
  window.addEventListener('beforeunload', onBeforeUnload)
  load()
})
onBeforeUnmount(() => {
  unmounted = true
  clearTimeout(speakTimer)
  window.removeEventListener('beforeunload', onBeforeUnload)
})

onBeforeRouteLeave(async (to) => {
  if (skipLeaveGuard) return
  if (to.name === 'report' && to.params.sessionId === props.sessionId) return
  if (!hasUnsubmittedAnswer.value) return
  try {
    await ElMessageBox.confirm('离开可能丢失未提交的回答', '离开面试', {
      confirmButtonText: '离开面试',
      cancelButtonText: '继续面试',
    })
  } catch {
    return false
  }
})

// 面试官不出声，说话段只是动画。时长按一般阅读速度估：每字 0.22 秒，最短 2.5 秒，最长 15 秒
function speak(text) {
  clearTimeout(speakTimer)
  speaking.value = !finished.value
  if (finished.value) return
  speakTimer = setTimeout(() => { speaking.value = false }, Math.min(15000, Math.max(2500, text.length * 220)))
}

async function load() {
  loading.value = true
  loadError.value = null
  try {
    const [record, positions] = await Promise.all([
      interviewApi.record(props.sessionId),
      interviewApi.positions().catch(() => []),
    ])
    if (unmounted) return
    positionName.value = positions.find((p) => p.id === record.position)?.name || record.position
    messages.value = record.turns.map((t) => ({ role: t.role, text: t.text }))
    finished.value = record.finished
    if (record.finished) {
      clearActiveInterview(props.sessionId)
    } else {
      setActiveInterview(props.sessionId, positionName.value)
    }
    if (pendingSync) {
      if (messages.value[pendingSync.expected_turns]?.text === pendingSync.text) {
        voice.value = null
      } else {
        input.value = pendingSync.text
        voiceError.value = '面试已更新，请核对最新问题'
      }
      pendingSync = null
    }
  } catch (e) {
    loadError.value = { status: e.status, message: e.message }
    if (e.status === 404) clearActiveInterview(props.sessionId)
  } finally {
    loading.value = false
  }
  if (loadError.value) return
  scrollDown(false)
  const last = messages.value.at(-1)
  if (last?.role === 'interviewer') speak(last.text)
}

// 进页面恢复对话时直接跳到底，答题过程中平滑滚动
async function scrollDown(smooth = true) {
  await nextTick()
  listEl.value?.scrollTo({ top: listEl.value.scrollHeight, behavior: smooth ? 'smooth' : 'auto' })
}

function buildAnswer(text) {
  if (!voice.value) return { text, input_type: 'text' }
  return {
    text,
    input_type: 'voice',
    duration_sec: voice.value.duration_sec,
    asr: { provider: voice.value.provider, raw_text: voice.value.text, edited: text !== voice.value.text.trim() },
  }
}

async function send() {
  if (!canSend.value) return
  voiceError.value = ''
  const text = input.value.trim()
  const answer = { ...buildAnswer(text), expected_turns: messages.value.length }
  messages.value.push({ role: 'student', text })
  input.value = ''
  sending.value = true
  sendError.value = null
  scrollDown()
  try {
    const r = await interviewApi.answer(props.sessionId, answer)
    if (!r?.message?.text) throw new Error('回复异常，请重试')
    voice.value = null
    messages.value.push({ role: 'interviewer', text: r.message.text })
    finished.value = r.message.finished
    if (r.message.finished) clearActiveInterview(props.sessionId)
    speak(r.message.text)
  } catch (e) {
    // 发送失败：撤回刚才那条，把文字放回输入框，学生点「重试」或改了再发
    messages.value.pop()
    if (e.status === 409) {
      // 请求可能已经成功，只是响应丢失。刷新记录，绝不自动把旧回答投给下一题。
      pendingSync = answer
      await load()
    } else if (e.status === 404) {
      loadError.value = { status: 404, message: e.message }
    } else {
      input.value = text
      sendError.value = { message: e.message, retryAnswer: true }
    }
  } finally {
    sending.value = false
    scrollDown()
  }
}

function openReport() {
  return router.push({ name: 'report', params: { sessionId: props.sessionId } })
}

async function finishInterview() {
  try {
    await ElMessageBox.confirm('将按已回答的题目生成报告', '结束面试', {
      confirmButtonText: '结束面试',
      cancelButtonText: '继续面试',
    })
  } catch {
    return
  }
  finishing.value = true
  sendError.value = null
  voiceError.value = ''
  try {
    const { message } = await interviewApi.finish(props.sessionId)
    messages.value.push({ role: 'interviewer', text: message.text })
    finished.value = true
    clearActiveInterview(props.sessionId)
    speak(message.text)
    await openReport()
  } catch (e) {
    sendError.value = { message: e.message }
  } finally {
    finishing.value = false
  }
}

async function restartInterview() {
  try {
    await ElMessageBox.confirm('当前面试不会生成报告，确定重新选岗？', '重新选岗', {
      confirmButtonText: '重新选岗',
      cancelButtonText: '继续面试',
    })
  } catch {
    return
  }
  clearActiveInterview(props.sessionId)
  skipLeaveGuard = true
  try {
    await router.push('/')
  } finally {
    skipLeaveGuard = false
  }
}

function onKeydown(e) {
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
    e.preventDefault()
    send()
  }
}

function onInput(value) {
  voiceError.value = ''
  sendError.value = null
  if (value.trim()) {
    clearTimeout(speakTimer)
    speaking.value = false
  } else {
    voice.value = null
  }
}

function onVoiceResult(result) {
  // 录音只追加到草稿，原始识别文字单独保留，发送时再判断有没有编辑。
  const previous = voice.value
  voice.value = previous ? {
    ...result,
    provider: previous.provider === result.provider ? result.provider : 'mixed',
    text: previous.text + '\n' + result.text,
    duration_sec: Number((previous.duration_sec + result.duration_sec).toFixed(3)),
  } : result
  input.value = input.value.trim() ? input.value.trimEnd() + '\n' + result.text : result.text
  voiceError.value = ''
  sendError.value = null
}

function onVoiceError(message) {
  voiceError.value = message
}

function onVoiceBusy(busy) {
  recording.value = busy
  if (busy) {
    clearTimeout(speakTimer)
    speaking.value = false
    voiceError.value = ''
  }
}
</script>

<template>
  <section class="interview" aria-label="模拟面试">
    <el-skeleton v-if="loading" :rows="6" animated role="status" aria-label="正在加载面试" />

    <EmptyState v-else-if="loadError?.status === 404" description="没有找到这场面试"
                action="选择岗位" @action="router.push('/')" />
    <ErrorBlock v-else-if="loadError" :message="loadError.message" @retry="load" />

    <template v-else>
      <PageHeader :title="positionName">
        <div v-if="!finished" class="header-actions">
          <el-button text :disabled="sending || recording || finishing"
                     @click="restartInterview">重新选岗</el-button>
          <el-button text :disabled="sending || recording" :loading="finishing"
                     @click="finishInterview">结束面试</el-button>
        </div>
      </PageHeader>
      <InterviewerAvatar :session-id="sessionId" :speaking="speaking" :finished="finished" />

      <div ref="listEl" class="list" aria-live="polite">
        <div v-for="(m, i) in messages" :key="i" :class="['msg', m.role]">{{ m.text }}</div>
        <div v-if="sending" class="msg interviewer typing" aria-label="面试官正在回复">……</div>
      </div>

      <footer v-if="!finished" class="composer voice-composer">
        <el-alert v-if="voiceError || sendError" :title="voiceError || sendError?.message" type="error" show-icon :closable="false" />
        <el-input v-model="input" type="textarea" :autosize="{ minRows: 3, maxRows: 8 }" resize="none" :disabled="sending || finishing"
                  aria-label="回答" placeholder="Ctrl + Enter 发送" @keydown="onKeydown" @input="onInput" />
        <div class="actions">
          <VoiceInput :disabled="sending || finishing" :duration="voice?.duration_sec" @result="onVoiceResult" @error="onVoiceError"
                      @busy="onVoiceBusy" />
          <el-button v-show="!recording" type="primary" :loading="sending" :disabled="!canSend" @click="send">
            {{ sendError?.retryAnswer ? '重试' : '发送' }}
          </el-button>
        </div>
      </footer>

      <footer v-else class="actions">
        <el-button type="primary" @click="openReport">生成报告</el-button>
      </footer>
    </template>
  </section>
</template>

<style scoped src="../../components/voice/composer.css"></style>

<style scoped>
.interview {
  width: min(100%, 800px);
  margin: 0 auto;
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
.msg {
  max-width: 80%;
  padding: var(--space-1) var(--space-2);
  border-radius: var(--space-1);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.msg.interviewer { align-self: flex-start; background: var(--paper); border: 1px solid var(--line); }
.msg.student { align-self: flex-end; background: var(--primary); color: var(--el-color-white); }
.msg.typing { color: var(--muted); }
.composer { display: flex; flex-direction: column; gap: var(--space-1); }
.header-actions { display: flex; align-items: center; gap: var(--space-1); }
.actions { display: flex; justify-content: flex-end; gap: var(--space-1); }
@media (max-width: 640px) {
  .msg { max-width: 88%; }
}
</style>
