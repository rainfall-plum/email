<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'

import { authApi, getApiErrorMessage } from '../api'
import ThemeSwitcher from '../components/ThemeSwitcher.vue'

const router = useRouter()
const loading = ref(false)
const errorText = ref('')
const form = reactive({ username: '', password: '' })

async function submit() {
  if (loading.value) return
  if (!form.username || !form.password) { errorText.value = '请输入用户名和密码'; return }
  errorText.value = ''
  loading.value = true
  try {
    await authApi.login(form.username, form.password)
    ElMessage.success('登录成功')
    router.push('/dashboard')
  } catch (error) {
    errorText.value = getApiErrorMessage(error, '登录服务暂不可用，请检查连接后重试')
  } finally { loading.value = false; form.password = '' }
}
</script>

<template>
  <div class="login-page">
    <div class="login-theme"><ThemeSwitcher /></div>
    <el-card class="login-card">
      <div class="brand login-brand"><img class="brand-mark" src="/mail-mark.svg" alt="" width="22" height="22" />邮件工作台</div><h1>管理员登录</h1>

      <el-form @submit.prevent="submit" label-position="top">
        <el-form-item label="管理员用户名"><el-input v-model="form.username" autocomplete="username" placeholder="输入管理员用户名" /></el-form-item>
        <el-form-item label="密码"><el-input v-model="form.password" type="password" show-password autocomplete="current-password" placeholder="输入密码" /></el-form-item>
        <p v-if="errorText" role="alert" class="form-error">{{ errorText }}</p>
        <el-button type="primary" class="w-full" :loading="loading" native-type="submit">登录后台</el-button>
      </el-form>
    </el-card>
  </div>
</template>
