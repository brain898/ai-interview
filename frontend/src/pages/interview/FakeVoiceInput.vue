<script setup>
// 假的录音组件：杨智瑜的 VoiceInput 做好之前顶上。
// 属性和事件跟 docs/前端规范.md 里的约定一致，换成真组件时面试页只改 import 那一行。
import { ref } from 'vue'

defineProps({ disabled: Boolean })
const emit = defineEmits(['result', 'error'])

// 内容同 docs/接口样例/asr_result.json
const SAMPLE = {
  text: 'JVM 内存分成堆和虚拟机站，堆放对象实例，站里是站帧，然后就是方法区，应该是这样。',
  duration_sec: 14.6,
  provider: 'qwen-asr',
  latency_ms: 930,
}

const busy = ref(false)

function record() {
  busy.value = true
  setTimeout(() => {
    busy.value = false
    emit('result', { ...SAMPLE })
  }, 600)
}
</script>

<template>
  <el-button :disabled="disabled" :loading="busy" @click="record">录音</el-button>
</template>
