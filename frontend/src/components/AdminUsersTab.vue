<script setup lang="ts">
/**
 * 后台「用户」Tab（F14）。
 *
 * 消费后端 `GET /admin/users`、`POST /admin/users`、
 * `PUT /admin/users/{id}/status`、`POST /admin/users/{id}/password/reset`、
 * `PUT /admin/users/{id}/admin`、`DELETE /admin/users/{id}`。
 *
 * 契约要点：
 * - `status` 是 int（0 启用 / 1 禁用），不是 boolean；
 * - `is_admin` 表示该账号在管理员白名单中（后端 `md_options.admin_accounts`）；
 * - 后端禁止禁用自己（否则操作者会立刻失去后台入口）；
 * - 删除用户时，该用户的内容会改挂到操作者名下，不会级联删除。
 *
 * 新建 / 重置密码两个对话框已拆到 `AdminUserDialogs.vue`，
 * 本组件只负责列表、过滤与动作编排。
 */

import { computed, ref } from 'vue'
import { ElMessageBox } from 'element-plus'

import AdminUserDialogs from '@/components/AdminUserDialogs.vue'
import EmptyState from '@/components/EmptyState.vue'
import type { AdminUserOut } from '@/api/types'

interface Props {
  /** 用户列表。 */
  items: AdminUserOut[]
  /** 总数。 */
  total: number
  /** 当前页。 */
  page: number
  /** 加载中。 */
  loading?: boolean
  /** 写操作进行中。 */
  busy?: boolean
  /** 当前登录用户 id（用于禁用「禁用自己」按钮）。 */
  currentUserId?: number
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
  busy: false,
  currentUserId: 0,
})

const emit = defineEmits<{
  (e: 'load', page: number, keyword: string): void
  (e: 'create', payload: {
    account: string
    password: string
    email?: string | null
    real_name?: string
  }): void
  (e: 'status', memberId: number, status: number): void
  (e: 'reset-password', memberId: number, password: string): void
  (e: 'set-admin', memberId: number, isAdmin: boolean): void
  (e: 'remove', memberId: number, account: string): void
}>()

/** 关键字过滤。 */
const keyword = ref('')

/** 对话框组件引用（用于触发「新建」与「重置密码」）。 */
const dialogsRef = ref<InstanceType<typeof AdminUserDialogs>>()

/** 总页数。 */
const totalPages = computed(() => Math.ceil(props.total / 20))

/** 提交搜索。 */
function onSearch(): void {
  emit('load', 1, keyword.value.trim())
}

/** 切换页码。 */
function onPageChange(page: number): void {
  emit('load', page, keyword.value.trim())
}

