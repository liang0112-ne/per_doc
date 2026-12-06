<script setup lang="ts">
/**
 * 后台「用户」Tab 的两个对话框（F14）。
 *
 * 从 `AdminUsersTab.vue` 拆出：两个对话框共约 150 行模板 + 校验规则，
 * 独立后主表组件只负责列表与编排。
 *
 * 对话框状态（是否打开、待重置的用户）由本组件内部持有，
 * 父组件通过 `defineExpose` 暴露的 `openCreate` / `openReset` 打开它们 ——
 * 不把「待重置的用户」当作 prop 传入，避免修改 props 对象。
 *
 * 校验规则与后端 `core/identity.py` 保持一致 —— 前端校验只是提前反馈，
 * 真正的判定在后端。
 */

import { reactive, ref } from 'vue'
import type { FormInstance, FormRules } from 'element-plus'

import type { AdminUserOut } from '@/api/types'

interface Props {
  /** 写操作进行中（提交按钮 loading）。 */
  busy?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  busy: false,
})

const emit = defineEmits<{
  (e: 'create', payload: {
    account: string
    password: string
    email?: string | null
    real_name?: string
  }): void
  (e: 'reset-password', memberId: number, password: string): void
}>()

/** 新建用户对话框是否打开。 */
const createVisible = ref(false)

/** 重置密码对话框是否打开。 */
const resetVisible = ref(false)

/** 待重置密码的用户。 */
const resetTarget = ref<AdminUserOut | null>(null)

/** 新建用户表单。 */
const createForm = reactive({
  account: '',
  password: '',
  email: '',
  realName: '',
})

/** 重置密码表单。 */
const resetForm = reactive({
  password: '',
  confirm: '',
})

/** 表单引用。 */
const createFormRef = ref<FormInstance>()
const resetFormRef = ref<FormInstance>()

/** 新建用户校验规则 —— 与后端 `core/identity.py` 保持一致。 */
const createRules: FormRules = {
  account: [
    { required: true, message: '请输入用户名', trigger: 'blur' },
    {
      pattern: /^[a-zA-Z0-9][a-zA-Z0-9.-]{2,50}$/,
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
  email: [
    {
      pattern: /^[\w.%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$/,
      message: '邮箱格式不正确',
      trigger: 'blur',
    },
  ],
}

/** 重置密码校验规则。 */
const resetRules: FormRules = {
  password: [
    { required: true, message: '请输入新密码', trigger: 'blur' },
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
  confirm: [
    { required: true, message: '请再次输入密码', trigger: 'blur' },
    {
      validator: (_rule, value: string, callback: (error?: Error) => void) => {
        if (value !== resetForm.password) {
          callback(new Error('两次输入的密码不一致'))
          return
        }
        callback()
      },
      trigger: 'blur',
    },
  ],
}

/** 打开新建对话框。 */
function openCreate(): void {
  createForm.account = ''
  createForm.password = ''
  createForm.email = ''
  createForm.realName = ''
  createFormRef.value?.clearValidate()
  createVisible.value = true
}

/** 提交新建。 */
async function submitCreate(): Promise<void> {
  if (!createFormRef.value) {
    return
  }
  const valid = await createFormRef.value.validate().catch(() => false)
  if (!valid) {
    return
  }
  emit('create', {
    account: createForm.account.trim(),
    password: createForm.password,
    email: createForm.email.trim() || null,
    real_name: createForm.realName.trim(),
  })
  createVisible.value = false
}

/** 打开重置密码对话框。 */
function openReset(user: AdminUserOut): void {
  resetTarget.value = user
  resetForm.password = ''
  resetForm.confirm = ''
  resetFormRef.value?.clearValidate()
  resetVisible.value = true
}

/** 提交重置密码。 */
async function submitReset(): Promise<void> {
  if (!resetFormRef.value || !resetTarget.value) {
    return
  }
  const valid = await resetFormRef.value.validate().catch(() => false)
  if (!valid) {
    return
  }
  emit('reset-password', resetTarget.value.member_id, resetForm.password)
  resetVisible.value = false
}

defineExpose({ openCreate, openReset })
</script>

<template>
  <!-- 新建用户 -->
  <el-dialog v-model="createVisible" title="新建用户" width="440px">
    <el-form
      ref="createFormRef"
      :model="createForm"
      :rules="createRules"
      label-position="top"
      @submit.prevent="submitCreate"
    >
      <el-form-item label="用户名" prop="account">
        <el-input v-model="createForm.account" placeholder="字母或数字开头，3~51 位" clearable />
      </el-form-item>
      <el-form-item label="昵称" prop="realName">
        <el-input v-model="createForm.realName" placeholder="选填" clearable />
      </el-form-item>
      <el-form-item label="邮箱" prop="email">
        <el-input v-model="createForm.email" placeholder="选填" clearable />
      </el-form-item>
      <el-form-item label="初始密码" prop="password">
        <el-input
          v-model="createForm.password"
          type="password"
          placeholder="至少 8 位，需同时包含字母和数字"
          show-password
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="createVisible = false">取消</el-button>
      <el-button type="primary" :loading="props.busy" @click="submitCreate">创建</el-button>
    </template>
  </el-dialog>

  <!-- 重置密码 -->
  <el-dialog v-model="resetVisible" title="重置密码" width="440px">
    <el-alert
      v-if="resetTarget"
      class="pd-admin-alert"
      type="warning"
      :closable="false"
      :title="`将重置用户「${resetTarget.account}」的密码`"
    />
    <el-form
      ref="resetFormRef"
      :model="resetForm"
      :rules="resetRules"
      label-position="top"
      @submit.prevent="submitReset"
    >
      <el-form-item label="新密码" prop="password">
        <el-input
          v-model="resetForm.password"
          type="password"
          placeholder="至少 8 位，需同时包含字母和数字"
          show-password
        />
      </el-form-item>
      <el-form-item label="确认密码" prop="confirm">
        <el-input
          v-model="resetForm.confirm"
          type="password"
          placeholder="再次输入新密码"
          show-password
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="resetVisible = false">取消</el-button>
      <el-button type="primary" :loading="props.busy" @click="submitReset">重置</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.pd-admin-alert {
  margin-bottom: 16px;
}
</style>
