<script setup lang="ts">
/**
 * 站点顶栏。
 *
 * 含：站点标识、全局搜索框、主题切换、用户菜单（登录态 / 游客态）。
 * 阅读页与编辑页共用同一顶栏，保证站点内导航一致。
 *
 * 搜索框回车后跳转首页并带上关键词（首页负责渲染搜索结果）。
 */

import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'

interface Props {
  /** 是否显示搜索框（后台 / 设置页不需要）。 */
  showSearch?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  showSearch: true,
})

const router = useRouter()
const route = useRoute()
const appStore = useAppStore()
const authStore = useAuthStore()

/** 搜索输入框内容。 */
const keyword = ref('')

/** 窄屏下搜索框折叠为图标（F16）。 */
const searchExpanded = ref(false)

/**
 * 用户菜单项。
 *
 * 「后台管理」入口只对管理员显示 —— 管理员身份由后端按白名单计算
 * 并随 `MemberOut.is_admin` 下发。普通用户看不到这个入口，
 * 避免点了进去撞 403。
 */
const userMenu = computed(() => {
  if (!authStore.isLoggedIn) {
    return [{ key: 'login', label: '登录' }]
  }
  const items = [{ key: 'profile', label: '个人设置' }]
  if (authStore.user?.is_admin) {
    items.push({ key: 'admin', label: '后台管理' })
  }
  items.push({ key: 'logout', label: '退出登录' })
  return items
})

/** 头像文字：取昵称首字，缺省用账号首字。 */
const avatarText = computed(() => {
  const name = authStore.user?.real_name || authStore.user?.account || ''
  return name.slice(0, 2).toUpperCase() || '—'
})

/** 触发搜索。 */
function onSearch(): void {
  const q = keyword.value.trim()
  if (!q) {
    return
  }
  searchExpanded.value = false
  void router.push({ name: 'home', query: { q } })
}

/** 窄屏下展开搜索框。 */
function onToggleSearch(): void {
  searchExpanded.value = !searchExpanded.value
}

/** 处理用户菜单点击。 */
async function onUserCommand(command: string): Promise<void> {
  if (command === 'login') {
    void router.push({ name: 'login' })
    return
  }
  if (command === 'profile') {
    void router.push({ name: 'profile' })
    return
  }
  if (command === 'admin') {
    void router.push({ name: 'admin' })
    return
  }
  if (command === 'logout') {
    await authStore.logout()
    const redirect = route.fullPath
    void router.push({
      name: 'login',
      query: redirect === '/' || redirect.startsWith('/login') ? {} : { redirect },
    })
  }
}
</script>

<template>
  <header class="pd-header">
    <router-link class="pd-header-logo" :to="{ name: 'home' }">
      <span class="pd-header-mark">P</span>
      {{ appStore.siteName }}
    </router-link>

    <div class="pd-header-spacer" />

    <router-link class="pd-header-agent" :to="{ name: 'agent' }">
      <el-icon><ChatDotRound /></el-icon>
      <span>智能体</span>
    </router-link>

    <div v-if="props.showSearch" class="pd-header-search" :class="{ 'is-expanded': searchExpanded }">
      <el-input
        v-model="keyword"
        class="pd-header-search-input"
        placeholder="搜索文档内容…"
        clearable
        @keyup.enter="onSearch"
      >
        <template #prefix>
          <el-icon><Search /></el-icon>
        </template>
      </el-input>
    </div>

    <el-tooltip v-if="props.showSearch" content="搜索" placement="bottom">
      <el-button
        class="pd-header-search-toggle"
        text
        circle
        @click="onToggleSearch"
      >
        <el-icon><Search /></el-icon>
      </el-button>
    </el-tooltip>

    <el-tooltip :content="appStore.theme === 'dark' ? '切换到亮色' : '切换到暗色'">
      <el-button text circle @click="appStore.toggleTheme()">
        <el-icon><Moon v-if="appStore.theme === 'dark'" /><Sunny v-else /></el-icon>
      </el-button>
    </el-tooltip>

    <el-dropdown trigger="click" @command="onUserCommand">
      <span class="pd-header-avatar">{{ avatarText }}</span>
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item v-for="item in userMenu" :key="item.key" :command="item.key">
            {{ item.label }}
          </el-dropdown-item>
        </el-dropdown-menu>
      </template>
    </el-dropdown>
  </header>
</template>

<style scoped>
.pd-header {
  display: flex;
  align-items: center;
  gap: 12px;
  height: var(--pd-header-height);
  padding: 0 20px;
  background: var(--pd-bg-card);
  border-bottom: 1px solid var(--pd-border);
  position: sticky;
  top: 0;
  z-index: 100;
}

.pd-header-logo {
  display: flex;
  align-items: center;
  gap: 8px;
  font-weight: 700;
  font-size: 16px;
  color: var(--pd-text);
}

.pd-header-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: var(--pd-radius-sm);
  background: var(--pd-primary);
  color: #fff;
  font-size: 15px;
}

.pd-header-spacer {
  flex: 1;
}

.pd-header-agent {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 10px;
  border-radius: var(--pd-radius-sm);
  color: var(--pd-text-secondary);
  font-size: 13px;
  text-decoration: none;
  transition: background-color 0.15s, color 0.15s;
}

.pd-header-agent:hover {
  background: var(--pd-primary-light);
  color: var(--pd-primary);
}

.pd-header-search {
  width: 280px;
}

/*
 * 窄屏：搜索框折叠为图标（F16）。
 *
 * 默认隐藏输入框，只留放大镜按钮；点开后输入框铺满一行，
 * 再次点击或回车搜索后收起 —— 顶栏在 375px 宽下没有同时
 * 容纳 logo、搜索框、主题按钮与头像的空间。
 */
.pd-header-search-toggle {
  display: none;
}

@media (max-width: 768px) {
  .pd-header {
    padding: 0 12px;
    gap: 8px;
  }

  .pd-header-search {
    position: absolute;
    left: 0;
    right: 0;
    top: 0;
    width: 100%;
    padding: 0 12px;
    height: var(--pd-header-height);
    display: none;
    align-items: center;
    background: var(--pd-bg-card);
    border-bottom: 1px solid var(--pd-border);
    z-index: 1;
  }

  .pd-header-search.is-expanded {
    display: flex;
  }

  .pd-header-search-input {
    width: 100%;
  }

  .pd-header-search-toggle {
    display: inline-flex;
  }
}

.pd-header-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: var(--pd-primary-light);
  color: var(--pd-primary);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  user-select: none;
}
</style>