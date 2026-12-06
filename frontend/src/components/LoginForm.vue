<script setup lang="ts">
/**
 * 登录表单卡片（登录页的子组件）。
 *
 * 拆分原因：LoginView 同时承载「登录 + 注册」两套表单，
 * 合计超过 300 行（前端规则 §13），故按表单拆成两个组件。
 *
 * 职责边界：
 * - 只做表单渲染与前端校验；
 * - 提交由父组件发起（`submit` 事件只带表单值，不含任何请求逻辑）；
 * - 记住我开关同样通过事件上报，状态仍归父组件。
 */

import { reactive, ref } from 'vue'
import type { FormInstance, FormRules } from 'element-plus'

import { ACCOUNT_PATTERN } from '@/utils/login-rules'

interface Props {
  /** 提交中（禁用按钮与回车触发）。 */
  submitting?: boolean
  /** 是否显示「切换到注册」入口（后端 allow_register 关闭时隐藏）。 */
  switchVisible?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  submitting: false,
  switchVisible: true,
})

const emit = defineEmits<{
  /** 提交登录（账号、密码、是否记住）。 */
  (e: 'submit', payload: { account: string; password: string; remember: boolean }): void
  /** 切换到注册模式。 */
  (e: 'switch'): void
}>()

/** 登录表单。 */
const form = reactive({
  account: '',
  password: '',
  remember: true,
})

/** 表单引用。 */
const formRef = ref<FormInstance>()

/** 登录表单校验规则 —— 与后端 `core/identity.py` 的规则保持一致。 */
const rules: FormRules = {
  account: [
    { required: true, message: '请输入用户名', trigger: 'blur' },
    {
      pattern: ACCOUNT_PATTERN,
      message: '用户名以字母或数字开头，长度 3~51 位',
      trigger: 'blur',
    },
  ],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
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
    remember: form.remember,
  })
}

/** 重置表单。 */
function reset(): void {
  formRef.value?.resetFields()
}

/** 供父组件预填账号（注册成功后回填）。 */
function setAccount(account: string): void {
  form.account = account
  form.password = ''
}

defineExpose({ reset, setAccount })
</script>

<template>
  <div class="pd-login-form">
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
          placeholder="请输入用户名"
          autocomplete="username"
          clearable
        />
      </el-form-item>

      <el-form-item label="密码" prop="password">
        <el-input
          v-model="form.password"
          type="password"
          placeholder="请输入密码"
          autocomplete="current-password"
          show-password
          @keyup.enter="onSubmit"
        />
      </el-form-item>

      <div class="pd-login-row">
        <el-checkbox v-model="form.remember">记住我</el-checkbox>
      </div>

      <el-button
        class="pd-login-submit"
        type="primary"
        size="large"
        :loading="props.submitting"
        @click="onSubmit"
      >
        登录
      </el-button>
    </el-form>

    <div v-if="props.switchVisible" class="pd-login-switch">
      还没有账号？
      <el-button link type="primary" @click="emit('switch')">立即注册</el-button>
    </div>
  </div>
</template>

<style scoped>
.pd-login-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}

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
