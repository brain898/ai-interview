<script setup>
// 骨架版：选岗位 → 文字面试 → 结束。语音输入（杨智瑜）、报告页（项旭）在此基础上加。
import { ref, nextTick, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from './api'

const STAGE = { self_intro: '自我介绍', tech: '技术问题', project: '项目深挖', scene: '场景题', behavior: '行为题', reverse_qa: '反问' }
const TIER = { friendly: '友好', probing: '追问', pressure: '压力' }

const screen = ref('pick')        // pick 选岗位 / talk 面试中 / done 已结束
const positions = ref([])
const position = ref('java_backend')
const pressure = ref(false)
const sessionId = ref('')
const messages = ref([])
const current = ref(null)          // 面试官最新一条消息，带环节和档位
const input = ref('')
const busy = ref(false)
const record = ref(null)
const listEl = ref(null)

onMounted(async () => {
  try {
    positions.value = await api.positions()
  } catch (e) {
    ElMessage.error('连不上后端，请先启动 backend')
  }
})

async function scrollDown() {
  await nextTick()
  listEl.value?.scrollTo({ top: listEl.value.scrollHeight, behavior: 'smooth' })
}

async function start() {
  busy.value = true
  try {
    const r = await api.start(position.value, pressure.value)
    sessionId.value = r.session_id
    messages.value = [{ role: 'interviewer', text: r.message.text }]
    current.value = r.message
    screen.value = 'talk'
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    busy.value = false
  }
}

async function send() {
  const text = input.value.trim()
  if (!text || busy.value) return
  messages.value.push({ role: 'student', text })
  input.value = ''
  busy.value = true
  scrollDown()
  try {
    const r = await api.answer(sessionId.value, text)
    messages.value.push({ role: 'interviewer', text: r.message.text })
    current.value = r.message
    if (r.message.finished) {
      record.value = await api.record(sessionId.value)
      screen.value = 'done'
    }
  } catch (e) {
    messages.value.pop()
    input.value = text
    ElMessage.error(e.message)
  } finally {
    busy.value = false
    scrollDown()
  }
}

function onKeydown(e) {
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) send()
}

function restart() {
  screen.value = 'pick'
  messages.value = []
  record.value = null
}
</script>

<template>
  <div class="page">
    <!-- 选岗位 -->
    <section v-if="screen === 'pick'" class="pick">
      <h1>选择面试岗位</h1>
      <el-radio-group v-model="position" class="positions">
        <el-radio-button v-for="p in positions" :key="p.id" :value="p.id">{{ p.name }}</el-radio-button>
      </el-radio-group>
      <el-switch v-model="pressure" active-text="压力面" />
      <el-button type="primary" size="large" :loading="busy" :disabled="!positions.length" @click="start">
        开始面试
      </el-button>
    </section>

    <!-- 面试中 / 已结束 -->
    <section v-else class="talk">
      <header>
        <strong>{{ positions.find(p => p.id === position)?.name }}</strong>
        <el-tag v-if="current" type="info">{{ STAGE[current.stage] }}</el-tag>
        <el-tag v-if="current" :type="current.tier === 'pressure' ? 'danger' : 'warning'">{{ TIER[current.tier] }}</el-tag>
      </header>

      <div ref="listEl" class="list">
        <div v-for="(m, i) in messages" :key="i" :class="['msg', m.role]">{{ m.text }}</div>
        <div v-if="busy" class="msg interviewer typing">……</div>
      </div>

      <footer v-if="screen === 'talk'">
        <el-input v-model="input" type="textarea" :rows="3" resize="none" :disabled="busy" @keydown="onKeydown" />
        <el-button type="primary" :loading="busy" :disabled="!input.trim()" @click="send">发送</el-button>
      </footer>

      <footer v-else class="done">
        <el-table v-if="record" :data="record.questions" size="small">
          <el-table-column prop="topic" label="考点" />
          <el-table-column label="环节"><template #default="{ row }">{{ STAGE[row.stage] }}</template></el-table-column>
          <el-table-column prop="follow_ups" label="追问" width="70" />
          <el-table-column prop="score" label="得分" width="70" />
        </el-table>
        <el-button type="primary" @click="restart">再来一场</el-button>
      </footer>
    </section>
  </div>
</template>

<style>
body { margin: 0; background: #f5f6f8; font-family: system-ui, -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif; }
.page { max-width: 760px; margin: 0 auto; padding: 24px 16px; box-sizing: border-box; height: 100vh; display: flex; flex-direction: column; }
.pick { display: flex; flex-direction: column; align-items: center; gap: 24px; margin-top: 18vh; }
.pick h1 { font-size: 24px; margin: 0; }
.talk { display: flex; flex-direction: column; height: 100%; gap: 12px; }
.talk header { display: flex; align-items: center; gap: 8px; }
.list { flex: 1; overflow-y: auto; display: flex; flex-direction: column; gap: 10px; padding: 4px; }
.msg { max-width: 80%; padding: 10px 14px; border-radius: 10px; line-height: 1.6; white-space: pre-wrap; font-size: 15px; }
.msg.interviewer { align-self: flex-start; background: #fff; }
.msg.student { align-self: flex-end; background: #409eff; color: #fff; }
.msg.typing { color: #999; }
footer { display: flex; gap: 8px; align-items: flex-end; }
footer.done { flex-direction: column; align-items: stretch; }
</style>
