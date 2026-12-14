<script setup>
// 历史记录（项旭）。只展示已生成报告的面试，点击进入对应报告。
import { ref, onMounted } from 'vue'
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

onMounted(load)

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const [history, positionList] = await Promise.all([
      reportApi.history({ userId: getUserId() }),
      interviewApi.positions().catch(() => []),
    ])
    rows.value = Array.isArray(history) ? history : []
    positions.value = Array.isArray(positionList) ? positionList : []
  } catch (error) {
    loadError.value = error.message
  } finally {
    loading.value = false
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

    <el-skeleton v-if="loading" :rows="5" animated role="status" aria-label="正在加载历史记录" />
    <ErrorBlock v-else-if="loadError" :message="loadError" @retry="load" />
    <EmptyState v-else-if="!rows.length" description="还没有面试记录"
                action="开始面试" @action="router.push('/')" />

    <div v-else class="history-body">
      <div class="table-wrap">
        <el-table :data="rows" row-key="session_id" class="history-table" @row-click="open">
          <el-table-column label="岗位" min-width="160">
            <template #default="{ row }">{{ positionName(row.position) }}</template>
          </el-table-column>
          <el-table-column label="时间" min-width="180">
            <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="总分" width="88">
            <template #default="{ row }">{{ row.total_score }}</template>
          </el-table-column>
          <el-table-column label="操作" width="120">
            <template #default="{ row }">
              <el-button text @click.stop="open(row)">查看报告</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <div class="mobile-list">
        <button v-for="row in rows" :key="row.session_id" type="button" class="mobile-card"
                :aria-label="`查看${positionName(row.position)}的评估报告`" @click="open(row)">
          <span class="card-head">
            <span class="card-position">{{ positionName(row.position) }}</span>
            <span class="card-score">{{ row.total_score }} 分</span>
          </span>
          <span class="card-time">{{ formatTime(row.created_at) }}</span>
          <span class="card-action">查看报告 <span aria-hidden="true">→</span></span>
        </button>
      </div>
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
}
.mobile-list {
  display: none;
}
.mobile-card {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 0.55rem;
  padding: 1rem 1.1rem;
  text-align: left;
  color: var(--ink);
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  font: inherit;
  cursor: pointer;
}
.mobile-card + .mobile-card {
  margin-top: var(--space-3);
}
.mobile-card:focus-visible {
  outline: 2px solid var(--primary);
  outline-offset: 2px;
}
.card-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 1rem;
}
.card-position {
  font-weight: 600;
}
.card-score {
  flex: none;
  color: var(--primary);
  font-variant-numeric: tabular-nums;
  font-weight: 600;
}
.card-time {
  color: var(--text-secondary);
  font-size: 0.86rem;
}
.card-action {
  align-self: flex-end;
  color: var(--primary);
  font-size: 0.88rem;
}
@media (max-width: 720px) {
  .table-wrap {
    display: none;
  }
  .mobile-list {
    display: block;
  }
}
</style>
