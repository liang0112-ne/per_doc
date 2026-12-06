<script setup lang="ts">
/**
 * 后台「文档库」Tab（F14）。
 *
 * 消费后端 `GET /admin/spaces` 与 `DELETE /admin/spaces/{id}`。
 *
 * 契约要点：
 * - 后台视角可见**全部**文档库，不受创建者与私密性限制；
 * - 删除是管理员口径（`require_owner=False`），会级联清理文档、历史、索引、附件；
 * - `doc_count` 含库根节点，展示时需减 1（§6.5.4 陷阱二）。
 *
 * 「编辑」入口走的是普通接口 `PUT /api/spaces/{key}` ——
 * 后端已放开为「管理员可改任意库」，与删除口径一致。
 */

import { computed, ref } from 'vue'
import { ElMessageBox } from 'element-plus'

import EmptyState from '@/components/EmptyState.vue'
import { fixDocCount } from '@/utils/contract'
import type { AdminSpaceOut } from '@/api/types'

interface Props {
  /** 文档库列表。 */
  items: AdminSpaceOut[]
  /** 总数。 */
  total: number
  /** 当前页。 */
  page: number
  /** 加载中。 */
  loading?: boolean
  /** 写操作进行中。 */
  busy?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
  busy: false,
})

const emit = defineEmits<{
  (e: 'load', page: number, keyword: string): void
  (e: 'remove', space: AdminSpaceOut): void
  (e: 'edit', identify: string): void
}>()

/** 关键字过滤。 */
const keyword = ref('')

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

/** 删除文档库（二次确认）。 */
async function onRemove(space: AdminSpaceOut): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确定要删除文档库「${space.space_name}」吗？` +
        `其中的 ${fixDocCount(space.doc_count)} 篇文档、历史版本与附件都会一并删除，且无法恢复。`,
      '删除文档库',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  emit('remove', space)
}

/** 格式化创建时间。 */
function formatTime(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return '—'
  }
  return date.toLocaleString('zh-CN')
}
</script>

<template>
  <div class="pd-admin-spaces">
    <div class="pd-admin-toolbar">
      <el-input
        v-model="keyword"
        placeholder="按名称或标识搜索"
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
    </div>

    <div v-if="props.loading" class="pd-admin-loading">
      <el-skeleton :rows="6" animated />
    </div>

    <EmptyState
      v-else-if="props.items.length === 0"
      title="没有匹配的文档库"
      description="换个关键字试试，或确认系统里是否已建库"
      icon="FolderOpened"
    />

    <template v-else>
      <!-- 窄屏下表格横向滚动，而不是压缩列宽 -->
      <div class="pd-table-scroll">
        <el-table :data="props.items" stripe class="pd-admin-table">
          <el-table-column prop="space_name" label="名称" min-width="160">
            <template #default="{ row }: { row: AdminSpaceOut }">
              <strong>{{ row.space_name }}</strong>
            </template>
          </el-table-column>

          <el-table-column prop="identify" label="标识" min-width="140">
            <template #default="{ row }: { row: AdminSpaceOut }">
              <code class="pd-admin-code">{{ row.identify }}</code>
            </template>
          </el-table-column>

          <el-table-column prop="group_name" label="分组" min-width="120" />

          <el-table-column label="文档数" width="100" align="right">
            <template #default="{ row }: { row: AdminSpaceOut }">
              {{ fixDocCount(row.doc_count) }}
            </template>
          </el-table-column>

          <el-table-column label="状态" width="100">
            <template #default="{ row }: { row: AdminSpaceOut }">
              <el-tag
                :type="row.is_private === 1 ? 'warning' : 'success'"
                size="small"
                effect="plain"
              >
                {{ row.is_private === 1 ? '需密码' : '公开' }}
              </el-tag>
            </template>
          </el-table-column>

          <el-table-column label="创建时间" width="180">
            <template #default="{ row }: { row: AdminSpaceOut }">
              {{ formatTime(row.create_time) }}
            </template>
          </el-table-column>

          <el-table-column label="操作" width="140" align="right">
            <template #default="{ row }: { row: AdminSpaceOut }">
              <el-button
                text
                size="small"
                :disabled="props.busy"
                @click="emit('edit', row.identify)"
              >
                编辑
              </el-button>
              <el-button
                text
                size="small"
                type="danger"
                :disabled="props.busy"
                @click="onRemove(row)"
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
  </div>
</template>

<style scoped>
.pd-admin-toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}

.pd-admin-search {
  width: 260px;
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

.pd-admin-code {
  font-family: 'Cascadia Code', Consolas, 'Courier New', monospace;
  font-size: 12px;
  color: var(--pd-text-secondary);
}

.pd-admin-pager {
  display: flex;
  justify-content: flex-end;
  padding-top: 12px;
}
</style>
