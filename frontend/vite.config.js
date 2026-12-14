import { readFileSync, existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 仅提取三个技术考点作卡片标签，不把题目和答案打进客户端。可选岗位仍由 API 决定。
function positionTopics() {
  const root = new URL('../knowledge_base/', import.meta.url)
  const list = new URL('positions.json', root)
  const topics = {}
  if (!existsSync(list)) return topics
  for (const { id } of JSON.parse(readFileSync(list, 'utf8'))) {
    const file = new URL(`question_bank/${id}.json`, root)
    if (!existsSync(file)) continue
    const bank = JSON.parse(readFileSync(file, 'utf8'))
    const names = bank.filter(q => q.type === 'tech' && q.topic).map(q => q.topic)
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
