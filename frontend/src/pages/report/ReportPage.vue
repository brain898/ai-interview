<script setup>
// 评估报告（项旭）。进入页面时生成或读取同一场面试的报告。
import { ref, computed, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import * as echarts from 'echarts/core'
import { RadarChart } from 'echarts/charts'
import { TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { reportApi } from '../../api/report'
import { interviewApi } from '../../api/interview'
import { getUserId } from '../../userId'
import PageHeader from '../../components/common/PageHeader.vue'
import EmptyState from '../../components/common/EmptyState.vue'
import ErrorBlock from '../../components/common/ErrorBlock.vue'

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

const loading = ref(true)
const loadError = ref(null)
const report = ref(null)
const positionName = ref('')
const radarEl = ref(null)
const starting = ref(false)
const startError = ref('')
let chart = null
let chartObserver = null
let left = false

const questionMap = computed(() => new Map(
  (report.value?.per_question || []).map((item) => [item.question_id, item]),
))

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
  // 收起/展开侧边导航不会触发 window.resize，用容器尺寸监听保证雷达图跟随重排。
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

async function practice() {
  if (starting.value || !report.value) return
  startError.value = ''
  starting.value = true
  try {
    const { session_id } = await interviewApi.start({
      position: report.value.position,
      pressure: false,
      userId: getUserId(),
    })
    if (!session_id) throw new Error('未收到面试编号')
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
          <el-tag v-if="positionName" type="info" effect="plain" :disable-transitions="true">{{ positionName }}</el-tag>
          <p v-if="report.degraded" class="degraded-note">汇总服务暂时不可用，当前报告由逐题评估结果生成。</p>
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
        <h2>逐题点评</h2>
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
            <p class="comment">{{ item.comment }}</p>
            <div v-if="item.references?.length" class="references">
              <span class="references-label">知识库参考</span>
              <el-tag v-for="ref in item.references" :key="ref" effect="plain" size="small"
                      :disable-transitions="true">{{ ref }}</el-tag>
            </div>
          </el-collapse-item>
        </el-collapse>
      </section>
    </template>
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
.unit {
  font-size: var(--font-small);
  color: var(--muted);
}
.caption {
  font-size: var(--font-small);
  color: var(--muted);
}
.degraded-note {
  margin: 0;
  max-width: 180px;
  color: var(--muted);
  font-size: var(--font-small);
  line-height: 1.5;
  overflow-wrap: anywhere;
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
.tags {
  display: flex;
  flex-wrap: wrap;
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
.problem {
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--paper);
}
.problem :deep(.el-card__body) {
  padding: var(--space-3);
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
.problem-top {
  display: flex;
}
.quote {
  margin: 0;
  padding-left: var(--space-1);
  border-left: 2px solid var(--el-color-danger-light-5);
  color: var(--muted);
  font-size: var(--font-small);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.issue {
  margin: 0;
  line-height: 1.75;
  overflow-wrap: anywhere;
}
.highlights {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
.highlights li {
  display: flex;
  align-items: flex-start;
  gap: var(--space-1);
  line-height: 1.75;
  overflow-wrap: anywhere;
}
.highlights .el-tag {
  flex-shrink: 0;
}
.suggestions {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
.suggestions li {
  display: flex;
  align-items: flex-start;
  gap: var(--space-1);
  overflow-wrap: anywhere;
}
.suggestions .el-tag {
  flex-shrink: 0;
}
.questions :deep(.el-collapse) {
  border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
}
/* Element 的折叠标题固定 48px 高，题目在窄屏换行后会叠到下一题上，改为随内容撑高。 */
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
  margin-top: var(--space-1);
}
.references-label {
  color: var(--muted);
  font-size: var(--font-small);
}
@media (max-width: 640px) {
  .summary {
    grid-template-columns: 1fr;
  }
  .radar {
    height: 260px;
  }
}
</style>
