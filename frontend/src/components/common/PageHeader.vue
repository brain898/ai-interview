<script setup>
defineProps({ title: { type: String, required: true } })
</script>

<template>
  <header class="page-header">
    <h1>{{ title }}</h1>
    <slot />
  </header>
</template>

<style scoped>
.page-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}
h1 { margin: 0; font-size: var(--font-title); }
</style>
