<script setup>
// 报告页单题重新作答弹层：复用文字/语音输入与校对，默认收起参考回答，提交后并列展示差异。
import { ref, computed, watch } from 'vue'
import { reportApi } from '../../api/report'
import { getUserId } from '../../userId'
import VoiceInput from '../../components/voice/VoiceInput.vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  reportId: { type: String, required: true },
  questionItem: { type: Object, default: null },
  round: { type: Object, default: null },
})

const emit = defineEmits(['update:modelValue', 'completed'])

const input = ref('')
const voice = ref(null)
const recording = ref(false)
const submitting = ref(false)
const errorMsg = ref('')
const voiceError = ref('')
const result = ref(null)
const refOpen = ref([]) // 默认收起参考回答
let requestKey = ''

const canSubmit = computed(() => (
  Boolean(input.value.trim()) && !recording.value && !submitting.value
))

watch(() => props.modelValue, (open) => {
  if (open) {
    input.value = ''
    voice.value = null
    recording.value = false
    submitting.value = false
    errorMsg.value = ''
    voiceError.value = ''
    result.value = null
    refOpen.value = [] // 重答时默认收起参考内容
    requestKey = `rt_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
  }
})

function onInput(val) {
  errorMsg.value = ''
  voiceError.value = ''
  if (!val.trim()) voice.value = null
}

function onVoiceResult(res) {
  const prev = voice.value
  voice.value = prev ? {
    ...res,
    provider: prev.provider === res.provider ? prev.provider : 'mixed',
    text: prev.text + '\n' + res.text,
    duration_sec: Number((prev.duration_sec + res.duration_sec).toFixed(3)),
  } : res
  input.value = input.value.trim() ? input.value.trimEnd() + '\n' + res.text : res.text
  voiceError.value = ''
  errorMsg.value = ''
}

function onVoiceError(msg) {
  voiceError.value = msg
}

function onVoiceBusy(busy) {
  recording.value = busy
  if (busy) voiceError.value = ''
}

function buildAnswerPayload(text) {
  if (!voice.value) return { text, input_type: 'text' }
  return {
    text,
    input_type: 'voice',
    duration_sec: voice.value.duration_sec,
    asr: {
      provider: voice.value.provider,
      raw_text: voice.value.text,
      edited: text !== voice.value.text.trim(),
    },
  }
}

async function submitRetry() {
  if (!canSubmit.value || !props.questionItem || !props.round) return
  submitting.value = true
  errorMsg.value = ''
  try {
    const data = await reportApi.retry(props.reportId, {
      question_id: props.questionItem.question_id,
      turn_index: props.round.turn_index,
      answer: buildAnswerPayload(input.value.trim()),
      user_id: getUserId(),
      client_request_id: requestKey,
    })
    result.value = data
    emit('completed', data)
  } catch (err) {
    errorMsg.value = err.message
  } finally {
    submitting.value = false
  }
}

function resetForAnotherTry() {
  result.value = null
  input.value = ''
  voice.value = null
  errorMsg.value = ''
  refOpen.value = []
  requestKey = `rt_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
}

function formatDelta(delta) {
  if (delta === null || delta === undefined) return ''
  const num = Number(delta)
  if (!Number.isFinite(num)) return ''
  return num > 0 ? `+${num.toFixed(2)}` : num.toFixed(2)
}
</script>

<template>
  <el-dialog
    :model-value="modelValue"
    title="重新作答"
    width="min(760px, 94vw)"
    destroy-on-close
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-if="questionItem && round" class="retry-body">
      <div v-if="round.prior_context?.length" class="prior-box">
        <span class="sub-label">此前上文</span>
        <div v-for="(item, idx) in round.prior_context" :key="idx" class="prior-item">
          <div class="qa-q">问：{{ item.question }}</div>
          <div class="qa-a">答：{{ item.answer }}</div>
        </div>
      </div>

      <div class="current-q">
        <span class="sub-label">{{ round.is_follow_up ? '本轮追问' : '实际问题' }}</span>
        <p class="q-text">{{ round.actual_question }}</p>
      </div>

      <el-collapse v-if="questionItem.reference_answer" v-model="refOpen" class="ref-collapse">
        <el-collapse-item name="ref" title="参考回答">
          <p class="ref-text">{{ questionItem.reference_answer }}</p>
        </el-collapse-item>
      </el-collapse>

      <template v-if="!result">
        <el-alert v-if="voiceError || errorMsg" :title="voiceError || errorMsg" type="error"
                  show-icon :closable="false" />
        <el-input
          v-model="input"
          type="textarea"
          :autosize="{ minRows: 4, maxRows: 8 }"
          resize="none"
          :disabled="submitting"
          aria-label="重新作答输入框"
          placeholder="输入新回答"
          @input="onInput"
        />
        <div class="retry-actions">
          <VoiceInput :disabled="submitting" :duration="voice?.duration_sec"
                      @result="onVoiceResult" @error="onVoiceError" @busy="onVoiceBusy" />
          <el-button v-show="!recording" type="primary" :loading="submitting" :disabled="!canSubmit"
                     @click="submitRetry">
            {{ submitting ? '正在评估' : '提交重答' }}
          </el-button>
        </div>
      </template>

      <template v-else>
        <div class="score-bar">
          <el-tag v-if="result.original_score !== null" type="info" effect="plain" :disable-transitions="true">
            原答 {{ Number(result.original_score).toFixed(2) }}
          </el-tag>
          <el-tag type="primary" effect="light" :disable-transitions="true">
            新答 {{ Number(result.new_score).toFixed(2) }}
          </el-tag>
          <el-tag v-if="result.score_delta !== null && result.score_delta !== undefined"
                  :type="result.score_delta >= 0 ? 'success' : 'warning'"
                  effect="dark" :disable-transitions="true">
            变化 {{ formatDelta(result.score_delta) }}
          </el-tag>
          <el-tag v-if="result.degraded" type="warning" effect="light" :disable-transitions="true">
            规则评估
          </el-tag>
        </div>

        <div class="compare-grid">
          <div class="compare-col">
            <span class="sub-label">原回答</span>
            <p class="answer-box">{{ result.original_answer }}</p>
          </div>
          <div class="compare-col">
            <span class="sub-label">新回答</span>
            <p class="answer-box new">{{ result.new_answer }}</p>
          </div>
        </div>

        <div v-if="result.added_points?.length" class="tags-row">
          <span class="sub-label">补上要点</span>
          <el-tag v-for="p in result.added_points" :key="p" type="success" effect="light" size="small"
                  :disable-transitions="true">{{ p }}</el-tag>
        </div>
        <div v-if="result.remaining_missed_points?.length" class="tags-row">
          <span class="sub-label">仍欠缺</span>
          <el-tag v-for="p in result.remaining_missed_points" :key="p" type="warning" effect="light" size="small"
                  :disable-transitions="true">{{ p }}</el-tag>
        </div>
        <p v-if="result.comment" class="result-comment">{{ result.comment }}</p>

        <div class="retry-actions">
          <el-button @click="resetForAnotherTry">再答一次</el-button>
          <el-button type="primary" @click="emit('update:modelValue', false)">完成</el-button>
        </div>
      </template>
    </div>
  </el-dialog>
</template>

<style scoped>
.retry-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.sub-label {
  font-size: var(--font-small);
  font-weight: 600;
  color: var(--muted);
}
.prior-box {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-2);
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--space-1);
  font-size: var(--font-small);
}
.prior-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.qa-q { color: var(--ink); font-weight: 500; }
.qa-a { color: var(--muted); }
.current-q {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.q-text {
  margin: 0;
  font-weight: 600;
  line-height: 1.6;
  overflow-wrap: anywhere;
}
.ref-text {
  margin: 0;
  white-space: pre-wrap;
  line-height: 1.7;
  font-size: var(--font-small);
  color: var(--muted);
}
.retry-actions {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: var(--space-1);
}
.score-bar {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}
.compare-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-2);
}
.compare-col {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.answer-box {
  margin: 0;
  padding: var(--space-2);
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--space-1);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-size: var(--font-small);
  line-height: 1.6;
}
.answer-box.new {
  border-color: var(--el-color-primary-light-5);
}
.tags-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1);
}
.result-comment {
  margin: 0;
  line-height: 1.7;
  font-size: var(--font-small);
}
@media (max-width: 640px) {
  .compare-grid {
    grid-template-columns: 1fr;
  }
}
</style>
