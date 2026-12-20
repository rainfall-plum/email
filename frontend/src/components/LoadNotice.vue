<script setup lang="ts">
defineProps<{ message: string; busy?: boolean }>()
defineEmits<{ retry: [] }>()
</script>
<template>
  <div class="inline-error" role="alert"><span>{{ message }}</span><button type="button" class="text-action" :disabled="busy" @click="$emit('retry')">重新加载</button></div>
</template>
