<script setup lang="ts">
/**
 * 搜索结果列表（首页 `?q=` 模式下的结果区）。
 *
 * 契约要点：
 * - 根节点会命中搜索结果，需过滤（§6.5.4 陷阱二，`filterRootSearchItems`）；
 * - `engine` 为 `like` 时说明 FTS5 未命中而走了 LIKE 兜底，
 *   此时给用户一句提示（用户侧不感知具体引擎差异，只说明「精确度较低」）；
 * - `snippet` 是后端从 Markdown 源码截取的纯文本摘要，前端不自行做高亮。
 */

import { computed } from 'vue'

import type { SearchItemOut, SearchResultOut } from '@/api'
import { cleanSnippet, filterRootSearchItems, formatRelativeTime } from '@/utils/contract'

interface Props {
  /** 搜索结果。 */
  result: SearchResultOut
}

const props = defineProps<Props>()

const emit = defineEmits<{
  (e: 'open', item: SearchItemOut): void
  (e: 'page-change', page: number): void
}>()

/** 过滤掉根节点后的结果项。 */
const items = computed(() => filterRootSearchItems(props.result.items))

/** 过滤后的总数（根节点不计入）。 */
const total = computed(() => Math.max(0, props.result.total - (props.result.items.length - items.value.length)))

/** 是否处于 LIKE 降级模式。 */
const isDegraded = computed(() => props.result.engine === 'like')

/** 总页数。 */
const totalPages = computed(() => Math.ceil(props.result.total / props.result.page_size))

/** 打开一篇文档。 */
function openItem(item: SearchItemOut): void {
  emit('open', item)
}
</script>

<template>
  <div class="pd-search-list">
    <div class="pd-search-head">
      <span class="pd-search-summary">
        找到 <strong>{{ total }}</strong> 条与「{{ result.keyword }}」相关的内容
      </span>
      <el-tag v-if="isDegraded" size="small" type="warning" effect="plain">
        精确匹配未命中，当前为模糊结果
      </el-tag>
    </div>

    <ul v-if="items.length > 0" class="pd-search-items">
      <li
        v-for="item in items"
        :key="item.document_id"
        class="pd-search-item"
        @click="openItem(item)"
      >
        <div class="pd-search-item-main">
          <div class="pd-search-title">{{ item.document_name }}</div>
          <p v-if="item.snippet" class="pd-search-snippet">{{ cleanSnippet(item.snippet) }}</p>
          <div class="pd-search-meta">
            <span class="pd-search-space">{{ item.space_name }}</span>
            <span class="pd-search-time">{{ formatRelativeTime(item.modify_time) }}</span>
          </div>
        </div>
      </li>
    </ul>

    <div v-else class="pd-search-empty">没有找到与「{{ result.keyword }}」相关的内容</div>

    <div v-if="totalPages > 1" class="pd-search-pager">
      <el-pagination
        layout="prev, pager, next"
        :current-page="result.page"
        :page-size="result.page_size"
        :total="result.total"
        background
        @current-change="emit('page-change', $event)"
      />
    </div>
  </div>
</template>

<style scoped>
.pd-search-list {
  background: var(--pd-bg-card);
  border: 1px solid var(--pd-border);
  border-radius: var(--pd-radius);
  box-shadow: var(--pd-shadow-sm);
  overflow: hidden;
}

.pd-search-head {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 18px;
  border-bottom: 1px solid var(--pd-border-light);
  font-size: 13px;
  color: var(--pd-text-secondary);
}

.pd-search-summary strong {
  color: var(--pd-text);
}

.pd-search-items {
  list-style: none;
  margin: 0;
  padding: 0;
}

.pd-search-item {
  padding: 12px 18px;
  border-bottom: 1px solid var(--pd-border-light);
  cursor: pointer;
  transition: background 0.15s;
}

.pd-search-item:last-child {
  border-bottom: none;
}

.pd-search-item:hover {
  background: var(--pd-bg);
}

.pd-search-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--pd-primary);
  margin-bottom: 4px;
}

.pd-search-snippet {
  margin: 0 0 6px;
  font-size: 13px;
  color: var(--pd-text-secondary);
  line-height: 1.6;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.pd-search-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12px;
  color: var(--pd-text-muted);
}

.pd-search-space::after {
  content: '·';
  margin-left: 10px;
}

.pd-search-empty {
  padding: 40px 18px;
  text-align: center;
  font-size: 13px;
  color: var(--pd-text-muted);
}

.pd-search-pager {
  padding: 12px 18px;
  border-top: 1px solid var(--pd-border-light);
  display: flex;
  justify-content: center;
}
</style>
