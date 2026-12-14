import { readFileSync, existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 仅提取三个技术考点作卡片标签，不把题目和答案打进客户端。可选岗位仍由 API 决定。
// 题库文件读不了或格式不对时只跳过标签，不让前端启动失败。
function readJson(file) {
  try {
    return JSON.parse(readFileSync(file, 'utf8'))
  } catch (error) {
    console.warn(`[卡片标签] 跳过 ${fileURLToPath(file)}：${error.message}`)
    return null
  }
}

function positionTopics() {
  const root = new URL('../knowledge_base/', import.meta.url)
  const list = new URL('positions.json', root)
  const topics = {}
  const positions = existsSync(list) ? readJson(list) : null
  if (!Array.isArray(positions)) return topics
  for (const { id } of positions) {
    const file = new URL(`question_bank/${id}.json`, root)
    const bank = existsSync(file) ? readJson(file) : null
    if (!Array.isArray(bank)) continue
    const names = bank.filter(q => q?.type === 'tech' && q.topic).map(q => q.topic)
    topics[id] = [...new Set(names)].slice(0, 3)
  }
  return topics
}

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: { '@samples': fileURLToPath(new URL('../docs/接口样例/', import.meta.url)) },
  },
  define: { __POSITION_TOPICS__: JSON.stringify(positionTopics()) },
  server: {
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
})
