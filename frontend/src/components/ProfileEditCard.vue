<script setup lang="ts">
/**
 * 个人资料编辑表单（F15）。
 *
 * 对应后端两个接口：
 * - `PUT /auth/profile` —— 更新昵称 / 邮箱 / 手机；
 * - `POST /auth/avatar` —— 上传头像。
 *
 * 为什么与 `ProfileInfoCard` 分开：
 * 资料卡是**展示**（读），这里是**编辑**（写）。两者生命周期不同 ——
 * 展示区随时反映服务端状态，编辑区则维护一份本地草稿，
 * 只有用户点「保存」才提交。混在一起会让「未保存的改动」和
 * 「已保存的值」难以区分。
 *
 * 组件不直接调 api —— 提交结果经 emit 交给父组件，
 * 由父组件调 `useProfile` 后回传错误信息。
 */

import { computed, reactive, ref, watch } from 'vue'
import type { FormInstance, FormRules } from 'element-plus'

import { AVATAR_EXTENSIONS, AVATAR_MAX_SIZE } from '@/composables/useProfile'
import type { MemberOut } from '@/api/types'

interface Props {
  /** 当前用户资料；null 表示尚未取到。 */
  profile: MemberOut | null
  /** 提交中。 */
  busy?: boolean
  /** 服务端返回的资料错误信息。 */
  error?: string
  /** 服务端返回的头像错误信息。 */
  avatarError?: string
}

const props = withDefaults(defineProps<Props>(), {
  busy: false,
  error: '',
  avatarError: '',
})

const emit = defineEmits<{
  (e: 'submit', payload: {
    real_name: string
    email: string
    phone: string
  }): void
  (e: 'avatar', file: File): void
}>()

/** 表单模型（本地草稿）。 */
const form = reactive({
  realName: '',
  email: '',
  phone: '',
})

const formRef = ref<FormInstance>()

/** 头像文件选择框。 */
const fileInput = ref<HTMLInputElement>()

/** 资料变化时同步到草稿（服务端是权威源）。 */
watch(
  () => props.profile,
  (value) => {
    if (!value) {
      return
    }
    form.realName = value.real_name || ''
    form.email = value.email || ''
    form.phone = value.phone || ''
  },
  { immediate: true },
)

/** 头像文字：取昵称首字，缺省用账号首字。 */
const avatarText = computed(() => {
  const name = props.profile?.real_name || props.profile?.account || ''
  return name.slice(0, 2).toUpperCase() || '—'
})

/** 头像图片地址；为空表示用文字头像。 */
const avatarUrl = computed(() => props.profile?.avatar ?? '')

/** 校验规则。邮箱可留空（留空表示清空）。 */
const rules: FormRules = {
  realName: [{ max: 255, message: '昵称最多 255 个字符', trigger: 'blur' }],
  email: [
    {
      validator: (_rule, value: string, callback: (error?: Error) => void) => {
        if (value && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) {
          callback(new Error('邮箱格式不正确'))
          return
        }
        callback()
      },
      trigger: 'blur',
    },
  ],
  phone: [
    {
      validator: (_rule, value: string, callback: (error?: Error) => void) => {
        if (value && !/^[0-9+\-()\s]+$/.test(value)) {
          callback(new Error('手机号只能包含数字与 + - ( ) 空格'))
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
    real_name: form.realName.trim(),
    email: form.email.trim(),
    phone: form.phone.trim(),
  })
}

/** 打开文件选择框。 */
function pickAvatar(): void {
  fileInput.value?.click()
}

/** 选择文件后交给父组件上传。 */
function onFileChange(event: Event): void {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (file) {
    emit('avatar', file)
  }
  // 清空以便再次选择同一文件也能触发 change
  input.value = ''
}

/** 头像可接受的后缀（用于 accept 属性）。 */
const acceptAttr = computed(() => AVATAR_EXTENSIONS.map((item) => `.${item}`).join(','))
</script>

<template>
  <section class="pd-card">
    <div class="pd-card-head">编辑资料</div>
    <div class="pd-card-body">
      <el-alert
        v-if="props.error"
        class="pd-profile-alert"
        type="error"
        :title="props.error"
        :closable="false"
        show-icon
      />

      <div class="pd-profile-avatar-row">
        <div class="pd-profile-avatar">
          <img v-if="avatarUrl" :src="avatarUrl" :alt="props.profile?.real_name || ''">
          <span v-else>{{ avatarText }}</span>
        </div>
        <div class="pd-profile-avatar-actions">
          <el-button size="small" :loading="props.busy" @click="pickAvatar">
            {{ avatarUrl ? '更换头像' : '上传头像' }}
          </el-button>
          <div class="pd-profile-hint">
            支持 {{ AVATAR_EXTENSIONS.join('、') }}，不超过
            {{ AVATAR_MAX_SIZE / 1024 / 1024 }}MB
          </div>
          <div v-if="props.avatarError" class="pd-profile-hint pd-profile-hint-error">
            {{ props.avatarError }}
          </div>
        </div>
        <input
          ref="fileInput"
          type="file"
          class="pd-profile-file"
          :accept="acceptAttr"
          @change="onFileChange"
        >
      </div>

      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-position="top"
        @submit.prevent="onSubmit"
      >
        <el-form-item label="昵称" prop="realName">
          <el-input v-model="form.realName" placeholder="显示在文档与评论中的名字" />
        </el-form-item>

        <el-form-item label="邮箱" prop="email">
          <el-input v-model="form.email" placeholder="选填，用于找回账号" />
        </el-form-item>

        <el-form-item label="手机" prop="phone">
          <el-input v-model="form.phone" placeholder="选填" />
        </el-form-item>

        <el-button type="primary" :loading="props.busy" @click="onSubmit">保存资料</el-button>
      </el-form>
    </div>
  </section>
</template>

<style scoped>
.pd-profile-alert {
  margin-bottom: 16px;
}

.pd-profile-avatar-row {
  display: flex;
  align-items: center;
  gap: 16px;
  padding-bottom: 18px;
  margin-bottom: 4px;
  border-bottom: 1px solid var(--pd-border-light);
}

.pd-profile-avatar {
  width: 64px;
  height: 64px;
  flex-shrink: 0;
  border-radius: 50%;
  background: var(--pd-primary-light);
  color: var(--pd-primary);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 20px;
  font-weight: 600;
  overflow: hidden;
}

.pd-profile-avatar img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.pd-profile-avatar-actions {
  display: flex;
  flex-direction: column;
  gap: 6px;
  align-items: flex-start;
}

.pd-profile-file {
  display: none;
}

.pd-profile-hint {
  font-size: 12px;
  line-height: 1.4;
  color: var(--pd-text-muted);
}

.pd-profile-hint-error {
  color: var(--pd-danger);
}

/* 窄屏（F16）：头像与按钮改为纵向排列 */
@media (max-width: 480px) {
  .pd-profile-avatar-row {
    flex-direction: column;
    align-items: flex-start;
  }
}
</style>
