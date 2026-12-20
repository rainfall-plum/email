<script setup lang="ts">
import { hasAccessToken } from '../utils/email'

const authenticated = hasAccessToken()
</script>

<template>
  <el-result icon="warning" title="页面不存在" :sub-title="authenticated ? '请检查地址，或返回运行概览。' : '请检查地址，或登录邮箱工作台。'">
    <template #extra>
      <el-button v-if="authenticated" type="primary" @click="$router.push('/dashboard')">返回概览</el-button>
      <el-button v-else type="primary" @click="$router.push('/login')">去登录</el-button>
      <el-button v-if="authenticated" @click="$router.back()">返回上一页</el-button>
    </template>
  </el-result>
</template>
