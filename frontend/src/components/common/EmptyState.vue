<script setup>
defineProps({
  description: { type: String, required: true },
  action: { type: String, required: true },
})
defineEmits(['action'])
</script>

<template>
  <el-empty :description="description" role="status">
    <el-button type="primary" @click="$emit('action')">{{ action }}</el-button>
  </el-empty>
</template>
