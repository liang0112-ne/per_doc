<script setup lang="ts">
/**
 * 后台管理页（F14）。
 *
 * 四个 Tab，对应后端 B13 的四组接口：
 * 1. **文档库** → `/admin/spaces`（列表 + 删除）
 * 2. **用户** → `/admin/users`（列表 + 新建 + 启用/禁用 + 重置密码）
 * 3. **配置** → `/admin/options`（读取 + 保存）
 * 4. **日志** → `/admin/logs`（分页 + 筛选）
 *
 * 另有页头的统计概览（`/admin/stats`）与索引重建按钮（`/admin/search-index/rebuild`）。
 *
 * 准入说明（§6.5.3）：后台权限由后端的「管理员账号白名单」判定，
 * 非管理员访问时后端返回 401 / 403 —— 本页统一展示「没有后台管理权限」
 * 而不是通用错误，避免用户以为是网络问题。
 *
 * 分层：
 * - `useAdmin.ts` —— 取数与状态（不弹提示）；
 * - `useAdminActions.ts` —— 写操作的确认 / 提示 / 级联刷新；
 * - 本页 —— Tab 编排与权限判定。
 */

import { onMounted, ref } from 'vue'

import AdminLogsTab from '@/components/AdminLogsTab.vue'
import AdminOptionsTab from '@/components/AdminOptionsTab.vue'
import AdminPluginsPanel from '@/components/AdminPluginsPanel.vue'
import AdminSpacesTab from '@/components/AdminSpacesTab.vue'
import AdminStatsCards from '@/components/AdminStatsCards.vue'
import AdminUsersTab from '@/components/AdminUsersTab.vue'
import PageHeader from '@/components/PageHeader.vue'
import SiteHeader from '@/components/SiteHeader.vue'
import SpaceEditDialog from '@/components/SpaceEditDialog.vue'
import { useAdmin, type LogFilters } from '@/composables/useAdmin'
import { useAdminActions } from '@/composables/useAdminActions'
import { useAuthStore } from '@/stores/auth'

const authStore = useAuthStore()
const admin = useAdmin()

/** 当前 Tab。 */
type TabName = 'spaces' | 'users' | 'options' | 'logs' | 'plugins'

const activeTab = ref<TabName>('spaces')

/** 是否无权限（后端返回 401 / 403）。 */
const noPermission = ref(false)

/** 用户列表的关键字过滤。 */
const userKeyword = ref('')

/** 文档库列表的关键字过滤。 */
const spaceKeyword = ref('')

/** 编辑文档库对话框是否打开。 */
const spaceEditVisible = ref(false)

/** 待编辑的文档库标识。 */
const editingIdentify = ref('')

/** 日志筛选条件（由日志 Tab 传入）。 */
const logFilters = ref<LogFilters>({})

/** 是否为「无权限」错误（401 / 403）。 */
function isPermissionError(status: number): boolean {
  return status === 401 || status === 403
}

/** 加载统计概览。 */
async function loadStats(): Promise<void> {
  await admin.loadStats()
  if (isPermissionError(admin.errorStatus.value)) {
    noPermission.value = true
  }
}

/** 加载文档库列表。 */
async function loadSpaces(page = 1, keyword?: string): Promise<void> {
  spaceKeyword.value = keyword ?? ''
  await admin.loadSpaces(page, spaceKeyword.value)
  if (isPermissionError(admin.errorStatus.value)) {
    noPermission.value = true
  }
}

/** 加载用户列表。 */
async function loadUsers(page = 1, keyword?: string): Promise<void> {
  userKeyword.value = keyword ?? ''
  await admin.loadUsers(page, userKeyword.value)
  if (isPermissionError(admin.errorStatus.value)) {
    noPermission.value = true
  }
}

/** 加载日志。 */
async function loadLogs(page = 1, filters?: LogFilters): Promise<void> {
  logFilters.value = filters ?? {}
  await admin.loadLogs(page, logFilters.value)
  if (isPermissionError(admin.errorStatus.value)) {
    noPermission.value = true
  }
}

const actions = useAdminActions(
  admin,
  () => loadUsers(admin.userPage.value, userKeyword.value),
  () => loadSpaces(admin.spacePage.value, spaceKeyword.value),
  () => loadStats(),
  () => loadLogs(admin.logPage.value, logFilters.value),
  () => {
    noPermission.value = true
  },
)

/** 切换 Tab 时按需加载数据（首次进入才请求，避免无谓请求）。 */
const loaded = ref<Record<TabName, boolean>>({
  spaces: false,
  users: false,
  options: false,
  logs: false,
  plugins: false,
})

