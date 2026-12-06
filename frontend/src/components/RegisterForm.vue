<script setup lang="ts">
/**
 * 注册表单卡片（登录页的子组件）。
 *
 * 拆分原因同 `LoginForm.vue` —— LoginView 同时承载两套表单会超 300 行。
 *
 * 职责边界：
 * - 只做表单渲染与前端校验；
 * - 提交由父组件发起（`submit` 事件只带表单值）；
 * - `passwordConfirm` 的校验器闭包捕获本组件内的表单状态，
 *   故校验规则在组件内创建，不需要提到外部工具文件。
 */

import { reactive, ref } from 'vue'
import type { FormInstance, FormRules } from 'element-plus'

import { ACCOUNT_PATTERN, EMAIL_PATTERN } from '@/utils/login-rules'

interface Props {
  /** 提交中。 */
  submitting?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  submitting: false,
})

const emit = defineEmits<{
  /** 提交注册。 */
  (e: 'submit', payload: {
    account: string
    password: string
    passwordConfirm: string
    email: string
    realName: string
  }): void
  /** 切换到登录模式。 */
  (e: 'switch'): void
}>()

/** 注册表单。 */
const form = reactive({
  account: '',
  password: '',
  passwordConfirm: '',
  email: '',
  realName: '',
})

/** 表单引用。 */
const formRef = ref<FormInstance>()

/** 注册表单校验规则 —— 与后端 `core/identity.py` 的规则保持一致。 */
const rules: FormRules = {
  account: [
    { required: true, message: '请输入用户名', trigger: 'blur' },
    {
      pattern: ACCOUNT_PATTERN,
      message: '用户名以字母或数字开头，长度 3~51 位',
      trigger: 'blur',
    },
  ],
  password: [
    { required: true, message: '请输入密码', trigger: 'blur' },
    { min: 8, max: 64, message: '密码长度需在 8~64 位之间', trigger: 'blur' },
    {
      validator: (_rule, value: string, callback: (error?: Error) => void) => {
        if (!/[a-zA-Z]/.test(value) || !/\d/.test(value)) {
          callback(new Error('密码必须同时包含字母和数字'))
          return
        }
        callback()
      },
      trigger: 'blur',
    },
  ],
  passwordConfirm: [
    { required: true, message: '请再次输入密码', trigger: 'blur' },
    {
        validator: (_rule, value: string, callback: (error?: Error) => void) => {
        if (value !== form.password) {
          callback(new Error('两次输入的密码不一致'))
          return
        }
        callback()
      },
      trigger: 'blur',
    },
  ],
  email: [
    {
      pattern: EMAIL_PATTERN,
      message: '邮箱格式不正确',
      trigger: 'blur',
    },
  ],
}

/** 校验并上报。 */
async function onSubmit(): Promise<void> {
  if (!formRef.value) {
    return
  }
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) {
    return
  }
  emit('submit', {
    account: form.account.trim(),
    password: form.password,
    passwordConfirm: form.passwordConfirm,
    email: form.email.trim(),
    realName: form.realName.trim(),
  })
}

defineExpose({})
</script>

<template>
  <el-form
    ref="formRef"
    :model="form"
    :rules="rules"
    label-position="top"
    size="large"
    @submit.prevent="onSubmit"
  >
    <el-form-item label="用户名" prop="account">
      <el-input
        v-model="form.account"
        placeholder="字母或数字开头，3~51 位"
        autocomplete="username"
        clearable
      />
    </el-form-item>

    <el-form-item label="昵称" prop="realName">
      <el-input v-model="form.realName" placeholder="选填" clearable />
    </el-form-item>

    <el-form-item label="邮箱" prop="email">
      <el-input
        v-model="form.email"
        placeholder="选填"
        autocomplete="email"
        clearable
      />
    </el-form-item>

    <el-form-item label="密码" prop="password">
      <el-input
        v-model="form.password"
        type="password"
        placeholder="至少 8 位，需同时包含字母和数字"
        autocomplete="new-password"
        show-password
      />
    </el-form-item>

    <el-form-item label="确认密码" prop="passwordConfirm">
      <el-input
        v-model="form.passwordConfirm"
        type="password"
        placeholder="再次输入新密码"
        autocomplete="new-password"
        show-password
        @keyup.enter="onSubmit"
      />
    </el-form-item>

    <el-button
      class="pd-login-submit"
      type="primary"
      size="large"
      :loading="props.submitting"
      @click="onSubmit"
    >
      注册
    </el-button>
  </el-form>

  <div class="pd-login-switch">
    已有账号？
    <el-button link type="primary" @click="emit('switch')">去登录</el-button>
  </div>
</template>

<style scoped>
.pd-login-submit {
  width: 100%;
}

.pd-login-switch {
  margin-top: 16px;
  text-align: center;
  font-size: 13px;
  color: var(--pd-text-secondary);
}
</style>
