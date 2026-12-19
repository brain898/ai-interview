<script setup>
import { computed, ref, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowDown, ArrowRight, Clock, Operation, VideoPlay } from '@element-plus/icons-vue'
import { interviewApi } from '../../api/interview'
import { getUserId } from '../../userId'
import PageHeader from '../../components/common/PageHeader.vue'
import EmptyState from '../../components/common/EmptyState.vue'
import ErrorBlock from '../../components/common/ErrorBlock.vue'
import PositionArt from './PositionArt.vue'

const router = useRouter()
const positions = ref([])
const topics = __POSITION_TOPICS__
const selected = ref('')
const pressure = ref(false)
const loading = ref(true)
const starting = ref(false)
const loadError = ref('')
const startError = ref('')
const lastSession = ref(null)
const resumePosition = computed(() => positions.value.find(p => p.id === lastSession.value?.position))

onMounted(loadPositions)
onMounted(checkSession)

async function checkSession() {
  // 独立查询，旧会话失效或服务暂时不可用都不阻塞选岗。
  try {
    const key = 'ai-interview.last-session'
    const id = sessionStorage.getItem(key)
    if (!id || !/^[\w-]+$/.test(id)) return
    const record = await interviewApi.record(id).catch(error => {
      if (error.status !== 404) throw error
      return null
    })
    if (sessionStorage.getItem(key) !== id) return
    if (!record || record.finished === true) {
      sessionStorage.removeItem(key)
    } else if (record.session_id === id && record.finished === false) {
      lastSession.value = { id, position: record.position }
    }
  } catch {
    // 本次没有可确认的续面记录。
  }
}

async function loadPositions() {
  loading.value = true
  loadError.value = ''
  try {
    const data = await interviewApi.positions()
    if (!Array.isArray(data) || data.some(p =>
      typeof p?.id !== 'string' || !p.id.trim() || typeof p.name !== 'string' || !p.name.trim()
    )) throw new Error('岗位数据格式异常，请重试')
    positions.value = data
    selected.value = data[0]?.id ?? ''
  } catch (error) {
    loadError.value = error.message
  } finally {
    loading.value = false
  }
}

// 创建会话期间离开页面时，不强制把用户拉回面试页。
let left = false
onUnmounted(() => { left = true })

