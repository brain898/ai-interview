<script setup>
// 简历粘贴与结构化事实编辑弹层（按需打开，不持久化原文件与个人隐私）。
import { ref, watch } from 'vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  initialTab: { type: String, default: 'edit' }, // 'paste' | 'edit'
  profile: { type: Object, default: null },
  draftVersion: { type: Number, default: 0 },
  parsing: { type: Boolean, default: false },
  parseError: { type: String, default: '' },
  warnings: { type: Array, default: () => [] },
})

const emit = defineEmits(['update:modelValue', 'parse-text', 'save', 'cancel', 'clear'])

const tab = ref('edit')
const pasteText = ref('')
const draft = ref(emptyProfile())

function emptyProfile() {
  return {
    education: [],
    skills: [],
    projects: [],
    internships: [],
    competitions: [],
    other_practices: [],
    source_type: 'manual',
  }
}

function cloneProfile(src) {
  if (!src) return emptyProfile()
  return {
    education: [...(src.education || [])],
    skills: (src.skills || []).map((s) => ({ name: s.name || '', level: s.level || '' })),
    projects: (src.projects || []).map((p) => ({
      name: p.name || '',
      role: p.role || '',
      summary: p.summary || '',
      tech_text: Array.isArray(p.tech_stack) ? p.tech_stack.join('、') : '',
      challenge_text: Array.isArray(p.challenges) ? p.challenges.join('；') : '',
      result_text: Array.isArray(p.results) ? p.results.join('；') : '',
    })),
    internships: [...(src.internships || [])],
    competitions: [...(src.competitions || [])],
    other_practices: [...(src.other_practices || [])],
    source_type: src.source_type || 'manual',
  }
}

watch(() => props.modelValue, (open) => {
  if (open) {
    tab.value = props.initialTab === 'paste' ? 'paste' : 'edit'
    draft.value = cloneProfile(props.profile)
    pasteText.value = ''
  }
})

watch(() => props.draftVersion, () => {
  if (props.modelValue) {
    draft.value = cloneProfile(props.profile)
    if (props.initialTab === 'edit') {
      tab.value = 'edit'
    }
  }
})

function splitTokens(text) {
  return String(text || '')
    .split(/[、,，;；\n]+/)
    .map((s) => s.trim())
    .filter(Boolean)
}

function addSkill() {
  draft.value.skills.push({ name: '', level: '' })
}
function removeSkill(i) {
  draft.value.skills.splice(i, 1)
}
function addProject() {
  draft.value.projects.push({ name: '', role: '', summary: '', tech_text: '', challenge_text: '', result_text: '' })
}
function removeProject(i) {
  draft.value.projects.splice(i, 1)
}
function addLine(key) {
  draft.value[key].push('')
}
function removeLine(key, i) {
  draft.value[key].splice(i, 1)
}

function submitPaste() {
  const text = pasteText.value.trim()
  if (!text || props.parsing) return
  emit('parse-text', text)
}

function confirmSave() {
  const cleaned = {
    education: draft.value.education.map((s) => s.trim()).filter(Boolean),
    skills: draft.value.skills
      .map((s) => ({ name: s.name.trim(), level: s.level.trim() }))
      .filter((s) => s.name),
    projects: draft.value.projects
      .map((p) => ({
        name: p.name.trim(),
        role: p.role.trim(),
        summary: p.summary.trim(),
        tech_stack: splitTokens(p.tech_text),
        challenges: splitTokens(p.challenge_text),
        results: splitTokens(p.result_text),
      }))
      .filter((p) => p.name),
    internships: draft.value.internships.map((s) => s.trim()).filter(Boolean),
    competitions: draft.value.competitions.map((s) => s.trim()).filter(Boolean),
    other_practices: draft.value.other_practices.map((s) => s.trim()).filter(Boolean),
    source_type: draft.value.source_type || 'manual',
  }
  emit('save', cleaned)
  emit('update:modelValue', false)
}

function cancelDialog() {
  pasteText.value = ''
  draft.value = emptyProfile()
  emit('cancel')
  emit('update:modelValue', false)
}

function clearAll() {
  pasteText.value = ''
  draft.value = emptyProfile()
  emit('clear')
  emit('update:modelValue', false)
}

function onDialogModelUpdate(val) {
  if (!val) {
    cancelDialog()
  } else {
    emit('update:modelValue', true)
  }
}
</script>

