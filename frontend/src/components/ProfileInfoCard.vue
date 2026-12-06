<script setup lang="ts">
/**
 * 个人资料卡片（F15）。
 *
 * 只读展示当前用户信息 —— 编辑入口在 `ProfileEditCard.vue`。
 * 分成「展示 / 编辑」两个组件的原因：展示区随时反映服务端状态，
 * 编辑区维护本地草稿，两者生命周期不同。
 *
 * 头像优先用后端返回的 `avatar` 地址；没有则回退为昵称 / 账号的文字头像。
 */

import { computed } from 'vue'

import type { MemberOut } from '@/api/types'

interface Props {
  /** 当前用户资料。 */
  profile: MemberOut | null
  /** 加载中。 */
  loading?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
})

const emit = defineEmits<{
  (e: 'retry'): void
}>()

/** 头像文字：取昵称首字，缺省用账号首字。 */
const avatarText = computed(() => {
  const name = props.profile?.real_name || props.profile?.account || ''
  return name.slice(0, 2).toUpperCase() || '—'
})

/** 头像图片地址；为空表示用文字头像。 */
const avatarUrl = computed(() => props.profile?.avatar ?? '')

/** 注册时间（只到日期，秒级精度对用户无意义）。 */
const createDate = computed(() => {
  const raw = props.profile?.create_time
  if (!raw) {
    return '—'
  }
  return String(raw).slice(0, 10)
})

/** 最后登录时间。 */
const lastLogin = computed(() => {
  const raw = props.profile?.last_login_time
  if (!raw) {
    return '—'
  }
  return String(raw).replace('T', ' ').slice(0, 19)
})

/** 账号状态文案。 */
const statusText = computed(() => (props.profile?.status === 1 ? '已禁用' : '正常'))
</script>

<template>
  <section class="pd-card pd-profile-card">
    <div class="pd-card-head">个人资料</div>
    <div class="pd-card-body">
      <div v-if="props.loading" class="pd-profile-skeleton">
        <el-skeleton :rows="4" animated />
      </div>

      <template v-else-if="props.profile">
        <div class="pd-profile-head">
          <div class="pd-profile-avatar">
            <img v-if="avatarUrl" :src="avatarUrl" :alt="props.profile.real_name">
            <span v-else>{{ avatarText }}</span>
          </div>
          <div class="pd-profile-id">
            <div class="pd-profile-name">{{ props.profile.real_name || props.profile.account }}</div>
            <div class="pd-profile-account">@{{ props.profile.account }}</div>
          </div>
          <el-tag :type="props.profile.status === 1 ? 'danger' : 'success'" size="small">
            {{ statusText }}
          </el-tag>
        </div>

        <dl class="pd-profile-fields">
          <div class="pd-profile-field">
            <dt>昵称</dt>
            <dd>{{ props.profile.real_name || '—' }}</dd>
          </div>
          <div class="pd-profile-field">
            <dt>邮箱</dt>
            <dd>{{ props.profile.email || '—' }}</dd>
          </div>
          <div class="pd-profile-field">
            <dt>手机</dt>
            <dd>{{ props.profile.phone || '—' }}</dd>
          </div>
          <div class="pd-profile-field">
            <dt>注册时间</dt>
            <dd>{{ createDate }}</dd>
          </div>
          <div class="pd-profile-field">
            <dt>最后登录</dt>
            <dd>{{ lastLogin }}</dd>
          </div>
        </dl>
      </template>

      <el-result v-else icon="error" title="加载失败" sub-title="无法获取用户信息，请稍后重试">
        <template #extra>
          <el-button type="primary" @click="emit('retry')">重试</el-button>
        </template>
      </el-result>
    </div>
  </section>
</template>

<style scoped>
.pd-profile-card {
  margin-bottom: 18px;
}

.pd-profile-skeleton {
  padding: 4px 0;
}

.pd-profile-head {
  display: flex;
  align-items: center;
  gap: 14px;
  padding-bottom: 16px;
  margin-bottom: 16px;
  border-bottom: 1px solid var(--pd-border-light);
}

.pd-profile-avatar {
  width: 56px;
  height: 56px;
  flex-shrink: 0;
  border-radius: 50%;
  background: var(--pd-primary-light);
  color: var(--pd-primary);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 18px;
  font-weight: 600;
  overflow: hidden;
}

.pd-profile-avatar img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.pd-profile-id {
  flex: 1;
  min-width: 0;
}

.pd-profile-name {
  font-size: 16px;
  font-weight: 600;
  color: var(--pd-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pd-profile-account {
  font-size: 13px;
  color: var(--pd-text-secondary);
}

.pd-profile-fields {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 12px 20px;
  margin: 0;
}
/* 窄屏（F16）：资料字段改为单列 */
@media (max-width: 768px) {
  .pd-profile-fields {
    grid-template-columns: 1fr;
  }
}

.pd-profile-field {
  display: flex;
  gap: 8px;
  align-items: baseline;
  min-width: 0;
}

.pd-profile-field dt {
  flex-shrink: 0;
  width: 68px;
  font-size: 13px;
  color: var(--pd-text-muted);
}

.pd-profile-field dd {
  margin: 0;
  min-width: 0;
  font-size: 13px;
  color: var(--pd-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pd-profile-note {
  margin-top: 18px;
}

</style>