async function start() {
  if (!selected.value || starting.value) return
  startError.value = ''
  starting.value = true
  try {
    const { session_id } = await interviewApi.start({
      position: selected.value,
      pressure: pressure.value,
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
  <section class="home" aria-label="选择面试岗位">
    <PageHeader title="选择面试岗位">
      <div class="options">
        <span class="time"><el-icon><Clock /></el-icon>约 30 分钟</span>
        <el-popover trigger="click" placement="bottom-end" :disabled="starting">
          <template #reference>
            <el-button text :icon="Operation" :disabled="starting">
              更多设置<el-icon><ArrowDown /></el-icon>
            </el-button>
          </template>
          <el-switch v-model="pressure" :disabled="starting" active-text="压力面"
                     aria-label="压力面" @change="startError = ''" />
        </el-popover>
      </div>
    </PageHeader>

    <div v-if="loading" class="grid" role="status" aria-label="正在加载岗位">
      <el-skeleton v-for="i in 2" :key="i" animated>
        <template #template><el-skeleton-item class="loading-card" /></template>
      </el-skeleton>
    </div>
    <ErrorBlock v-else-if="loadError" :message="loadError" @retry="loadPositions" />
    <EmptyState v-else-if="!positions.length" description="暂无可选岗位"
                action="重新加载" @action="loadPositions" />
    <template v-else>
      <el-radio-group v-model="selected" class="grid" aria-label="面试岗位"
                      :disabled="starting" @change="startError = ''">
        <el-radio v-for="p in positions" :key="p.id" :value="p.id" border
                  class="position" :aria-label="p.name">
          <PositionArt :name="p.name" />
          <span class="name">{{ p.name }}</span>
          <span class="topics">
            <el-tag v-for="topic in topics[p.id]" :key="topic" type="info" effect="light" :disable-transitions="true">
              {{ topic }}
            </el-tag>
          </span>
        </el-radio>
      </el-radio-group>

      <ErrorBlock v-if="startError" :message="startError" @retry="start" />
      <div v-else class="actions">
        <el-tag v-if="pressure" type="warning" :closable="!starting" :disable-transitions="true"
                @close="pressure = false">压力面</el-tag>
        <el-button type="primary" size="large" :loading="starting" :disabled="!selected" @click="start">
          {{ starting ? '正在创建面试' : '开始面试' }}
          <el-icon v-if="!starting"><ArrowRight /></el-icon>
        </el-button>
      </div>
      <el-button v-if="resumePosition" class="resume" text :icon="VideoPlay" :disabled="starting"
                 @click="router.push({ name: 'interview', params: { sessionId: lastSession.id } })">
        继续上次的 {{ resumePosition.name }} 面试
      </el-button>
    </template>
  </section>
</template>

<style scoped>
.home {
  width: min(100%, 896px);
  margin: 0 auto;
  min-height: 100%;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: var(--space-4);
}
.time, .options, .actions, .topics {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-1);
}
.time { font-size: var(--font-small); color: var(--muted); }
.options .el-button { padding-inline: var(--space-2) 0; }
.options .el-button :deep(span), .actions .el-button :deep(span) { gap: var(--space-1); }
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 288px), 1fr));
  gap: var(--space-3);
  justify-items: center;
}
.loading-card { height: 352px; border-radius: var(--radius); }
.position.el-radio {
  width: 100%;
  max-width: 488px;
  margin: 0;
  height: 100%;
  min-height: 352px;
  padding: 0;
  position: relative;
  text-align: center;
  white-space: normal;
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  transition: box-shadow .2s, border-color .2s;
}
.position.el-radio:hover { border-color: var(--el-color-primary-light-3); }
.position.el-radio.is-checked {
  background: linear-gradient(180deg, var(--surface), var(--paper) 66%);
  border-color: var(--primary);
  box-shadow: inset 0 0 0 1px var(--primary), var(--shadow-active);
}
.position:has(:focus-visible) { outline: 2px solid var(--primary); outline-offset: var(--space-1); }
.position :deep(.el-radio__input) {
  position: absolute;
  top: var(--space-3);
  right: var(--space-3);
  z-index: 1;
  --el-radio-input-width: var(--space-3);
  --el-radio-input-height: var(--space-3);
}
.position :deep(.el-radio__inner::after) { width: var(--space-1); height: var(--space-1); }
.position :deep(.el-radio__label) {
  width: 100%;
  padding: var(--space-3) var(--space-2) var(--space-4);
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-2);
}
.name { font-size: var(--font-title); font-weight: 600; color: var(--ink); overflow-wrap: anywhere; }
.topics { flex-wrap: wrap; }
.topics .el-tag {
  font-size: var(--font-small);
  padding: 0 var(--space-1);
  height: auto;
  line-height: 2;
  color: var(--muted);
  border-color: transparent;
  white-space: normal;
  overflow-wrap: anywhere;
}
.position.is-checked .el-tag {
  background: var(--tint);
  color: var(--el-color-primary-dark-2);
}
.actions .el-button {
  min-width: 224px;
  height: var(--space-6);
  font-size: var(--font-body);
  font-weight: 600;
  border-radius: var(--space-1);
  box-shadow: var(--shadow-active);
}
.resume {
  align-self: center;
  margin-top: calc(-1 * var(--space-2));
  color: var(--el-color-primary-dark-2);
}
@media (max-width: 912px) {
  .grid { gap: var(--space-2); }
}
@media (max-width: 640px) {
  .home { justify-content: start; gap: var(--space-3); }
  .time { display: none; }
  .options .el-button { padding: 0; font-size: var(--font-small); }
  .position.el-radio, .loading-card { min-height: 160px; max-width: none; }
  .loading-card { height: 160px; }
  .position :deep(.el-radio__label) {
    display: grid;
    grid-template-columns: 32% minmax(0, 1fr);
    gap: var(--space-1);
    padding: var(--space-2) var(--space-1);
    text-align: left;
  }
  .position :deep(.el-radio__input) {
    top: var(--space-2);
    right: var(--space-2);
    --el-radio-input-width: var(--space-2);
    --el-radio-input-height: var(--space-2);
  }
  .name { font-size: var(--font-body); padding-right: var(--space-3); }
  .topics { justify-content: start; }
  .actions .el-button { width: 100%; min-width: 0; }
}
@media (max-width: 640px) and (max-height: 640px) {
  .home { gap: var(--space-2); }
  .position.el-radio, .loading-card { min-height: 136px; }
  .loading-card { height: 136px; }
  .resume { margin-top: 0; }
}
</style>