<template>
  <el-dialog
    :model-value="modelValue"
    title="准备简历"
    width="min(720px, 94vw)"
    destroy-on-close
    @update:model-value="onDialogModelUpdate"
  >
    <el-tabs v-model="tab">
      <el-tab-pane label="粘贴文本" name="paste">
        <div class="pane">
          <el-alert v-if="parseError" :title="parseError" type="error" show-icon :closable="false" />
          <el-input
            v-model="pasteText"
            type="textarea"
            :rows="8"
            maxlength="12000"
            show-word-limit
            placeholder="粘贴简历正文"
            :disabled="parsing"
          />
          <div class="pane-actions">
            <el-button type="primary" :loading="parsing" :disabled="!pasteText.trim()" @click="submitPaste">
              {{ parsing ? '正在提取' : '提取经历' }}
            </el-button>
          </div>
        </div>
      </el-tab-pane>

      <el-tab-pane label="编辑事实" name="edit">
        <div class="pane">
          <el-alert v-if="parseError" :title="parseError" type="error" show-icon :closable="false" />
          <el-alert v-for="(w, idx) in warnings" :key="idx" :title="w" type="warning" show-icon :closable="false" />

          <div class="group">
            <div class="group-head">
              <span>项目经历</span>
              <el-button text size="small" @click="addProject">添加项目</el-button>
            </div>
            <div v-for="(p, i) in draft.projects" :key="`p-${i}`" class="card">
              <div class="row-2">
                <el-input v-model="p.name" placeholder="项目名" />
                <el-input v-model="p.role" placeholder="个人职责" />
              </div>
              <el-input v-model="p.summary" placeholder="项目目标与内容" />
              <el-input v-model="p.tech_text" placeholder="技术栈（顿号分隔）" />
              <div class="row-2">
                <el-input v-model="p.challenge_text" placeholder="难点与解决" />
                <el-input v-model="p.result_text" placeholder="结果与验证" />
              </div>
              <div class="card-foot">
                <el-button text type="danger" size="small" @click="removeProject(i)">删除</el-button>
              </div>
            </div>
          </div>

          <div class="group">
            <div class="group-head">
              <span>技术栈</span>
              <el-button text size="small" @click="addSkill">添加技能</el-button>
            </div>
            <div v-for="(s, i) in draft.skills" :key="`s-${i}`" class="skill-row">
              <el-input v-model="s.name" placeholder="技术名" />
              <el-input v-model="s.level" placeholder="熟练度" />
              <el-button text type="danger" size="small" @click="removeSkill(i)">删除</el-button>
            </div>
          </div>

          <div class="group">
            <div class="group-head">
              <span>教育背景</span>
              <el-button text size="small" @click="addLine('education')">添加</el-button>
            </div>
            <div v-for="(_, i) in draft.education" :key="`e-${i}`" class="line-row">
              <el-input v-model="draft.education[i]" placeholder="学校与专业" />
              <el-button text type="danger" size="small" @click="removeLine('education', i)">删除</el-button>
            </div>
          </div>

          <div class="group">
            <div class="group-head">
              <span>实习经历</span>
              <el-button text size="small" @click="addLine('internships')">添加</el-button>
            </div>
            <div v-for="(_, i) in draft.internships" :key="`i-${i}`" class="line-row">
              <el-input v-model="draft.internships[i]" placeholder="实习经历" />
              <el-button text type="danger" size="small" @click="removeLine('internships', i)">删除</el-button>
            </div>
          </div>

          <div class="group">
            <div class="group-head">
              <span>竞赛与实践</span>
              <el-button text size="small" @click="addLine('competitions')">添加竞赛</el-button>
              <el-button text size="small" @click="addLine('other_practices')">添加实践</el-button>
            </div>
            <div v-for="(_, i) in draft.competitions" :key="`c-${i}`" class="line-row">
              <el-input v-model="draft.competitions[i]" placeholder="竞赛经历" />
              <el-button text type="danger" size="small" @click="removeLine('competitions', i)">删除</el-button>
            </div>
            <div v-for="(_, i) in draft.other_practices" :key="`o-${i}`" class="line-row">
              <el-input v-model="draft.other_practices[i]" placeholder="其他实践" />
              <el-button text type="danger" size="small" @click="removeLine('other_practices', i)">删除</el-button>
            </div>
          </div>
        </div>
      </el-tab-pane>
    </el-tabs>

    <template #footer>
      <div class="dialog-foot">
        <el-button text type="danger" @click="clearAll">清空简历</el-button>
        <div class="foot-right">
          <el-button @click="cancelDialog">取消</el-button>
          <el-button v-if="tab === 'edit'" type="primary" @click="confirmSave">确认使用</el-button>
        </div>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.pane {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  max-height: 56vh;
  overflow-y: auto;
  padding-right: 4px;
}
.pane-actions {
  display: flex;
  justify-content: flex-end;
}
.group {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
.group-head {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  font-weight: 600;
  font-size: var(--font-small);
}
.card {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-2);
  border: 1px solid var(--line);
  border-radius: var(--space-1);
  background: var(--surface);
}
.row-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-1);
}
.skill-row {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr) auto;
  gap: var(--space-1);
  align-items: center;
}
.line-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: var(--space-1);
  align-items: center;
}
.card-foot {
  display: flex;
  justify-content: flex-end;
}
.dialog-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-1);
}
.foot-right {
  display: flex;
  gap: var(--space-1);
}
@media (max-width: 640px) {
  .row-2, .skill-row {
    grid-template-columns: 1fr;
  }
}
</style>