async function onTabChange(name: TabName): Promise<void> {
  if (loaded.value[name]) {
    return
  }
  loaded.value[name] = true
  if (name === 'spaces') {
    await loadSpaces()
  } else if (name === 'users') {
    await loadUsers()
  } else if (name === 'options') {
    await admin.loadOptions()
    if (isPermissionError(admin.errorStatus.value)) {
      noPermission.value = true
    }
  } else if (name === 'plugins') {
    await admin.loadPlugins()
    if (isPermissionError(admin.errorStatus.value)) {
      noPermission.value = true
    }
  } else {
    await loadLogs()
  }
}

onMounted(async () => {
  await loadStats()
  if (!noPermission.value) {
    await loadSpaces()
    loaded.value.spaces = true
  }
})

/** 打开文档库编辑对话框。 */
function onEditSpace(identify: string): void {
  editingIdentify.value = identify
  spaceEditVisible.value = true
}

/** 文档库编辑成功后刷新列表。 */
async function onSpaceSaved(): Promise<void> {
  await loadSpaces(admin.spacePage.value, spaceKeyword.value)
}
</script>

<template>
  <div class="pd-admin">
    <SiteHeader :show-search="false" />

    <div class="pd-container pd-admin-container">
      <PageHeader title="后台管理" description="站点配置、用户与文档库管理、操作日志">
        <template #extra>
          <el-button :loading="admin.busy.value" @click="actions.rebuildIndex">
            重建全文索引
          </el-button>
        </template>
      </PageHeader>

      <el-alert
        v-if="noPermission"
        class="pd-admin-no-permission"
        type="warning"
        :closable="false"
        title="没有后台管理权限"
        description="后台仅对管理员账号白名单开放。若你确实是管理员，请联系站点维护者把你的账号加入白名单。"
        show-icon
      />

      <template v-else>
        <AdminStatsCards :stats="admin.stats.value" :loading="admin.statsLoading.value" />

        <el-tabs v-model="activeTab" class="pd-admin-tabs" @tab-change="onTabChange">
          <el-tab-pane label="文档库" name="spaces">
            <AdminSpacesTab
              :items="admin.spaces.value"
              :total="admin.spaceTotal.value"
              :page="admin.spacePage.value"
              :loading="admin.spacesLoading.value"
              :busy="admin.busy.value"
              @load="loadSpaces"
              @remove="actions.removeSpace"
              @edit="onEditSpace"
            />
          </el-tab-pane>

          <el-tab-pane label="用户" name="users">
            <AdminUsersTab
              :items="admin.users.value"
              :total="admin.userTotal.value"
              :page="admin.userPage.value"
              :loading="admin.usersLoading.value"
              :busy="admin.busy.value"
              :current-user-id="authStore.user?.member_id ?? 0"
              @load="loadUsers"
              @create="actions.createUser"
              @status="actions.setUserStatus"
              @reset-password="actions.resetPassword"
              @set-admin="actions.setAdmin"
              @remove="actions.removeUser"
            />
          </el-tab-pane>

          <el-tab-pane label="配置" name="options">
            <AdminOptionsTab
              :items="admin.options.value"
              :loading="admin.optionsLoading.value"
              :busy="admin.busy.value"
              @save="actions.saveOptions"
            />
          </el-tab-pane>

          <el-tab-pane label="日志" name="logs">
            <AdminLogsTab
              :items="admin.logs.value"
              :total="admin.logTotal.value"
              :page="admin.logPage.value"
              :loading="admin.logsLoading.value"
              :users="admin.users.value"
              @load="loadLogs"
              @cleanup="actions.cleanupLogs"
            />
          </el-tab-pane>

          <el-tab-pane label="插件" name="plugins">
            <AdminPluginsPanel
              :plugins="admin.plugins.value"
              :loading="admin.pluginsLoading.value"
            />
          </el-tab-pane>
        </el-tabs>
      </template>
    </div>

    <SpaceEditDialog
      v-model="spaceEditVisible"
      :identify="editingIdentify"
      @saved="onSpaceSaved"
    />
  </div>
</template>

<style scoped>
.pd-admin {
  min-height: 100vh;
  background: var(--pd-bg);
}

.pd-admin-container {
  padding-top: var(--pd-space-3);
}

.pd-admin-no-permission {
  margin-bottom: 16px;
}

.pd-admin-tabs {
  margin-top: 8px;
}

@media (max-width: 768px) {
  .pd-admin-no-permission {
    margin-bottom: 12px;
  }

  .pd-admin-tabs :deep(.el-tabs__header) {
    margin-bottom: 12px;
  }

  /* 四个 Tab 在窄屏放不下，改为可横向滚动而不是压缩标签文字 */
  .pd-admin-tabs :deep(.el-tabs__nav-wrap) {
    overflow-x: auto;
  }
}
</style>
