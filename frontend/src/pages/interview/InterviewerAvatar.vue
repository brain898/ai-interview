<script setup>
// 面试官圆形头像（叶文哲）。倾听段一直循环，面试官说话时把说话段叠在上面淡入。
// 视频是 AI 生成的 480×480 循环片段，生成和裁剪过程见 docs/测试记录/2026-12-14-面试官头像.md。
// 两位面试官按会话 ID 固定挑一位：同一场刷新后不变，不同场之间近似随机，不需要后端存。
import { computed, ref, watch } from 'vue'
import aListen from './interviewer/a-listen.mp4'
import aTalk from './interviewer/a-talk.mp4'
import aPoster from './interviewer/a-poster.jpg'
import bListen from './interviewer/b-listen.mp4'
import bTalk from './interviewer/b-talk.mp4'
import bPoster from './interviewer/b-poster.jpg'

const props = defineProps({
  sessionId: { type: String, required: true },
  speaking: Boolean,
  finished: Boolean,
})

const interviewers = [
  { listen: aListen, talk: aTalk, poster: aPoster },
  { listen: bListen, talk: bTalk, poster: bPoster },
]

const chosen = computed(() => {
  let hash = 0
  for (const ch of props.sessionId) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0
  return interviewers[hash % interviewers.length]
})

const talking = computed(() => props.speaking && !props.finished)
const label = computed(() => (props.finished ? '已结束' : talking.value ? '提问中' : '倾听中'))

// 系统设置了「减少动态效果」时不自动播放，只显示静止的首帧
const still = typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
const talkVideo = ref(null)

watch([talking, talkVideo], ([active, video]) => {
  if (!video) return
  if (!active || still) {
    video.pause()
    return
  }
  video.currentTime = 0
  video.play().catch(() => {})
}, { flush: 'post' })
</script>

<template>
  <div class="stage">
    <div :class="['avatar', { speaking: talking }]" role="img" :aria-label="'AI 面试官，' + label">
      <video :key="chosen.listen" :src="chosen.listen" :poster="chosen.poster"
             :autoplay="!still" muted loop playsinline preload="auto" aria-hidden="true" />
      <video :key="chosen.talk" ref="talkVideo" :src="chosen.talk" :class="['talk', { on: talking && !still }]"
             muted loop playsinline preload="auto" aria-hidden="true" />
    </div>
    <span :class="['tag', { speaking: talking }]" aria-hidden="true">{{ label }}</span>
  </div>
</template>

<style scoped>
.stage {
  flex: none;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-1);
}
.avatar {
  position: relative;
  width: 128px;
  height: 128px;
  border-radius: 50%;
  overflow: hidden;
  background: var(--line);
  box-shadow: 0 0 0 4px var(--paper), var(--shadow);
  transition: box-shadow 0.2s;
}
.avatar.speaking { box-shadow: 0 0 0 4px var(--primary), var(--shadow-active); }
video {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.talk { opacity: 0; transition: opacity 0.2s; }
.talk.on { opacity: 1; }
.tag {
  font-size: var(--font-small);
  padding: 0 var(--space-1);
  border-radius: 999px;
  color: var(--muted);
  background: var(--paper);
  border: 1px solid var(--line);
}
.tag.speaking { color: var(--primary); background: var(--tint); border-color: var(--el-color-primary-light-7); }
@media (max-height: 760px) {
  .avatar { width: 84px; height: 84px; }
}
@media (max-width: 640px) {
  .avatar { width: 72px; height: 72px; }
  .stage { gap: 4px; }
}
</style>
