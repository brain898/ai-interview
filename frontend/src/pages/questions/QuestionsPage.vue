<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import PageHeader from '../../components/common/PageHeader.vue'
import EmptyState from '../../components/common/EmptyState.vue'
import ErrorBlock from '../../components/common/ErrorBlock.vue'
import { interviewApi } from '../../api/interview'
import { questionsApi } from '../../api/questions'

const typeOptions = [
  { value: 'all', label: '全部' },
  { value: 'tech', label: '技术' },
  { value: 'project', label: '项目' },
  { value: 'scene', label: '场景' },
  { value: 'behavior', label: '行为' },
]
const typeLabels = { tech: '技术', project: '项目', scene: '场景', behavior: '行为' }

const props = defineProps({
  // UI-01 样例预览和状态联调注入数据源；正式路由不传，使用真实接口。
  source: { type: Object, default: null },
})

const liveSource = {
  kind: 'api',
  label: '',
  loadPositions: () => interviewApi.positions(),
  loadQuestions: ({ position, type }) => questionsApi.list({ position, type }),
}
const source = computed(() => props.source ?? liveSource)

const positions = ref([])
const position = ref('')
const type = ref('all')
const questions = ref([])
const expanded = ref([])
const positionsLoading = ref(true)
const positionsError = ref('')
const questionsLoading = ref(false)
const questionsError = ref('')

let requestVersion = 0
let alive = true

const isDefaultFilters = computed(
  () => position.value === (positions.value[0]?.id ?? '') && type.value === 'all',
)

function typeLabel(value) {
  return typeLabels[value] ?? value
}

function resetFilters() {
  const first = positions.value[0]?.id ?? ''
  if (position.value === first && type.value === 'all') {
    loadQuestions()
    return
  }
  if (position.value !== first) position.value = first
  if (type.value !== 'all') type.value = 'all'
}

function handleEmpty() {
  if (isDefaultFilters.value) {
    loadQuestions()
    return
  }
  resetFilters()
}

async function loadPositions() {
  positionsLoading.value = true
  positionsError.value = ''
  positions.value = []
  position.value = ''
  questions.value = []
  questionsError.value = ''
  questionsLoading.value = false
  expanded.value = []
  try {
    const data = await source.value.loadPositions()
    if (!alive) return
    if (!Array.isArray(data)) throw new Error('岗位数据格式异常')
    positions.value = data
    position.value = data[0]?.id ?? ''
  } catch (error) {
    if (!alive) return
    positionsError.value = error.message || '岗位加载失败'
  } finally {
    if (alive) positionsLoading.value = false
  }
}

async function loadQuestions() {
  const currentPosition = position.value
  const currentType = type.value
  const version = ++requestVersion
  questionsError.value = ''
  if (!currentPosition) {
    questions.value = []
    questionsLoading.value = false
    return
  }
  questionsLoading.value = true
  questions.value = []
  try {
    const data = await source.value.loadQuestions({ position: currentPosition, type: currentType })
    if (!alive || version !== requestVersion) return
    if (!Array.isArray(data)) throw new Error('题目数据格式异常')
    questions.value = data
    // 只保留仍在新列表里的展开项，收起已不存在的详情。
    const visible = new Set(data.map(item => item.id))
    expanded.value = expanded.value.filter(id => visible.has(id))
  } catch (error) {
    if (!alive || version !== requestVersion) return
    questionsError.value = error.message || '题目加载失败'
  } finally {
    if (alive && version === requestVersion) questionsLoading.value = false
  }
}

watch([position, type], loadQuestions)
onMounted(loadPositions)
onBeforeUnmount(() => {
  alive = false
  requestVersion += 1
})
</script>

