<script setup lang="ts">
/**
 * 个人设置页（F15）。
 *
 * 三块内容：
 * 1. **个人资料** —— 只读展示（`ProfileInfoCard`）；
 * 2. **编辑资料** —— 昵称 / 邮箱 / 手机 + 头像上传（`ProfileEditCard`）；
 * 3. **修改密码** —— 对应 `PUT /auth/password`。
 *
 * 分层：
 * - `useProfile.ts` —— 取数与写接口 + 状态维护；
 * - 本页 —— 编排与交互决策（成功提示、表单重置）。
 *
 * 路由 `/profile` 需登录（`meta.requiresAuth`），
 * 但仍要处理「会话中途失效」的情况 —— 此时 `GET /auth/me` 返回 401，
 * 由 http 层统一跳登录页。
 */

import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'

import PageHeader from '@/components/PageHeader.vue'
import ProfileEditCard from '@/components/ProfileEditCard.vue'
import ProfileInfoCard from '@/components/ProfileInfoCard.vue'
import ProfilePasswordCard from '@/components/ProfilePasswordCard.vue'
import SiteHeader from '@/components/SiteHeader.vue'
import { useProfile } from '@/composables/useProfile'

const profile = useProfile()

/** 密码表单组件引用，用于成功后重置。 */
const passwordCard = ref<InstanceType<typeof ProfilePasswordCard>>()

/** 修改密码。 */
async function onChangePassword(payload: {
  old_password: string
  new_password: string
  new_password_confirm: string
}): Promise<void> {
  const ok = await profile.changePassword(payload)
  if (!ok) {
    return
  }
  ElMessage.success('密码已修改')
  passwordCard.value?.reset()
}

/** 保存个人资料。 */
async function onUpdateProfile(payload: {
  real_name: string
  email: string
  phone: string
}): Promise<void> {
  const ok = await profile.updateProfile(payload)
  if (!ok) {
    return
  }
  ElMessage.success('资料已保存')
}

/** 上传头像。 */
async function onUploadAvatar(file: File): Promise<void> {
  const ok = await profile.uploadAvatar(file)
  if (!ok) {
    return
  }
  ElMessage.success('头像已更新')
}

onMounted(async () => {
  await profile.loadProfile()
})
</script>

<template>
  <div class="pd-profile">
    <SiteHeader :show-search="false" />

    <div class="pd-container pd-profile-container">
      <PageHeader title="个人设置" description="查看账号资料，修改昵称、头像与登录密码" />

      <ProfileInfoCard
        :profile="profile.profile.value"
        :loading="profile.loading.value"
        @retry="profile.loadProfile()"
      />

      <ProfileEditCard
        :profile="profile.profile.value"
        :busy="profile.busy.value"
        :error="profile.profileError.value"
        :avatar-error="profile.avatarError.value"
        @submit="onUpdateProfile"
        @avatar="onUploadAvatar"
      />

      <ProfilePasswordCard
        ref="passwordCard"
        :busy="profile.busy.value"
        :error="profile.passwordError.value"
        @submit="onChangePassword"
      />
    </div>
  </div>
</template>

<style scoped>
.pd-profile {
  min-height: 100vh;
  background: var(--pd-bg);
}

.pd-profile-container {
  max-width: 680px;
  padding-top: var(--pd-space-3);
}
</style>
