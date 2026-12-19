<script setup>
// 历史记录（项旭）。展示已结束的面试；报告未生成时，点击进入报告页会自动生成。
import { computed, ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { reportApi } from '../../api/report'
import { interviewApi } from '../../api/interview'
import { getUserId } from '../../userId'
import PageHeader from '../../components/common/PageHeader.vue'
import EmptyState from '../../components/common/EmptyState.vue'
import ErrorBlock from '../../components/common/ErrorBlock.vue'

const router = useRouter()
const loading = ref(true)
const loadError = ref('')
const rows = ref([])
const positions = ref([])
const filterPosition = ref('')
const emptyText = computed(() => (
  filterPosition.value ? '这个岗位还没有面试记录' : '还没有面试记录'
))
let requestSeq = 0

onMounted(load)

async function load() {
  const seq = ++requestSeq
  loading.value = true
  loadError.value = ''
  try {
    const [history, positionList] = await Promise.all([
      reportApi.history({
        userId: getUserId(),
        position: filterPosition.value || undefined,
      }),
      interviewApi.positions().catch(() => []),
    ])
    if (seq !== requestSeq) return
    rows.value = Array.isArray(history) ? history : []
    // 岗位接口临时失败时保留已加载的选项，避免筛选框和“全部岗位”一起消失。
    if (Array.isArray(positionList) && positionList.length) {
      positions.value = positionList
    }
  } catch (error) {
    if (seq !== requestSeq) return
    loadError.value = error.message
  } finally {
    if (seq === requestSeq) loading.value = false
  }
}

function positionName(position) {
  return positions.value.find((item) => item.id === position)?.name || position
}

function formatTime(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
}

function open(row) {
  if (!row?.session_id) return
  router.push({ name: 'report', params: { sessionId: row.session_id } })
}
</script>

<template>
  <section class="history" aria-label="历史记录">
    <PageHeader title="历史记录" />

    <div v-if="positions.length" class="toolbar">
      <el-select v-model="filterPosition" placeholder="全部岗位" class="position-filter"
                 :loading="loading" @change="load">
        <el-option label="全部岗位" value="" />
        <el-option v-for="item in positions" :key="item.id" :label="item.name" :value="item.id" />
      </el-select>
    </div>

    <el-skeleton v-if="loading" :rows="5" animated role="status" aria-label="正在加载历史记录" />
    <ErrorBlock v-else-if="loadError" :message="loadError" @retry="load" />
    <EmptyState v-else-if="!rows.length" :description="emptyText"
                action="开始面试" @action="router.push('/')" />

    <div v-else class="table-wrap">
      <el-table :data="rows" row-key="session_id" class="history-table" @row-click="open">
        <el-table-column label="岗位" min-width="120">
          <template #default="{ row }">{{ positionName(row.position) }}</template>
        </el-table-column>
        <el-table-column label="时间" min-width="150">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="总分" width="64">
          <template #default="{ row }">{{ row.total_score ?? '—' }}</template>
        </el-table-column>
      </el-table>
    </div>
  </section>
</template>

<style scoped>
.history {
  width: min(100%, 896px);
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
.toolbar {
  display: flex;
  justify-content: flex-end;
}
.position-filter {
  width: 200px;
}
.table-wrap {
  overflow-x: auto;
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
}
.history-table {
  cursor: pointer;
  --el-table-border-color: var(--line);
  font-size: var(--font-small);
}
.history-table :deep(.cell) {
  padding: 0 var(--space-1);
  overflow-wrap: anywhere;
}
@media (max-width: 640px) {
  .toolbar {
    justify-content: stretch;
  }
  .position-filter {
    width: 100%;
  }
}
</style>