/** 启用 / 禁用用户。 */
async function onToggleStatus(user: AdminUserOut): Promise<void> {
  const next = user.status === 1 ? 0 : 1
  const word = next === 1 ? '禁用' : '启用'
  try {
    await ElMessageBox.confirm(`确定要${word}用户「${user.account}」吗？`, `${word}用户`, {
      confirmButtonText: word,
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }
  emit('status', user.member_id, next)
}

/** 授予 / 撤销管理员资格。 */
async function onToggleAdmin(user: AdminUserOut): Promise<void> {
  const next = !user.is_admin
  const word = next ? '设为管理员' : '取消管理员资格'
  try {
    await ElMessageBox.confirm(
      next
        ? `确定要让「${user.account}」成为管理员吗？管理员可管理全部用户与文档库。`
        : `确定要撤销「${user.account}」的管理员资格吗？`,
      word,
      { confirmButtonText: '确定', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  emit('set-admin', user.member_id, next)
}

/** 格式化时间。 */
function formatTime(value: string | null): string {
  if (!value) {
    return '从未登录'
  }
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return '—'
  }
  return date.toLocaleString('zh-CN')
}
</script>

<template>
  <div class="pd-admin-users">
    <div class="pd-admin-toolbar">
      <el-input
        v-model="keyword"
        placeholder="按账号 / 昵称 / 邮箱搜索"
        clearable
        class="pd-admin-search"
        @keyup.enter="onSearch"
        @clear="onSearch"
      >
        <template #prefix>
          <el-icon><Search /></el-icon>
        </template>
      </el-input>
      <el-button :loading="props.loading" @click="onSearch">查询</el-button>
      <div class="pd-admin-toolbar-spacer" />
      <el-button type="primary" :disabled="props.busy" @click="dialogsRef?.openCreate()">
        新建用户
      </el-button>
    </div>

    <div v-if="props.loading" class="pd-admin-loading">
      <el-skeleton :rows="6" animated />
    </div>

    <EmptyState
      v-else-if="props.items.length === 0"
      title="没有匹配的用户"
      description="换个关键字试试，或新建一个账号"
      icon="User"
    />

    <template v-else>
      <!-- 窄屏下表格横向滚动，而不是压缩列宽（压缩会让中文列头挤成两行） -->
      <div class="pd-table-scroll">
        <el-table :data="props.items" stripe class="pd-admin-table">
          <el-table-column prop="member_id" label="ID" width="70" />

          <el-table-column prop="account" label="账号" min-width="120">
            <template #default="{ row }: { row: AdminUserOut }">
              <strong>{{ row.account }}</strong>
              <el-tag
                v-if="row.is_admin"
                size="small"
                type="primary"
                effect="plain"
                class="pd-admin-badge"
              >
                管理员
              </el-tag>
            </template>
          </el-table-column>

          <el-table-column prop="real_name" label="昵称" min-width="100" />

          <el-table-column prop="email" label="邮箱" min-width="160">
            <template #default="{ row }: { row: AdminUserOut }">{{ row.email || '—' }}</template>
          </el-table-column>

          <el-table-column label="状态" width="90">
            <template #default="{ row }: { row: AdminUserOut }">
              <el-tag :type="row.status === 1 ? 'danger' : 'success'" size="small" effect="plain">
                {{ row.status === 1 ? '禁用' : '启用' }}
              </el-tag>
            </template>
          </el-table-column>

          <el-table-column label="最后登录" width="180">
            <template #default="{ row }: { row: AdminUserOut }">
              {{ formatTime(row.last_login_time) }}
            </template>
          </el-table-column>

          <el-table-column label="操作" width="260" align="right">
            <template #default="{ row }: { row: AdminUserOut }">
              <el-button
                text
                size="small"
                :disabled="props.busy || row.member_id === props.currentUserId"
                @click="onToggleStatus(row)"
              >
                {{ row.status === 1 ? '启用' : '禁用' }}
              </el-button>
              <el-button
                text
                size="small"
                :disabled="props.busy || row.member_id === props.currentUserId"
                @click="onToggleAdmin(row)"
              >
                {{ row.is_admin ? '取消管理员' : '设为管理员' }}
              </el-button>
              <el-button
                text
                size="small"
                :disabled="props.busy"
                @click="dialogsRef?.openReset(row)"
              >
                重置密码
              </el-button>
              <el-button
                text
                size="small"
                type="danger"
                :disabled="props.busy || row.member_id === props.currentUserId"
                @click="emit('remove', row.member_id, row.account)"
              >
                删除
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <div v-if="totalPages > 1" class="pd-admin-pager">
        <el-pagination
          layout="prev, pager, next"
          :current-page="props.page"
          :page-size="20"
          :total="props.total"
          background
          @current-change="onPageChange"
        />
      </div>
    </template>

    <AdminUserDialogs
      ref="dialogsRef"
      :busy="props.busy"
      @create="emit('create', $event)"
      @reset-password="(id: number, password: string) => emit('reset-password', id, password)"
    />
  </div>
</template>

<style scoped>
.pd-admin-toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}

.pd-admin-search {
  width: 260px;
}

.pd-admin-toolbar-spacer {
  flex: 1;
}

.pd-admin-loading {
  padding: 16px;
  background: var(--pd-bg-card);
  border: 1px solid var(--pd-border);
  border-radius: var(--pd-radius);
}

.pd-admin-table {
  width: 100%;
}

.pd-admin-badge {
  margin-left: 6px;
}

.pd-admin-pager {
  display: flex;
  justify-content: flex-end;
  padding-top: 12px;
}
</style>
