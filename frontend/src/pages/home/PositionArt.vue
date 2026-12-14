<script setup>
import { SuitcaseLine } from '@element-plus/icons-vue'
import server from './server.svg'
import browser from './browser.svg'

defineProps({ name: { type: String, required: true } })
</script>

<template>
  <span class="art" aria-hidden="true">
    <img v-if="name.includes('后端')" :src="server" alt="" />
    <img v-else-if="name.includes('前端')" :src="browser" alt="" />
    <el-icon v-else size="80"><SuitcaseLine /></el-icon>
  </span>
</template>

<style scoped>
.art {
  position: relative;
  height: 208px;
  width: 100%;
  display: grid;
  place-items: center;
  color: var(--primary);
  isolation: isolate;
}
.art::before {
  content: '';
  position: absolute;
  inset: 0;
  z-index: -1;
  background: radial-gradient(var(--el-color-primary-light-7) 1px, transparent 1px)
              center / var(--space-2) var(--space-2);
  mask-image: radial-gradient(ellipse, var(--ink), transparent 74%);
}
img {
  width: min(100%, 320px);
  display: block;
  transition: transform .25s ease;
}
@media (hover: hover) and (prefers-reduced-motion: no-preference) {
  .position:hover img { transform: translateY(calc(-1 * var(--space-1))); }
}
@media (max-width: 640px) {
  .art { grid-row: span 2; height: auto; }
}
</style>
