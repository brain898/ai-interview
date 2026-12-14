<script setup>
// 面试页（叶文哲）。路由 /interview/:sessionId，路由配置里写 props: true，sessionId 作为属性传进来。
// 进页面先拉会话记录恢复对话，所以刷新页面、从别的页面跳进来都能接着面。
// 不显示环节进度条，环节切换由面试官的话自然带出，保持沉浸感。
import { ref, computed, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import { interviewApi } from '../../api/interview'
import PageHeader from '../../components/common/PageHeader.vue'
import EmptyState from '../../components/common/EmptyState.vue'
import ErrorBlock from '../../components/common/ErrorBlock.vue'
import InterviewerAvatar from './InterviewerAvatar.vue'
// TODO：杨智瑜的录音组件合进来后改成 import VoiceInput from '../../components/voice/VoiceInput.vue'
import VoiceInput from './FakeVoiceInput.vue'

const props = defineProps({ sessionId: { type: String, required: true } })
const router = useRouter()

const loading = ref(true)
const loadError = ref(null)      // { status, message }
const positionName = ref('')
const messages = ref([])         // [{ role: 'interviewer' | 'student', text }]
const finished = ref(false)

const input = ref('')
const sending = ref(false)
const sendError = ref('')
const voice = ref(null)          // 最近一次识别结果，学生清空输入框后作废
const listEl = ref(null)
const speaking = ref(false)       // 头像是否播说话段
let speakTimer = null

const canSend = computed(() => input.value.trim() && !sending.value && !finished.value)

onMounted(load)
onBeforeUnmount(() => clearTimeout(speakTimer))

// 面试官不出声，说话段只是动画。时长按一般阅读速度估：每字 0.22 秒，最短 2.5 秒，最长 15 秒
function speak(text) {
  clearTimeout(speakTimer)
  speaking.value = true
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
    positionName.value = positions.find((p) => p.id === record.position)?.name || record.position
    messages.value = record.turns.map((t) => ({ role: t.role, text: t.text }))
    finished.value = record.finished
  } catch (e) {
    loadError.value = { status: e.status, message: e.message }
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
  const text = input.value.trim()
  const answer = buildAnswer(text)
  messages.value.push({ role: 'student', text })
  input.value = ''
  sending.value = true
  sendError.value = ''
  scrollDown()
  try {
    const r = await interviewApi.answer(props.sessionId, answer)
    voice.value = null
    messages.value.push({ role: 'interviewer', text: r.message.text })
    speak(r.message.text)
    finished.value = r.message.finished
  } catch (e) {
    // 发送失败：撤回刚才那条，把文字放回输入框，学生点「重试」或改了再发
    messages.value.pop()
    input.value = text
    sendError.value = e.message
  } finally {
    sending.value = false
    scrollDown()
  }
}

function onKeydown(e) {
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
    e.preventDefault()
    send()
  }
}

function onInput(value) {
  if (!value.trim()) voice.value = null
}

function onVoiceResult(result) {
  voice.value = result
  input.value = result.text
  sendError.value = ''
}

function onVoiceError(message) {
  sendError.value = message
}
</script>

<template>
  <section class="interview" aria-label="模拟面试">
    <el-skeleton v-if="loading" :rows="6" animated role="status" aria-label="正在加载面试" />

    <EmptyState v-else-if="loadError?.status === 404" description="没有找到这场面试"
                action="选择岗位" @action="router.push('/')" />
    <ErrorBlock v-else-if="loadError" :message="loadError.message" @retry="load" />

    <template v-else>
      <PageHeader :title="positionName" />
      <InterviewerAvatar :session-id="sessionId" :speaking="speaking" :finished="finished" />

      <div ref="listEl" class="list" aria-live="polite">
        <div v-for="(m, i) in messages" :key="i" :class="['msg', m.role]">{{ m.text }}</div>
        <div v-if="sending" class="msg interviewer typing" aria-label="面试官正在回复">……</div>
      </div>

      <footer v-if="!finished" class="composer">
        <el-alert v-if="sendError" :title="sendError" type="error" show-icon :closable="false" />
        <el-input v-model="input" type="textarea" :rows="3" resize="none" :disabled="sending"
                  aria-label="回答" placeholder="Ctrl + Enter 发送" @keydown="onKeydown" @input="onInput" />
        <div class="actions">
          <VoiceInput :disabled="sending" @result="onVoiceResult" @error="onVoiceError" />
          <el-button type="primary" :loading="sending" :disabled="!canSend" @click="send">
            {{ sendError ? '重试' : '发送' }}
          </el-button>
        </div>
      </footer>

      <footer v-else class="actions">
        <el-button type="primary"
                   @click="router.push({ name: 'report', params: { sessionId } })">生成报告</el-button>
      </footer>
    </template>
  </section>
</template>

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
.actions { display: flex; justify-content: flex-end; gap: var(--space-1); }
@media (max-width: 640px) {
  .msg { max-width: 88%; }
}
</style>
