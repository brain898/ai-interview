<script setup>
// 面试页（叶文哲）。路由 /interview/:sessionId，路由配置里写 props: true，sessionId 作为属性传进来。
// 进页面先拉会话记录恢复对话，所以刷新页面、从别的页面跳进来都能接着面。
import { ref, computed, nextTick, onMounted, getCurrentInstance } from 'vue'
import { interviewApi } from '../../api/interview'
// TODO：杨智瑜的录音组件合进来后改成 import VoiceInput from '../../components/voice/VoiceInput.vue'
import VoiceInput from '../../components/voice/VoiceInput.vue'

const props = defineProps({ sessionId: { type: String, required: true } })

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
const voiceError = ref('')
const recording = ref(false)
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
  if (!canSend.value || recording.value) return
  voiceError.value = ''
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
  voiceError.value = ''
  if (!value.trim()) voice.value = null
}

function onVoiceResult(result) {
  // 录音只追加到草稿，原始识别文字单独保留，发送时再判断有没有编辑。
  const previous = voice.value
  voice.value = previous ? {
    ...result,
    text: previous.text + '\n' + result.text,
    duration_sec: Number((previous.duration_sec + result.duration_sec).toFixed(3)),
  } : result
  input.value = input.value.trim() ? input.value.trimEnd() + '\n' + result.text : result.text
  voiceError.value = ''
  sendError.value = ''
}

function onVoiceError(message) {
  voiceError.value = message
}

function onVoiceBusy(busy) {
  recording.value = busy
  if (busy) voiceError.value = ''
}

// 跳页：骨架装好 vue-router 后走路由，没装时直接改地址
const instance = getCurrentInstance()
function go(path) {
  const router = instance?.appContext.config.globalProperties.$router
  if (router) router.push(path)
  else window.location.assign(path)
}
</script>

<template>
  <div class="interview">
    <el-skeleton v-if="loading" :rows="6" animated />

    <el-result v-else-if="loadError" icon="error" :title="loadError.message">
      <template #extra>
        <el-button v-if="loadError.status === 404" type="primary" @click="go('/')">重新开始</el-button>
        <el-button v-else type="primary" @click="load">重试</el-button>
      </template>
    </el-result>

    <template v-else>
      <header class="head">
        <h1>{{ positionName }}</h1>
        <el-steps :active="stageIndex" finish-status="success" align-center class="steps">
          <el-step v-for="[id, name] in STAGES" :key="id" :title="name" />
        </el-steps>
      </header>

      <div ref="listEl" class="list">
        <div v-for="(m, i) in messages" :key="i" :class="['msg', m.role]">{{ m.text }}</div>
        <div v-if="sending" class="msg interviewer typing">……</div>
      </div>

      <footer v-if="!finished" class="composer voice-composer">
        <el-alert v-if="voiceError || sendError" :title="voiceError || sendError" type="error" show-icon :closable="false" />
        <el-input v-model="input" type="textarea" :rows="3" resize="none" :disabled="sending"
                  placeholder="Ctrl + Enter 发送" @keydown="onKeydown" @input="onInput" />
        <div class="actions">
          <VoiceInput :disabled="sending" :duration="voice?.duration_sec" @result="onVoiceResult" @error="onVoiceError"
                      @busy="onVoiceBusy" />
          <el-button v-show="!recording" type="primary" :loading="sending" :disabled="!canSend || recording" @click="send">
            {{ sendError ? '重试' : '发送' }}
          </el-button>
        </div>
      </footer>

      <footer v-else class="done">
        <el-button type="primary" @click="go(`/report/${sessionId}`)">生成报告</el-button>
      </footer>
    </template>
  </div>
</template>

<style scoped src="../../components/voice/composer.css"></style>

<style scoped>
/* TODO：杨智瑜的 tokens.css 合进来后，字号和间距换成里面的变量 */
.interview {
  max-width: 800px;
  margin: 0 auto;
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 16px;
  box-sizing: border-box;
}
.head { display: flex; flex-direction: column; gap: 8px; }
.head h1 { margin: 0; font-size: 22px; }
.steps :deep(.el-step__title) { font-size: 13px; white-space: nowrap; }
.list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.msg {
  max-width: 80%;
  padding: 8px 16px;
  border-radius: 8px;
  line-height: 1.6;
  white-space: pre-wrap;
  font-size: 15px;
}
.msg.interviewer { align-self: flex-start; background: var(--el-bg-color); border: 1px solid var(--el-border-color-lighter); }
.msg.student { align-self: flex-end; background: var(--el-color-primary); color: #fff; }
.msg.typing { color: var(--el-text-color-secondary); }
.composer { display: flex; flex-direction: column; gap: 8px; }
.actions { display: flex; justify-content: flex-end; gap: 8px; }
.done { display: flex; justify-content: flex-end; }
</style>