<template>
  <section class="questions" aria-label="题库浏览">
    <PageHeader title="题库浏览">
      <el-tag v-if="source.kind === 'sample'" type="warning" effect="plain" :disable-transitions="true">
        {{ source.label || '页面样例' }}
      </el-tag>
    </PageHeader>

    <div v-if="positionsLoading" class="page-loading" role="status" aria-label="正在加载岗位">
      <el-skeleton :rows="4" animated />
    </div>
    <ErrorBlock v-else-if="positionsError" :message="positionsError" @retry="loadPositions" />
    <EmptyState v-else-if="!positions.length" description="暂无可选岗位" action="重新加载"
                @action="loadPositions" />

    <template v-else>
      <div class="filters">
        <div class="filter-line">
          <span class="filter-label">岗位</span>
          <el-radio-group v-model="position" aria-label="岗位">
            <el-radio-button v-for="item in positions" :key="item.id" :value="item.id">
              {{ item.name }}
            </el-radio-button>
          </el-radio-group>
        </div>
        <div class="filter-line">
          <span class="filter-label">题型</span>
          <el-radio-group v-model="type" aria-label="题型">
            <el-radio-button v-for="item in typeOptions" :key="item.value" :value="item.value">
              {{ item.label }}
            </el-radio-button>
          </el-radio-group>
          <span v-if="!questionsLoading && !questionsError" class="count">共 {{ questions.length }} 题</span>
        </div>
      </div>

      <div v-if="questionsLoading" class="list-loading" role="status" aria-label="正在加载题目">
        <el-skeleton v-for="i in 3" :key="i" animated>
          <template #template>
            <el-skeleton-item variant="rect" class="loading-card" />
          </template>
        </el-skeleton>
      </div>
      <ErrorBlock v-else-if="questionsError" :message="questionsError" @retry="loadQuestions" />
      <el-collapse v-else-if="questions.length" v-model="expanded" class="list" aria-label="题目列表">
        <el-collapse-item v-for="item in questions" :key="item.id" :name="item.id"
                          :data-question-id="item.id">
          <template #title>
            <div class="question">
              <span class="stem">{{ item.question }}</span>
              <span class="meta">
                <el-tag size="small" :disable-transitions="true">{{ typeLabel(item.type) }}</el-tag>
                <el-tag v-if="item.position === 'common'" size="small" type="success"
                        :disable-transitions="true">共用</el-tag>
                <span>{{ item.topic }}</span>
                <span>难度 {{ item.difficulty }}</span>
              </span>
            </div>
          </template>

          <div class="detail">
            <section v-if="item.key_points?.length" class="detail-section">
              <h3>参考要点</h3>
              <ul>
                <li v-for="(point, index) in item.key_points" :key="index">{{ point }}</li>
              </ul>
            </section>
            <p v-else class="missing">暂无参考要点</p>

            <section v-if="item.follow_ups?.length" class="detail-section">
              <h3>追问</h3>
              <ol>
                <li v-for="(followUp, index) in item.follow_ups" :key="index">
                  <p class="follow-up">{{ followUp.question }}</p>
                  <p v-if="followUp.trigger?.length" class="trigger">
                    触发词：{{ followUp.trigger.join('、') }}
                  </p>
                </li>
              </ol>
            </section>
            <p v-else class="missing">暂无追问</p>
          </div>
        </el-collapse-item>
      </el-collapse>
      <EmptyState v-else description="当前筛选下没有题目" action="重置筛选" @action="handleEmpty" />
    </template>
  </section>
</template>

<style scoped>
.questions {
  width: min(100%, 960px);
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
.page-loading {
  padding: var(--space-3);
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
}
.list-loading {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.loading-card {
  height: var(--space-8);
  border-radius: var(--radius);
}
.filters {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-2);
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
}
.filter-line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1) var(--space-2);
}
.filter-label {
  min-width: var(--space-4);
  color: var(--muted);
  font-size: var(--font-small);
}
.filter-line :deep(.el-radio-group) { flex-wrap: wrap; }
.count {
  margin-left: auto;
  color: var(--muted);
  font-size: var(--font-small);
}
.list {
  border: none;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  --el-collapse-header-bg-color: transparent;
  --el-collapse-content-bg-color: transparent;
}
.list :deep(.el-collapse-item) {
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  overflow: hidden;
}
.list :deep(.el-collapse-item__header) {
  height: auto;
  min-height: var(--space-6);
  padding: var(--space-2);
  line-height: 1.6;
  text-align: left;
  align-items: flex-start;
  border-bottom: none;
}
.list :deep(.el-collapse-item__arrow) { margin-top: var(--space-1); }
.list :deep(.el-collapse-item__wrap) {
  background: transparent;
  border-bottom: none;
}
.list :deep(.el-collapse-item__content) {
  padding: 0 var(--space-2) var(--space-2);
}
.question {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding-right: var(--space-1);
}
.stem {
  color: var(--ink);
  font-size: var(--font-body);
  overflow-wrap: anywhere;
}
.meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1);
  color: var(--muted);
  font-size: var(--font-small);
}
.detail {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding-top: var(--space-2);
  border-top: 1px solid var(--line);
}
.detail-section h3 {
  margin: 0;
  font-size: var(--font-body);
  font-weight: 600;
}
.detail-section ul,
.detail-section ol {
  margin: var(--space-1) 0 0;
  padding-left: var(--space-3);
}
.detail-section li { margin-top: var(--space-1); }
.detail-section li:first-child { margin-top: 0; }
.follow-up { margin: 0; }
.trigger {
  margin: var(--space-1) 0 0;
  color: var(--muted);
  font-size: var(--font-small);
}
.missing {
  margin: 0;
  color: var(--muted);
  font-size: var(--font-small);
}
@media (max-width: 640px) {
  .count { margin-left: 0; }
  .list :deep(.el-collapse-item__header) {
    padding: var(--space-2) var(--space-1) var(--space-2) var(--space-2);
  }
  .list :deep(.el-collapse-item__content) {
    padding: 0 var(--space-1) var(--space-2) var(--space-2);
  }
}
</style>
