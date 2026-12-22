<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowDown, ArrowRight, Clock, Document, EditPen, Operation, Upload } from '@element-plus/icons-vue'
import { interviewApi } from '../../api/interview'
import { getUserId } from '../../userId'
import { activeInterview, clearActiveInterview, setActiveInterview } from '../../activeInterview'
import PageHeader from '../../components/common/PageHeader.vue'
import EmptyState from '../../components/common/EmptyState.vue'
import ErrorBlock from '../../components/common/ErrorBlock.vue'
import PositionArt from './PositionArt.vue'
import ResumeDialog from './ResumeDialog.vue'

const STYLE_OPTIONS = [
  { value: 'practice', label: '练习面试' },
  { value: 'standard', label: '标准面试' },
  { value: 'pressure', label: '压力面试' },
]
const MAX_PDF_BYTES = 5 * 1024 * 1024

const router = useRouter()
const positions = ref([])
const topics = __POSITION_TOPICS__
const selected = ref('')
const style = ref('standard')
const loading = ref(true)
const starting = ref(false)
const loadError = ref('')
const startError = ref('')
const confirmedSessionId = ref('')

// 可选简历状态（仅保存在当前页内存，不写入浏览器存储）
// resumeProfile 为已确认使用的简历；resumeDraft 仅供弹层编辑和解析结果暂存，点「确认使用」后才提交。
const fileInputEl = ref(null)
const resumeProfile = ref(null)
const resumeDraft = ref(null)
const resumeDraftVersion = ref(0)
const resumeWarnings = ref([])
const resumeError = ref('')
const parsingResume = ref(false)
const resumeDialogOpen = ref(false)
const resumeDialogTab = ref('edit')
let parseSeq = 0

function cancelPendingParse() {
  parseSeq++
  parsingResume.value = false
}

const styleLabel = computed(() => STYLE_OPTIONS.find((item) => item.value === style.value)?.label || '标准面试')
const hasResume = computed(() => {
  const p = resumeProfile.value
  if (!p) return false
  return Boolean(
    p.projects?.length || p.skills?.length || p.education?.length
    || p.internships?.length || p.competitions?.length || p.other_practices?.length
  )
})
const resumeSummaryText = computed(() => {
  const p = resumeProfile.value
  if (!p) return ''
  const parts = []
  if (p.projects?.length) parts.push(`${p.projects.length} 个项目`)
  if (p.skills?.length) parts.push(`${p.skills.length} 项技能`)
  if (p.internships?.length) parts.push(`${p.internships.length} 段实习`)
  return parts.length ? `已准备简历（${parts.join('、')}）` : '已准备简历'
})

onMounted(loadPositions)
onMounted(checkSession)

