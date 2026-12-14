<script setup>
defineProps({ message: { type: String, required: true } })
defineEmits(['retry'])
</script>

<template>
  <div class="error-block">
    <el-alert :title="message" type="error" show-icon :closable="false" />
    <el-button type="danger" plain @click="$emit('retry')">重试</el-button>
  </div>
</template>

<style scoped>
.error-block {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  overflow-wrap: anywhere;
}
</style>
