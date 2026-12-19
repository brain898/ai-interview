<script setup>
// 评估报告（项旭）。进入页面时生成或读取同一场面试的报告，并加载已保存的单题重答记录。
import { ref, computed, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import * as echarts from 'echarts/core'
import { RadarChart } from 'echarts/charts'
import { TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { reportApi } from '../../api/report'
import { interviewApi } from '../../api/interview'
import { getUserId } from '../../userId'
import { setActiveInterview } from '../../activeInterview'
import PageHeader from '../../components/common/PageHeader.vue'
import EmptyState from '../../components/common/EmptyState.vue'
import ErrorBlock from '../../components/common/ErrorBlock.vue'
import RetryDialog from './RetryDialog.vue'

const props = defineProps({ sessionId: { type: String, required: true } })
const router = useRouter()

echarts.use([RadarChart, TooltipComponent, CanvasRenderer])

const DIMENSIONS = [
  { key: 'correctness', label: '正确性' },
  { key: 'depth', label: '深度' },
  { key: 'logic', label: '逻辑' },
  { key: 'job_fit', label: '岗位匹配' },
  { key: 'fluency', label: '表达' },
]

const STYLE_LABELS = {
  practice: '练习面试',
  standard: '标准面试',
  pressure: '压力面试',
}

const ALIGNMENT_STATUS = {
  supported: { label: '有证据支持', type: 'success' },
  partial: { label: '部分支持', type: 'warning' },
  needs_clarification: { label: '待澄清差异', type: 'warning' },
  not_tested: { label: '本场未考察', type: 'info' },
}

const loading = ref(true)
const loadError = ref(null)
const report = ref(null)
const positionName = ref('')
const radarEl = ref(null)
const starting = ref(false)
const startError = ref('')
const retries = ref([])
const retryOpen = ref(false)
const retryTarget = ref({ questionItem: null, round: null })
let chart = null
let chartObserver = null
let left = false

const questionMap = computed(() => new Map(
  (report.value?.per_question || []).map((item) => [item.question_id, item]),
))

const retriesByRound = computed(() => {
  const map = new Map()
  for (const item of retries.value) {
    const key = `${item.question_id}:${item.turn_index}`
    if (!map.has(key)) map.set(key, [])
    map.get(key).push(item)
  }
  return map
})

onMounted(() => {
  window.addEventListener('resize', resizeChart)
  load()
})

onBeforeUnmount(() => {
  left = true
  window.removeEventListener('resize', resizeChart)
  disposeChart()
})

async function load() {
  disposeChart()
  report.value = null
  retries.value = []
  startError.value = ''
  loading.value = true
  loadError.value = null
  try {
    const [data, positions] = await Promise.all([
      reportApi.generate(props.sessionId),
      interviewApi.positions().catch(() => []),
    ])
    if (left) return
    report.value = data
    positionName.value = positions.find((item) => item.id === data.position)?.name || data.position || ''
    if (data?.report_id) {
      const savedRetries = await reportApi.retries(data.report_id, getUserId()).catch(() => [])
      if (!left && Array.isArray(savedRetries)) retries.value = savedRetries
    }
  } catch (error) {
    if (left) return
    loadError.value = { status: error.status, message: error.message }
  } finally {
    loading.value = false
  }
  if (left || !report.value) return
  await nextTick()
  renderChart()
}

function token(name, fallback) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback
}

function alphaColor(color, alpha) {
  let hex = String(color).trim().replace('#', '')
  if (hex.length === 3) hex = hex.split('').map((part) => part + part).join('')
  const value = Number.parseInt(hex, 16)
  if (Number.isNaN(value) || hex.length !== 6) return alphaColor('#409EFF', alpha)
  return `rgba(${(value >> 16) & 255}, ${(value >> 8) & 255}, ${value & 255}, ${alpha})`
}

function renderChart() {
  if (!radarEl.value || !report.value) return
  disposeChart()
  const primary = token('--primary', '#409EFF')
  const ink = token('--ink', '#303133')
  const line = token('--line', '#EBEEF5')
  const fontSize = Number.parseFloat(token('--font-small', '13px')) || 13
  chart = echarts.init(radarEl.value)
  chart.setOption({
    color: [primary],
    tooltip: { trigger: 'item' },
    radar: {
      indicator: DIMENSIONS.map((item) => ({ name: item.label, max: 5 })),
      radius: '68%',
      splitNumber: 5,
      axisName: { color: ink, fontSize },
      splitLine: { lineStyle: { color: line } },
      axisLine: { lineStyle: { color: line } },
    },
    series: [{
      type: 'radar',
      name: '维度得分',
      data: [{
        value: DIMENSIONS.map((item) => Number(report.value.dimension_scores?.[item.key] ?? 0)),
        name: '维度得分',
        areaStyle: { color: alphaColor(primary, 0.18) },
        lineStyle: { width: 2 },
        symbolSize: 4,
      }],
    }],
  })
  observeChart()
}

function observeChart() {
  if (!radarEl.value || typeof ResizeObserver === 'undefined') return
  chartObserver?.disconnect()
  chartObserver = new ResizeObserver(() => resizeChart())
  chartObserver.observe(radarEl.value)
}

function resizeChart() {
  chart?.resize()
}

function disposeChart() {
  chartObserver?.disconnect()
  chartObserver = null
  chart?.dispose()
  chart = null
}

function topicOf(questionId) {
  return questionMap.value.get(questionId)?.topic || ''
}

function priorityType(priority) {
  return { P0: 'danger', P1: 'warning', P2: 'info' }[priority] || 'info'
}

function formatScore(value, digits = 1) {
  const score = Number(value)
  return Number.isFinite(score) ? score.toFixed(digits) : '—'
}

function formatDelta(delta) {
  if (delta === null || delta === undefined) return ''
  const num = Number(delta)
  if (!Number.isFinite(num)) return ''
  return num > 0 ? `+${num.toFixed(2)}` : num.toFixed(2)
}

function openRetry(questionItem, round) {
  retryTarget.value = { questionItem, round }
  retryOpen.value = true
}

function onRetryCompleted(newResult) {
  retries.value = [newResult, ...retries.value.filter((item) => item.retry_id !== newResult.retry_id)]
}

function latestRetryFor(questionId, turnIndex) {
  return retriesByRound.value.get(`${questionId}:${turnIndex}`)?.[0] || null
}

async function practice() {
  if (starting.value || !report.value) return
  startError.value = ''
  starting.value = true
  try {
    const { session_id } = await interviewApi.start({
      position: report.value.position,
      style: report.value.style || 'standard',
      userId: getUserId(),
    })
    if (!session_id) throw new Error('未收到面试编号')
    setActiveInterview(session_id, positionName.value || report.value.position)
    if (!left) await router.push({ name: 'interview', params: { sessionId: session_id } })
  } catch (error) {
    startError.value = error.message
  } finally {
    starting.value = false
  }
}
</script>

<template>
  <section class="report" aria-label="评估报告">
    <PageHeader title="评估报告">
      <el-button v-if="report" type="primary" :loading="starting" @click="practice">
        {{ starting ? '正在创建面试' : '针对薄弱点再练' }}
      </el-button>
    </PageHeader>

    <el-skeleton v-if="loading" :rows="8" animated role="status" aria-label="正在生成报告" />

    <EmptyState v-else-if="loadError?.status === 404" description="没有找到这场面试"
                action="开始面试" @action="router.push('/')" />
    <EmptyState v-else-if="loadError?.status === 409" description="面试还没结束"
                action="继续面试" @action="router.push({ name: 'interview', params: { sessionId } })" />
    <ErrorBlock v-else-if="loadError" :message="loadError.message" @retry="load" />

    <template v-else>
      <ErrorBlock v-if="startError" :message="startError" @retry="practice" />

      <section class="summary">
        <div class="score">
          <div class="total-line">
            <span class="total">{{ report.total_score }}</span>
            <span class="unit">分</span>
            <el-tag v-if="report.degraded" type="warning" effect="light" :disable-transitions="true">简版报告</el-tag>
          </div>
          <span class="caption">总分</span>
          <div class="meta-tags">
            <el-tag v-if="positionName" type="info" effect="plain" :disable-transitions="true">{{ positionName }}</el-tag>
            <el-tag v-if="report.style && STYLE_LABELS[report.style]" type="info" effect="light" :disable-transitions="true">
              {{ STYLE_LABELS[report.style] }}
            </el-tag>
          </div>
        </div>
        <div ref="radarEl" class="radar" role="img" aria-label="能力雷达图" />
      </section>

      <div v-if="report.weak_topics?.length" class="weak">
        <span class="section-title">薄弱考点</span>
        <div class="tags">
          <el-tag v-for="topic in report.weak_topics" :key="topic" type="warning" effect="light"
                  :disable-transitions="true">{{ topic }}</el-tag>
        </div>
      </div>

      <section v-if="report.resume_alignment?.length" class="block">
        <h2>简历与表现</h2>
        <el-card v-for="(item, i) in report.resume_alignment" :key="`align-${i}`" shadow="never" class="align-card">
          <div class="align-head">
            <span class="align-claim">{{ item.claim }}</span>
            <el-tag :type="ALIGNMENT_STATUS[item.status]?.type || 'info'" effect="light" size="small"
                    :disable-transitions="true">
              {{ ALIGNMENT_STATUS[item.status]?.label || item.status }}
            </el-tag>
          </div>
          <p class="align-perf">{{ item.performance }}</p>
          <div v-if="item.evidence?.length" class="align-evidence">
            <span class="sub-label">回答依据</span>
            <blockquote v-for="(ev, idx) in item.evidence" :key="idx" class="quote neutral">{{ ev }}</blockquote>
          </div>
          <p v-if="item.suggestion" class="align-suggestion">建议：{{ item.suggestion }}</p>
        </el-card>
      </section>

      <section v-if="report.highlights?.length" class="block">
        <h2>回答亮点</h2>
        <ul class="highlights">
          <li v-for="(text, i) in report.highlights" :key="`highlight-${i}`">
            <el-tag type="success" effect="light" size="small" :disable-transitions="true">亮点</el-tag>
            <span>{{ text }}</span>
          </li>
        </ul>
      </section>

      <section v-if="report.problems?.length" class="block">
        <h2>具体问题</h2>
        <el-card v-for="(item, i) in report.problems" :key="`problem-${i}`" shadow="never" class="problem">
          <div v-if="topicOf(item.question_id)" class="problem-top">
            <el-tag type="danger" effect="plain" size="small" :disable-transitions="true">
              {{ topicOf(item.question_id) }}
            </el-tag>
          </div>
          <blockquote class="quote">{{ item.quote }}</blockquote>
          <p class="issue">{{ item.issue }}</p>
        </el-card>
      </section>

      <section v-if="report.suggestions?.length" class="block">
        <h2>改进建议</h2>
        <ul class="suggestions">
          <li v-for="(item, i) in report.suggestions" :key="`suggestion-${i}`">
            <el-tag :type="priorityType(item.priority)" effect="dark" size="small"
                    :disable-transitions="true">{{ item.priority }}</el-tag>
            <span>{{ item.text }}</span>
          </li>
        </ul>
      </section>

      <section v-if="report.per_question?.length" class="block questions">
        <h2>逐题复盘</h2>
        <el-collapse>
          <el-collapse-item v-for="(item, i) in report.per_question" :key="item.question_id || i" :name="i">
            <template #title>
              <div class="question-title">
                <el-tag v-if="item.topic" type="info" effect="plain" size="small"
                        :disable-transitions="true">{{ item.topic }}</el-tag>
                <span class="question-text">{{ item.question }}</span>
                <span class="question-score">{{ formatScore(item.score, 2) }}</span>
              </div>
            </template>

            <div class="review-body">
              <div v-if="item.selection_reason" class="meta-line">
                <el-tag type="info" effect="light" size="small" :disable-transitions="true">
                  {{ item.selection_reason }}
                </el-tag>
              </div>

              <div v-if="item.rounds?.length" class="rounds">
                <div v-for="round in item.rounds" :key="round.turn_index" class="round-card">
                  <div class="round-head">
                    <span class="sub-label">
                      {{ round.is_follow_up ? `追问 ${round.round_index}` : '主问' }}
                    </span>
                    <div class="round-right">
                      <span class="round-score">{{ formatScore(round.score, 2) }}</span>
                      <el-button v-if="item.can_retry" size="small" @click="openRetry(item, round)">
                        重新作答
                      </el-button>
                    </div>
                  </div>
                  <p class="round-q">问：{{ round.actual_question }}</p>
                  <p class="round-a">答：{{ round.answer }}</p>

                  <div v-if="latestRetryFor(item.question_id, round.turn_index)" class="retry-summary">
                    <div class="retry-summary-head">
                      <el-tag type="primary" effect="light" size="small" :disable-transitions="true">最近重答</el-tag>
                      <span class="retry-score">
                        新答 {{ formatScore(latestRetryFor(item.question_id, round.turn_index).new_score, 2) }}
                        <template v-if="latestRetryFor(item.question_id, round.turn_index).score_delta !== null && latestRetryFor(item.question_id, round.turn_index).score_delta !== undefined">
                          （{{ formatDelta(latestRetryFor(item.question_id, round.turn_index).score_delta) }}）
                        </template>
                      </span>
                      <el-tag v-if="latestRetryFor(item.question_id, round.turn_index).degraded"
                              type="warning" effect="light" size="small" :disable-transitions="true">
                        规则评估
                      </el-tag>
                    </div>
                    <p class="retry-answer">新答：{{ latestRetryFor(item.question_id, round.turn_index).new_answer }}</p>
                    <div v-if="latestRetryFor(item.question_id, round.turn_index).added_points?.length" class="tags-inline">
                      <span class="sub-label">补上要点</span>
                      <el-tag v-for="pt in latestRetryFor(item.question_id, round.turn_index).added_points"
                              :key="pt" type="success" effect="light" size="small" :disable-transitions="true">
                        {{ pt }}
                      </el-tag>
                    </div>
                  </div>
                </div>
              </div>
              <div v-else-if="item.original_answer" class="round-card">
                <p class="round-a">答：{{ item.original_answer }}</p>
              </div>

              <div v-if="item.missed_points?.length" class="tags-inline">
                <span class="sub-label">遗漏要点</span>
                <el-tag v-for="pt in item.missed_points" :key="pt" type="warning" effect="light" size="small"
                        :disable-transitions="true">{{ pt }}</el-tag>
              </div>

              <p class="comment">{{ item.comment }}</p>

              <div v-if="item.references?.length" class="references">
                <span class="references-label">知识库参考</span>
                <el-tag v-for="ref in item.references" :key="ref" effect="plain" size="small"
                        :disable-transitions="true">{{ ref }}</el-tag>
              </div>

              <el-collapse v-if="item.reference_answer" class="ref-inner">
                <el-collapse-item name="ref" title="参考回答">
                  <p class="ref-content">{{ item.reference_answer }}</p>
                </el-collapse-item>
              </el-collapse>

              <span v-if="!item.can_retry" class="legacy-hint">历史报告无原题上下文</span>
            </div>
          </el-collapse-item>
        </el-collapse>
      </section>
    </template>

    <RetryDialog
      v-if="report"
      v-model="retryOpen"
      :report-id="report.report_id"
      :question-item="retryTarget.questionItem"
      :round="retryTarget.round"
      @completed="onRetryCompleted"
    />
  </section>
</template>

<style scoped>
.report {
  width: min(100%, 896px);
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
.summary {
  display: grid;
  grid-template-columns: 180px minmax(0, 1fr);
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3);
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
}
.score {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-1);
  text-align: center;
}
.meta-tags {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: var(--space-1);
}
.total-line {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: center;
  gap: var(--space-1);
}
.total {
  font-size: var(--font-title);
  font-weight: 700;
  line-height: 1.2;
  color: var(--primary);
  font-variant-numeric: tabular-nums;
}
.unit, .caption, .references-label, .sub-label, .legacy-hint {
  font-size: var(--font-small);
  color: var(--muted);
}
.radar {
  width: 100%;
  height: 280px;
  min-width: 0;
}
.weak {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  gap: var(--space-1);
}
.section-title {
  font-size: var(--font-body);
  font-weight: 600;
  line-height: 24px;
}
.tags, .tags-inline {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1);
}
.block {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
h2 {
  margin: 0;
  font-size: var(--font-body);
  font-weight: 600;
}
.problem, .align-card {
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--paper);
}
.problem :deep(.el-card__body), .align-card :deep(.el-card__body) {
  padding: var(--space-2) var(--space-3);
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
.align-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-1);
}
.align-claim {
  font-weight: 600;
  color: var(--ink);
  overflow-wrap: anywhere;
}
.align-perf, .align-suggestion {
  margin: 0;
  line-height: 1.6;
  overflow-wrap: anywhere;
}
.align-suggestion {
  font-size: var(--font-small);
  color: var(--muted);
}
.align-evidence {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.problem-top { display: flex; }
.quote {
  margin: 0;
  padding-left: var(--space-1);
  border-left: 2px solid var(--el-color-danger-light-5);
  color: var(--muted);
  font-size: var(--font-small);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.quote.neutral {
  border-left-color: var(--el-color-primary-light-5);
}
.issue {
  margin: 0;
  line-height: 1.75;
  overflow-wrap: anywhere;
}
.highlights, .suggestions {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
.highlights li, .suggestions li {
  display: flex;
  align-items: flex-start;
  gap: var(--space-1);
  line-height: 1.75;
  overflow-wrap: anywhere;
}
.highlights .el-tag, .suggestions .el-tag { flex-shrink: 0; }
.questions :deep(.el-collapse) {
  border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
}
.questions :deep(.el-collapse-item__header) {
  height: auto;
  min-height: 48px;
  padding: var(--space-1) 0;
  line-height: 1.5;
}
.questions :deep(.el-collapse-item__content) {
  padding-top: var(--space-1);
}
.question-title {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: var(--space-1);
}
.question-text {
  flex: 1;
  min-width: 0;
  white-space: normal;
  overflow-wrap: anywhere;
}
.question-score {
  flex-shrink: 0;
  color: var(--primary);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.review-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.rounds {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
.round-card {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: var(--space-2);
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--space-1);
}
.round-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-1);
}
.round-right {
  display: flex;
  align-items: center;
  gap: var(--space-1);
}
.round-score {
  font-size: var(--font-small);
  font-weight: 600;
  color: var(--primary);
  font-variant-numeric: tabular-nums;
}
.round-q, .round-a, .retry-answer {
  margin: 0;
  font-size: var(--font-small);
  line-height: 1.6;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.round-q { font-weight: 500; color: var(--ink); }
.round-a { color: var(--muted); }
.retry-summary {
  margin-top: 4px;
  padding: var(--space-1) var(--space-2);
  background: var(--paper);
  border: 1px solid var(--el-color-primary-light-7);
  border-radius: var(--space-1);
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.retry-summary-head {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  font-size: var(--font-small);
}
.retry-score {
  color: var(--primary);
  font-weight: 600;
}
.comment {
  margin: 0;
  line-height: 1.8;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.references {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1);
}
.ref-inner :deep(.el-collapse-item__header) {
  min-height: 36px;
  font-size: var(--font-small);
}
.ref-content {
  margin: 0;
  white-space: pre-wrap;
  line-height: 1.7;
  font-size: var(--font-small);
  color: var(--muted);
}
@media (max-width: 640px) {
  .summary { grid-template-columns: 1fr; }
  .radar { height: 260px; }
}
</style>