async function checkSession() {
  const id = activeInterview.value?.sessionId
  if (!id) return
  try {
    const record = await interviewApi.record(id)
    if (left || activeInterview.value?.sessionId !== id || record?.session_id !== id) return
    if (record.finished === true) clearActiveInterview(id)
    if (record.finished === false) confirmedSessionId.value = id
  } catch (error) {
    // 仅清理确实不存在的场次，网络错误不丢失续面记录。
    if (!left && error.status === 404) clearActiveInterview(id)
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

function triggerUpload() {
  if (parsingResume.value || starting.value) return
  resumeError.value = ''
  fileInputEl.value?.click()
}

async function onFileSelected(event) {
  const file = event.target?.files?.[0]
  if (event.target) event.target.value = ''
  if (!file) return

  resumeError.value = ''
  resumeWarnings.value = []
  if (!file.name.toLowerCase().endsWith('.pdf')) {
    resumeError.value = '仅支持 PDF 格式，请改用粘贴文本'
    return
  }
  if (file.size === 0) {
    resumeError.value = '简历文件为空，请改用粘贴文本'
    return
  }
  if (file.size > MAX_PDF_BYTES) {
    resumeError.value = '文件超过 5 MB，请改用粘贴文本'
    return
  }

  const seq = ++parseSeq
  parsingResume.value = true
  try {
    const res = await interviewApi.parseResumeFile(file, selected.value)
    if (left || seq !== parseSeq) return
    resumeDraft.value = res.profile
    resumeDraftVersion.value++
    resumeWarnings.value = res.warnings || []
    resumeDialogTab.value = 'edit'
    resumeDialogOpen.value = true
  } catch (error) {
    if (left || seq !== parseSeq) return
    resumeError.value = error.message
  } finally {
    if (seq === parseSeq) parsingResume.value = false
  }
}

function openPasteDialog() {
  if (starting.value) return
  resumeError.value = ''
  resumeWarnings.value = []
  resumeDraft.value = resumeProfile.value
  resumeDraftVersion.value++
  resumeDialogTab.value = 'paste'
  resumeDialogOpen.value = true
}

function openEditDialog() {
  if (starting.value) return
  resumeError.value = ''
  resumeWarnings.value = []
  resumeDraft.value = resumeProfile.value
  resumeDraftVersion.value++
  resumeDialogTab.value = 'edit'
  resumeDialogOpen.value = true
}

async function onParseText(text) {
  const seq = ++parseSeq
  resumeError.value = ''
  resumeWarnings.value = []
  parsingResume.value = true
  try {
    const res = await interviewApi.parseResumeText(text, selected.value)
    if (left || seq !== parseSeq) return
    resumeDraft.value = res.profile
    resumeDraftVersion.value++
    resumeWarnings.value = res.warnings || []
    resumeDialogTab.value = 'edit'
  } catch (error) {
    if (left || seq !== parseSeq) return
    resumeError.value = error.message
  } finally {
    if (seq === parseSeq) parsingResume.value = false
  }
}

function onSaveResume(cleaned) {
  cancelPendingParse() // 作废任何未返回的旧解析请求并解除加载状态
  const hasAny = Boolean(
    cleaned.projects.length || cleaned.skills.length || cleaned.education.length
    || cleaned.internships.length || cleaned.competitions.length || cleaned.other_practices.length
  )
  resumeProfile.value = hasAny ? cleaned : null
  resumeDraft.value = resumeProfile.value
  resumeError.value = ''
  resumeWarnings.value = []
}

function onCancelResumeDialog() {
  cancelPendingParse()
  resumeDraft.value = resumeProfile.value
  resumeWarnings.value = []
  resumeError.value = ''
}

function clearResume() {
  cancelPendingParse()
  resumeProfile.value = null
  resumeDraft.value = null
  resumeWarnings.value = []
  resumeError.value = ''
}

async function start() {
  if (!selected.value || starting.value || parsingResume.value) return
  startError.value = ''
  starting.value = true
  try {
    const { session_id } = await interviewApi.start({
      position: selected.value,
      style: style.value,
      userId: getUserId(),
      resumeProfile: hasResume.value ? resumeProfile.value : null,
    })
    if (!session_id) throw new Error('未收到面试编号')
    const chosenName = positions.value.find((p) => p.id === selected.value)?.name || selected.value
    setActiveInterview(session_id, chosenName)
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
        <el-popover trigger="click" placement="bottom-end" width="240" :disabled="starting">
          <template #reference>
            <el-button text :icon="Operation" :disabled="starting">
              更多设置<el-icon><ArrowDown /></el-icon>
            </el-button>
          </template>
          <div class="mode-box">
            <span class="mode-label">面试模式</span>
            <el-radio-group v-model="style" class="mode-group" :disabled="starting" @change="startError = ''">
              <el-radio v-for="opt in STYLE_OPTIONS" :key="opt.value" :value="opt.value">
                {{ opt.label }}
              </el-radio>
            </el-radio-group>
          </div>
        </el-popover>
      </div>
    </PageHeader>

    <div v-if="activeInterview && activeInterview.sessionId === confirmedSessionId" class="resume">
      <span>{{ activeInterview.positionName ? `${activeInterview.positionName}面试进行中` : '面试进行中' }}</span>
      <el-button :disabled="starting" @click="router.push({ name: 'interview', params: { sessionId: activeInterview.sessionId } })">
        继续面试
      </el-button>
    </div>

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

      <div class="resume-bar">
        <input ref="fileInputEl" type="file" accept=".pdf,application/pdf" class="sr-file"
               aria-label="上传 PDF 简历" @change="onFileSelected" />
        <div class="resume-row">
          <span class="resume-title">
            <el-icon><Document /></el-icon>
            {{ hasResume ? resumeSummaryText : '简历（可选）' }}
          </span>
          <div class="resume-btns">
            <el-button size="small" :icon="Upload" :loading="parsingResume" :disabled="starting" @click="triggerUpload">
              上传简历
            </el-button>
            <el-button size="small" :icon="EditPen" :disabled="starting || parsingResume" @click="openPasteDialog">
              粘贴文本
            </el-button>
            <el-button v-if="hasResume" size="small" text :disabled="starting" @click="openEditDialog">
              编辑
            </el-button>
            <el-button v-if="hasResume" size="small" text type="danger" :disabled="starting" @click="clearResume">
              清空
            </el-button>
          </div>
        </div>
        <el-alert v-if="resumeError" :title="resumeError" type="error" show-icon :closable="false">
          <template #default>
            <div class="error-actions">
              <el-button size="small" text type="primary" @click="openPasteDialog">改用粘贴文本</el-button>
              <el-button size="small" text @click="openEditDialog">手动补充</el-button>
            </div>
          </template>
        </el-alert>
      </div>

      <ErrorBlock v-if="startError" :message="startError" @retry="start" />
      <div v-else class="actions">
        <el-tag v-if="style !== 'standard'" :type="style === 'pressure' ? 'warning' : 'success'"
                :closable="!starting" :disable-transitions="true" @close="style = 'standard'">
          {{ styleLabel }}
        </el-tag>
        <el-button type="primary" size="large" :loading="starting"
                   :disabled="!selected || parsingResume" @click="start">
          {{ starting ? '正在创建面试' : '开始面试' }}
          <el-icon v-if="!starting"><ArrowRight /></el-icon>
        </el-button>
      </div>
    </template>

    <ResumeDialog
      v-model="resumeDialogOpen"
      :initial-tab="resumeDialogTab"
      :profile="resumeDraft"
      :draft-version="resumeDraftVersion"
      :parsing="parsingResume"
      :parse-error="resumeError"
      :warnings="resumeWarnings"
      @parse-text="onParseText"
      @save="onSaveResume"
      @cancel="onCancelResumeDialog"
      @clear="clearResume"
    />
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
  gap: var(--space-3);
}
.time, .options, .actions, .topics {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-1);
}
.mode-box {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
.mode-label {
  font-size: var(--font-small);
  font-weight: 600;
  color: var(--ink);
}
.mode-group {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--space-1);
}
.resume {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-2);
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  font-size: var(--font-body);
}
.resume-bar {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-2);
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: var(--radius);
}
.resume-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-1);
}
.resume-title {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  font-size: var(--font-small);
  color: var(--muted);
}
.resume-btns {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-1);
}
.sr-file {
  display: none;
}
.error-actions {
  display: flex;
  gap: var(--space-1);
  margin-top: 4px;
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
@media (max-width: 912px) {
  .grid { gap: var(--space-2); }
}
@media (max-width: 640px) {
  .home { justify-content: start; gap: var(--space-2); }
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
}
</style>
