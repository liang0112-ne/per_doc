<script setup lang="ts">
/**
 * 后台「日志」Tab（F14）。
 *
 * 消费后端 `GET /admin/logs`，支持按操作者 / 操作名 / 时间范围筛选。
 *
 * 契约要点：
 * - 日志由 `AuditLoggingMiddleware` 在写操作后统一写入，粒度到**路径**，
 *   不是业务细节（详见后端 B13「关键决策」第 5 条）；
 * - `action` 是操作名的中文文案（如「修改文档」），非空说明是写操作；
 * - `detail` 多数为 null（中间件拿不到业务细节），展示时回退为「—」；
 * - `user_id` 是后端支持的第三个筛选维度 —— 按操作者 id 精确过滤。
 *
 * 按用户筛选用**下拉选择**而非自由输入 id：操作者 id 对用户不可见，
 * 手填容易填错。这里列出后台可见的用户（`GET /admin/users`），选人即可。
 */

import { computed, reactive, ref } from 'vue'
import { ElMessageBox } from 'element-plus'

import EmptyState from '@/components/EmptyState.vue'
import type { LogFilters } from '@/composables/useAdmin'
import type { AdminLogOut, AdminUserOut } from '@/api/types'

interface Props {
  /** 日志列表。 */
  items: AdminLogOut[]
  /** 总数。 */
  total: number
  /** 当前页。 */
  page: number
  /** 加载中。 */
  loading?: boolean
  /** 可选的操作者列表（用于按用户筛选）。 */
  users?: AdminUserOut[]
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
  users: () => [],
})

const emit = defineEmits<{
  (e: 'load', page: number, filters: LogFilterPayload): void
  /**
   * 清理指定时间之前的日志。
   *
   * @param before 时间下界（ISO 字符串）
   * @param dryRun 是否只统计不删除
   */
  (e: 'cleanup', before: string, dryRun: boolean): void
}>()

/** 传给父组件的筛选条件。 */
type LogFilterPayload = LogFilters

/** 筛选表单。 */
const filters = reactive({
  action: '',
  userId: null as number | null,
  range: [] as [string, string] | [],
})

/** 总页数。 */
const totalPages = computed(() => Math.ceil(props.total / 20))

/** 组装当前筛选条件。 */
function buildPayload(): LogFilterPayload {
  const payload: LogFilterPayload = {}
  if (filters.action.trim()) {
    payload.action = filters.action.trim()
  }
  if (filters.userId !== null) {
    payload.user_id = filters.userId
  }
  if (filters.range.length === 2) {
    payload.start_time = new Date(filters.range[0]).toISOString()
    payload.end_time = new Date(filters.range[1]).toISOString()
  }
  return payload
}

/** 提交筛选。 */
function onSearch(): void {
  emit('load', 1, buildPayload())
}

/** 重置筛选。 */
function onReset(): void {
  filters.action = ''
  filters.userId = null
  filters.range = []
  onSearch()
}

/** 切换页码（保留当前筛选条件由父组件负责）。 */
function onPageChange(page: number): void {
  emit('load', page, buildPayload())
}

/** 格式化时间。 */
function formatTime(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return '—'
  }
  return date.toLocaleString('zh-CN')
}

/**
 * 清理保留天数。
 *
 * 默认保留 90 天 —— 覆盖绝大多数「排障需要回看」的窗口，
 * 又不至于让日志表无限增长。
 */
const keepDays = ref(90)

/** 试运行：先看看会删多少条。 */
function onCleanupPreview(): void {
  const before = new Date(Date.now() - keepDays.value * 24 * 3600 * 1000).toISOString()
  emit('cleanup', before, true)
}

