<script setup>
import { ref, computed } from 'vue'
import { useRoute } from 'vue-router'
import { ChatLineRound, Reading, Clock, Expand, Fold } from '@element-plus/icons-vue'
import { getUserId } from './userId'
import { activeInterview } from './activeInterview'

getUserId()
const route = useRoute()
const compact = ref(false)
const interviewPath = computed(() => (
  activeInterview.value ? `/interview/${activeInterview.value.sessionId}` : '/'
))
const navigation = computed(() => [
  { path: interviewPath.value, label: '模拟面试', icon: ChatLineRound },
  { path: '/questions', label: '题库浏览', icon: Reading },
  { path: '/history', label: '历史记录', icon: Clock },
])
const activePath = computed(() => {
  if (route.name === 'home' || route.name === 'interview') return interviewPath.value
  if (route.name === 'report') return '/history'
  return route.path
})
</script>

<template>
  <div class="shell" :class="{ compact }">
    <nav aria-label="主导航">
      <div class="brand">
        <svg viewBox="0 0 40 40" aria-hidden="true">
          <path fill="currentColor" d="M1 14Q1 2 13 2H27Q39 2 39 14V23Q39 35 27 35H16L8 39Q6 40 6 37V33Q1 30 1 23Z"/>
          <path stroke="var(--paper)" stroke-width="3" stroke-linecap="round" d="M10 17v4M15 13v11M20 9v19M25 14v9M30 17v4"/>
        </svg>
        <span>AI 模拟面试</span>
      </div>
      <el-menu router :default-active="activePath">
        <el-menu-item v-for="item in navigation" :key="item.path" :index="item.path"
                      :title="item.label" :aria-label="item.label">
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.label }}</span>
        </el-menu-item>
      </el-menu>
      <svg class="wave" viewBox="0 0 224 112" fill="none" aria-hidden="true">
        <path v-for="i in 16" :key="i" stroke="currentColor"
              :d="`M-8 ${28 + 3*i} C68 ${112 - 5*i} 142 ${-44 + 9*i} 232 ${48 + 2*i}`" />
      </svg>
      <el-button text class="fold" :aria-label="compact ? '展开导航' : '收起导航'"
                 :icon="compact ? Expand : Fold" @click="compact = !compact">
        <span v-if="!compact">收起导航</span>
      </el-button>
    </nav>

    <main :class="{ 'interview-area': route.name === 'interview' }">
      <router-view :key="route.path" />
    </main>
  </div>
</template>

<style scoped>
.shell {
  display: grid;
  grid-template-columns: var(--side-width) minmax(0, 1fr);
  height: 100vh;
  height: 100dvh;
  background: radial-gradient(ellipse at 70% 5%, var(--tint), transparent 60%), var(--surface);
}
nav {
  display: flex;
  flex-direction: column;
  padding: var(--space-4) var(--space-2) var(--space-3);
  background: var(--paper);
  border-right: 1px solid var(--line);
  overflow-y: auto;
}
.brand {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-1);
  margin-bottom: var(--space-6);
  font-size: var(--font-title);
  font-weight: 700;
  white-space: nowrap;
}
.brand svg { width: var(--space-5); color: var(--primary); }
.el-menu {
  border: none;
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  --el-menu-item-height: var(--space-6);
}
.el-menu-item {
  color: var(--muted);
  border-radius: var(--space-1);
  padding: 0 var(--space-3) !important;
  font-size: var(--font-body);
  gap: var(--space-1);
}
.el-menu-item .el-icon { margin: 0; font-size: var(--font-title); }
.el-menu-item.is-active {
  font-weight: 600;
  color: var(--el-color-primary-dark-2);
  background: var(--tint);
}
.wave {
  margin: auto calc(-1 * var(--space-2)) var(--space-3);
  flex-shrink: 0;
  color: var(--primary);
  opacity: .14;
}
.fold {
  justify-content: start;
  padding: 0 var(--space-3);
  height: var(--space-5);
  flex-shrink: 0;
  color: var(--muted);
}
main {
  padding: var(--space-4);
  box-sizing: border-box;
  min-height: 0;
  overflow: auto;
}
@media (min-width: 897px) {
  .compact { --side-width: 88px; }
  .compact .wave { visibility: hidden; }
  .compact .brand span, .compact .el-menu-item span { display: none; }
  .compact .el-menu-item, .compact .fold { padding: 0 !important; justify-content: center; }
}
@media (max-width: 896px) {
  .shell { grid-template-columns: 1fr; grid-template-rows: auto minmax(0, 1fr); }
  nav {
    flex-direction: row;
    padding: var(--space-1) var(--space-2);
    border-right: none;
    border-bottom: 1px solid var(--line);
    justify-content: space-between;
  }
  .brand { margin: 0; font-size: var(--font-body); }
  .brand svg { width: var(--space-4); }
  .el-menu { flex-direction: row; --el-menu-item-height: var(--space-5); }
  .el-menu-item { padding: 0 var(--space-1) !important; font-size: var(--font-small); }
  .wave, .fold, .el-menu-item .el-icon { display: none; }
  main { padding: var(--space-3) var(--space-2); }
}
@media (max-width: 440px) {
  .brand span { display: none; }
  nav { padding-inline: var(--space-1); }
  .el-menu { gap: 0; }
}
@media (max-height: 640px) {
  .interview-area { padding-block: var(--space-1); }
}
</style>
