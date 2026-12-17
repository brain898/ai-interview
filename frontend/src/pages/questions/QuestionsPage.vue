<script setup>
import { computed, ref, watch } from 'vue'
import PageHeader from '../../components/common/PageHeader.vue'
import EmptyState from '../../components/common/EmptyState.vue'
import { sampleSource } from './sampleSource.js'

const typeOptions = [
  { value: 'all', label: '全部' },
  { value: 'tech', label: '技术' },
  { value: 'project', label: '项目' },
  { value: 'scene', label: '场景' },
  { value: 'behavior', label: '行为' },
]
const typeLabels = { tech: '技术', project: '项目', scene: '场景', behavior: '行为' }

const props = defineProps({
  // UI-01 注入页面样例；UI-02 接入真实数据时替换该数据入口。
  source: { type: Object, default: () => sampleSource },
})

const position = ref(props.source.positions?.[0]?.id ?? '')
const type = ref('all')
const expanded = ref([])

const positions = computed(() => props.source.positions ?? [])
const filtered = computed(() => {
  const current = position.value
  if (!current) return []
  const currentType = type.value
  return (props.source.questions ?? []).filter(item => {
    const inPosition = item.position === current || item.position === 'common'
    return inPosition && (currentType === 'all' || item.type === currentType)
  })
})

function typeLabel(value) {
  return typeLabels[value] ?? value
}

function resetFilters() {
  position.value = props.source.positions?.[0]?.id ?? ''
  type.value = 'all'
}

watch(
  () => props.source,
  next => {
    position.value = next?.positions?.[0]?.id ?? ''
    type.value = 'all'
    expanded.value = []
  },
)

// 切换筛选后只保留仍在当前列表里的展开项，收起已不存在的详情。
watch(filtered, list => {
  const visible = new Set(list.map(item => item.id))
  expanded.value = expanded.value.filter(id => visible.has(id))
})
</script>

<template>
  <section class="questions" aria-label="题库浏览">
    <PageHeader title="题库浏览">
      <el-tag v-if="source.kind === 'sample'" type="warning" effect="plain" :disable-transitions="true">
        {{ source.label || '页面样例' }}
      </el-tag>
    </PageHeader>

    <div v-if="positions.length" class="filters">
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
        <span class="count">共 {{ filtered.length }} 题</span>
      </div>
    </div>

    <el-collapse v-if="filtered.length" v-model="expanded" class="list" aria-label="题目列表">
      <el-collapse-item v-for="item in filtered" :key="item.id" :name="item.id"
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

    <EmptyState
      v-else
      :description="positions.length ? '当前筛选下没有题目' : '暂无可选岗位'"
      action="重置筛选"
      @action="resetFilters"
    />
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