/** 真正执行清理。 */
async function onCleanupConfirm(): Promise<void> {
  const before = new Date(Date.now() - keepDays.value * 24 * 3600 * 1000).toISOString()
  try {
    await ElMessageBox.confirm(
      `将删除 ${keepDays.value} 天之前的所有操作日志。日志是审计流水，删除后无法恢复，确定要继续吗？`,
      '清理操作日志',
      { confirmButtonText: '确认清理', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    // 用户取消
    return
  }
  emit('cleanup', before, false)
}
</script>

<template>
  <div class="pd-admin-logs">
    <div class="pd-admin-toolbar">
      <el-input
        v-model="filters.action"
        placeholder="按操作名筛选，如「修改文档」"
        clearable
        class="pd-admin-search"
        @keyup.enter="onSearch"
        @clear="onSearch"
      >
        <template #prefix>
          <el-icon><Search /></el-icon>
        </template>
      </el-input>

      <el-select
        v-model="filters.userId"
        placeholder="按操作者筛选"
        clearable
        filterable
        class="pd-admin-user-select"
        @change="onSearch"
        @clear="onSearch"
      >
        <el-option
          v-for="user in props.users"
          :key="user.member_id"
          :label="user.real_name ? `${user.real_name}（${user.account}）` : user.account"
          :value="user.member_id"
        />
      </el-select>

      <el-date-picker
        v-model="filters.range"
        type="datetimerange"
        range-separator="至"
        start-placeholder="开始时间"
        end-placeholder="结束时间"
        value-format="YYYY-MM-DD HH:mm:ss"
        class="pd-admin-range"
      />

      <el-button :loading="props.loading" @click="onSearch">查询</el-button>
      <el-button text @click="onReset">重置</el-button>

      <!-- 日志清理（§5.4 A-5）：只按时间下界清理，不提供全表清空 -->
      <span class="pd-admin-toolbar-spacer" />

      <span class="pd-admin-keep-days">保留</span>
      <el-input-number
        v-model="keepDays"
        :min="1"
        :max="3650"
        :step="30"
        size="small"
        controls-position="right"
        class="pd-admin-keep-input"
      />
      <span class="pd-admin-keep-days">天</span>
      <el-button size="small" @click="onCleanupPreview">试算</el-button>
      <el-button size="small" type="danger" plain @click="onCleanupConfirm">
        清理旧日志
      </el-button>
    </div>

    <div v-if="props.loading" class="pd-admin-loading">
      <el-skeleton :rows="8" animated />
    </div>

    <EmptyState
      v-else-if="props.items.length === 0"
      title="没有匹配的日志"
      description="换个筛选条件试试"
      icon="Tickets"
    />

    <template v-else>
      <!-- 窄屏下表格横向滚动，而不是压缩列宽 -->
      <div class="pd-table-scroll">
        <el-table :data="props.items" stripe class="pd-admin-table">
          <el-table-column label="时间" width="180">
            <template #default="{ row }: { row: AdminLogOut }">
              {{ formatTime(row.create_time) }}
            </template>
          </el-table-column>

          <el-table-column label="用户" min-width="130">
            <template #default="{ row }: { row: AdminLogOut }">
              {{ row.username || (row.user_id ? `用户 ${row.user_id}` : '—') }}
            </template>
          </el-table-column>

          <el-table-column label="操作" width="140">
            <template #default="{ row }: { row: AdminLogOut }">
              <el-tag v-if="row.action" size="small" effect="plain">{{ row.action }}</el-tag>
              <span v-else class="pd-admin-muted">—</span>
            </template>
          </el-table-column>

          <el-table-column label="详情" min-width="200">
            <template #default="{ row }: { row: AdminLogOut }">
              <span :class="{ 'pd-admin-muted': !row.detail }">{{ row.detail || '—' }}</span>
            </template>
          </el-table-column>

          <el-table-column label="IP" width="140">
            <template #default="{ row }: { row: AdminLogOut }">
              <span :class="{ 'pd-admin-muted': !row.ip }">{{ row.ip || '—' }}</span>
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
  width: 240px;
}

.pd-admin-user-select {
  width: 200px;
}

.pd-admin-range {
  width: 380px;
}

.pd-admin-toolbar-spacer {
  flex: 1;
}

.pd-admin-keep-days {
  font-size: 13px;
  color: var(--pd-text-secondary);
}

.pd-admin-keep-input {
  width: 110px;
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

.pd-admin-muted {
  color: var(--pd-text-muted);
}

.pd-admin-pager {
  display: flex;
  justify-content: flex-end;
  padding-top: 12px;
}
</style>
