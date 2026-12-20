<script setup lang="ts">
defineProps<{ retrying: boolean; reloadRequired?: boolean }>()
defineEmits<{ retry: [] }>()
</script>

<template>
  <section class="route-load-error" aria-labelledby="route-load-error-title">
    <div role="alert">
      <h2 id="route-load-error-title">{{ reloadRequired ? '暂时无法加载此页面' : '暂时无法验证登录状态' }}</h2>
      <p>{{ reloadRequired ? '页面文件没有加载完成。请重新加载后再试。' : '检查网络或等服务恢复后再试。当前会话未退出。' }}</p>
    </div>
    <button class="quiet-button" type="button" :disabled="retrying" @click="$emit('retry')">
      {{ reloadRequired ? '重新加载页面' : retrying ? '正在验证…' : '重试' }}
    </button>
  </section>
</template>

<style scoped>
.route-load-error {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 12px 16px;
  padding: 12px 16px;
  margin-block-end: 16px;
  border: 1px solid var(--el-border-color);
  border-radius: 6px;
  background: var(--el-bg-color);
  color: var(--el-text-color-primary);
}
.route-load-error h2 { margin: 0; font-size: 14px; font-weight: 600; }
.route-load-error p { margin: 4px 0 0; color: var(--el-text-color-regular); }
.route-load-error button { min-block-size: 36px; min-inline-size: 88px; }
</style>
