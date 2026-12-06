<script setup lang="ts">
/**
 * 登录 / 注册页。
 *
 * 契约要点：
 * - 登录成功后 api 层已用响应中的 `csrf_token` 覆盖本地缓存（§6.5.4 陷阱一），
 *   本页不重复处理 Token；
 * - 后端对「账号不存在」与「密码错误」返回同一提示，此处直接展示后端文案，
 *   不自行区分，避免账号枚举；
 * - 是否显示注册入口由 `GET /api/options` 的 `allow_register` 决定。
 *
 * 拆分：登录与注册两套表单已拆到 `LoginForm.vue` / `RegisterForm.vue`，
 * 本组件只保留页面编排与请求发起。
 */

import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'

import { ApiError } from '@/api'
import LoginForm from '@/components/LoginForm.vue'
import RegisterForm from '@/components/RegisterForm.vue'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'

/** 表单模式。 */
type FormMode = 'login' | 'register'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const appStore = useAppStore()

/** 当前模式。 */
const mode = ref<FormMode>('login')

/** 提交中。 */
const submitting = ref(false)

/** 顶部错误提示（如账号或密码错误）。 */
const errorMessage = ref('')

/** 是否允许注册。 */
const allowRegister = computed(() => appStore.allowRegister)

/** 登录表单组件引用（注册成功后回填账号）。 */
const loginFormRef = ref<InstanceType<typeof LoginForm>>()

/** 切换模式时清空错误提示。 */
watch(mode, () => {
  errorMessage.value = ''
})

/**
 * 登录成功后跳转。
 *
 * 优先跳 `redirect` 参数指定的页面（路由守卫带上来的原始地址），
 * 没有则回首页。
 */
async function redirectAfterLogin(): Promise<void> {
  const redirect = route.query.redirect
  if (typeof redirect === 'string' && redirect.startsWith('/') && !redirect.startsWith('//')) {
    await router.replace(redirect)
    return
  }
  await router.replace({ name: 'home' })
}

/** 提交登录。 */
async function onLogin(payload: {
  account: string
  password: string
  remember: boolean
}): Promise<void> {
  submitting.value = true
  errorMessage.value = ''
  try {
    await authStore.login(payload.account, payload.password, payload.remember)
    ElMessage.success('登录成功')
    await redirectAfterLogin()
  } catch (error) {
    errorMessage.value =
      error instanceof ApiError ? error.message : '登录失败，请稍后重试'
  } finally {
    submitting.value = false
  }
}

/** 提交注册。 */
async function onRegister(payload: {
  account: string
  password: string
  passwordConfirm: string
  email: string
  realName: string
}): Promise<void> {
  submitting.value = true
  errorMessage.value = ''
  try {
    await authStore.register({
      account: payload.account,
      password: payload.password,
      password_confirm: payload.passwordConfirm,
      email: payload.email || null,
      real_name: payload.realName,
    })
    ElMessage.success('注册成功，请登录')
    // 注册后不自动登录：把账号填入登录表单，用户直接点登录即可
    loginFormRef.value?.setAccount(payload.account)
    mode.value = 'login'
  } catch (error) {
    errorMessage.value =
      error instanceof ApiError ? error.message : '注册失败，请稍后重试'
  } finally {
    submitting.value = false
  }
}

/**
 * 已登录用户访问本页时直接送回首页。
 *
 * 路由守卫在登录态未恢复时也会放行本页（public），
 * 故这里在恢复完成后补一次重定向。
 */
onMounted(async () => {
  await appStore.loadOptions()
  if (authStore.isLoggedIn) {
    await redirectAfterLogin()
  }
})
</script>

<template>
  <div class="pd-login">
    <div class="pd-login-brand">
      <span class="pd-login-mark">P</span>
      {{ appStore.siteName }}
    </div>

    <div class="pd-login-card">
      <h2 class="pd-login-title">文档管理与录入</h2>
      <p class="pd-login-sub">
        {{ mode === 'login' ? '登录后即可录入与编辑文档' : '创建账号，开始管理你的文档库' }}
      </p>

      <el-alert
        v-if="errorMessage"
        class="pd-login-alert"
        type="error"
        :title="errorMessage"
        :closable="false"
        show-icon
      />

      <LoginForm
        v-if="mode === 'login'"
        ref="loginFormRef"
        :submitting="submitting"
        :switch-visible="allowRegister"
        @submit="onLogin"
        @switch="mode = 'register'"
      />

      <RegisterForm
        v-else
        :submitting="submitting"
        @submit="onRegister"
        @switch="mode = 'login'"
      />
    </div>

    <div class="pd-login-foot">
      {{ appStore.siteName }} · 轻量级文档管理系统
      <router-link v-if="!appStore.requireLogin" :to="{ name: 'home' }">
        ← 返回首页
      </router-link>
    </div>
  </div>
</template>

<style scoped>
.pd-login {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 20px;
  padding: 32px 20px;
  background: var(--pd-bg);
}

.pd-login-brand {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 18px;
  font-weight: 700;
  color: var(--pd-text);
}

.pd-login-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: var(--pd-radius-sm);
  background: var(--pd-primary);
  color: #fff;
  font-size: 18px;
}

.pd-login-card {
  width: 100%;
  max-width: 400px;
  padding: 28px;
  background: var(--pd-bg-card);
  border: 1px solid var(--pd-border);
  border-radius: var(--pd-radius);
  box-shadow: var(--pd-shadow);
}

.pd-login-title {
  margin: 0 0 4px;
  font-size: 20px;
  font-weight: 600;
  color: var(--pd-text);
}

.pd-login-sub {
  margin: 0 0 20px;
  font-size: 13px;
  color: var(--pd-text-secondary);
}

.pd-login-alert {
  margin-bottom: 16px;
}

.pd-login-foot {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12px;
  color: var(--pd-text-muted);
}

/* 窄屏（F16）：卡片贴边，减小留白 */
@media (max-width: 768px) {
  .pd-login {
    padding: 24px 12px;
    gap: 16px;
  }

  .pd-login-card {
    padding: 20px 16px;
  }

  .pd-login-foot {
    flex-direction: column;
    gap: 6px;
    text-align: center;
  }
}
</style>
