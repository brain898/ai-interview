<script setup>
import { useRoute } from 'vue-router'
import EmptyState from './EmptyState.vue'

defineProps({ sessionId: String })
const route = useRoute()
</script>

<template>
  <EmptyState
    :description="`${route.meta.title}暂未开放`"
    :action="sessionId ? '返回面试' : '选择岗位'"
    @action="$router.push(sessionId ? { name: 'interview', params: { sessionId } } : '/')"
  />
</template>
