<script setup>
// 面试页（叶文哲）。路由 /interview/:sessionId，路由配置里写 props: true，sessionId 作为属性传进来。
// 进页面先拉会话记录恢复对话，所以刷新页面、从别的页面跳进来都能接着面。
import { ref, computed, nextTick, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { interviewApi } from '../../api/interview'
import PageHeader from '../../components/common/PageHeader.vue'
import EmptyState from '../../components/common/EmptyState.vue'
import ErrorBlock from '../../components/common/ErrorBlock.vue'
// TODO：杨智瑜的录音组件合进来后改成 import VoiceInput from '../../components/voice/VoiceInput.vue'
import VoiceInput from './FakeVoiceInput.vue'

const props = defineProps({ sessionId: { type: String, required: true } })
const router = useRouter()

// 环节顺序和后端 rules.py 的 STAGES 一致
const STAGES = [
  ['self_intro', '自我介绍'],
  ['tech', '技术问题'],
  ['project', '项目深挖'],
  ['scene', '场景题'],
  ['behavior', '行为题'],
  ['reverse_qa', '反问'],
]

const loading = ref(true)
const loadError = ref(null)      // { status, message }
const positionName = ref('')
const messages = ref([])         // [{ role: 'interviewer' | 'student', text }]
const stage = ref('self_intro')
const finished = ref(false)

const input = ref('')
const sending = ref(false)
const sendError = ref('')
const voice = ref(null)          // 最近一次识别结果，学生清空输入框后作废
const listEl = ref(null)

const stageIndex = computed(() =>
  finished.value ? STAGES.length : Math.max(0, STAGES.findIndex(([id]) => id === stage.value)))
const canSend = computed(() => input.value.trim() && !sending.value && !finished.value)

onMounted(load)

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
    stage.value = record.stage
    finished.value = record.finished
  } catch (e) {
    loadError.value = { status: e.status, message: e.message }
  } finally {
    loading.value = false
  }
  if (!loadError.value) scrollDown(false)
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
    stage.value = r.message.stage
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
      <el-steps :active="stageIndex" finish-status="success" align-center class="steps">
        <el-step v-for="[id, name] in STAGES" :key="id" :title="name" />
      </el-steps>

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
.steps :deep(.el-step__title) { font-size: var(--font-small); white-space: nowrap; }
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
  .steps :deep(.el-step__title) { white-space: normal; line-height: 1.4; }
  .msg { max-width: 88%; }
}
</style>
