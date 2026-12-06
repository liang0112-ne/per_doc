<script setup lang="ts">
/**
 * 修改密码表单（F15）。
 *
 * 对应后端 `PUT /auth/password`（B4）。
 *
 * 校验规则与后端 `core/identity.py` 保持一致：
 * 长度 8~64、至少一个字母与一个数字、新密码两次一致、不能与原密码相同。
 * 前端校验只为提前反馈，真正的判定在后端。
 *
 * 组件不直接调 api —— 提交结果经 emit 交给父组件，
 * 由父组件调 `useProfile.changePassword` 后回传错误信息。
 */

import { computed, reactive, ref } from 'vue'
import type { FormInstance, FormRules } from 'element-plus'

import { PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH } from '@/composables/useProfile'

interface Props {
  /** 提交中。 */
  busy?: boolean
  /** 服务端返回的错误信息（用于展示后端文案，如「原密码错误」）。 */
  error?: string
}

const props = withDefaults(defineProps<Props>(), {
  busy: false,
  error: '',
})

const emit = defineEmits<{
  (e: 'submit', payload: {
    old_password: string
    new_password: string
    new_password_confirm: string
  }): void
}>()

/** 表单模型。 */
const form = reactive({
  oldPassword: '',
  newPassword: '',
  confirmPassword: '',
})

const formRef = ref<FormInstance>()

/** 密码强度提示。 */
const strengthHint = computed(() => {
  const value = form.newPassword
  if (!value) {
    return ''
  }
  const missing: string[] = []
  if (value.length < PASSWORD_MIN_LENGTH) {
    missing.push(`至少 ${PASSWORD_MIN_LENGTH} 位`)
  }
  if (!/[a-zA-Z]/.test(value)) {
    missing.push('包含字母')
  }
  if (!/\d/.test(value)) {
    missing.push('包含数字')
  }
  return missing.length > 0 ? `还需${missing.join('、')}` : '强度合格'
})

/** 校验规则。 */
const rules: FormRules = {
  oldPassword: [{ required: true, message: '请输入当前密码', trigger: 'blur' }],
  newPassword: [
    { required: true, message: '请输入新密码', trigger: 'blur' },
    {
      min: PASSWORD_MIN_LENGTH,
      max: PASSWORD_MAX_LENGTH,
      message: `密码长度需在 ${PASSWORD_MIN_LENGTH}~${PASSWORD_MAX_LENGTH} 位之间`,
      trigger: 'blur',
    },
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
  confirmPassword: [
    { required: true, message: '请再次输入新密码', trigger: 'blur' },
    {
      validator: (_rule, value: string, callback: (error?: Error) => void) => {
        if (value !== form.newPassword) {
          callback(new Error('两次输入的新密码不一致'))
          return
        }
        callback()
      },
      trigger: 'blur',
    },
  ],
}

/** 提交。 */
async function onSubmit(): Promise<void> {
  if (!formRef.value) {
    return
  }
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) {
    return
  }
  emit('submit', {
    old_password: form.oldPassword,
    new_password: form.newPassword,
    new_password_confirm: form.confirmPassword,
  })
}

/** 重置表单（修改成功后调用）。 */
function reset(): void {
  form.oldPassword = ''
  form.newPassword = ''
  form.confirmPassword = ''
  formRef.value?.clearValidate()
}

defineExpose({ reset })
</script>

<template>
  <section class="pd-card">
    <div class="pd-card-head">修改密码</div>
    <div class="pd-card-body">
      <el-alert
        v-if="props.error"
        class="pd-profile-error"
        type="error"
        :title="props.error"
        :closable="false"
        show-icon
      />

      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-position="top"
        @submit.prevent="onSubmit"
      >
        <el-form-item label="当前密码" prop="oldPassword">
          <el-input
            v-model="form.oldPassword"
            type="password"
            placeholder="请输入当前密码"
            autocomplete="current-password"
            show-password
          />
        </el-form-item>

        <el-form-item label="新密码" prop="newPassword">
          <el-input
            v-model="form.newPassword"
            type="password"
            :placeholder="`至少 ${PASSWORD_MIN_LENGTH} 位，需同时包含字母和数字`"
            autocomplete="new-password"
            show-password
          />
          <div v-if="strengthHint" class="pd-profile-hint">{{ strengthHint }}</div>
        </el-form-item>

        <el-form-item label="确认新密码" prop="confirmPassword">
          <el-input
            v-model="form.confirmPassword"
            type="password"
            placeholder="再次输入新密码"
            autocomplete="new-password"
            show-password
            @keyup.enter="onSubmit"
          />
        </el-form-item>

        <el-button type="primary" :loading="props.busy" @click="onSubmit">修改密码</el-button>
      </el-form>
    </div>
  </section>
</template>

<style scoped>
.pd-profile-error {
  margin-bottom: 16px;
}

.pd-profile-hint {
  margin-top: 4px;
  font-size: 12px;
  line-height: 1.4;
  color: var(--pd-text-muted);
}
</style>
