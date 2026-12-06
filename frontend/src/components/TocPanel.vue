<script setup lang="ts">
/**
 * 右侧目录面板（TOC）。
 *
 * 目录项来自 Markdown 渲染时收集的标题锚点（`utils/markdown.ts`），
 * 与正文标题的 `id` 一一对应，点击即可定位。
 *
 * 组件不自己取数据，也不解析 Markdown —— 只负责渲染与滚动定位。
 */

import { computed } from 'vue'

import type { TocEntry } from '@/utils/markdown'

interface Props {
  /** 目录项。 */
  items: TocEntry[]
  /** 当前激活的目录项 id（由滚动监听回传）。 */
  activeId?: string
}

const props = withDefaults(defineProps<Props>(), {
  activeId: '',
})

const emit = defineEmits<{
  (e: 'navigate', id: string): void
}>()

/** 目录是否为空。 */
const isEmpty = computed(() => props.items.length === 0)

/** 点击目录项。 */
function onClick(item: TocEntry): void {
  emit('navigate', String(item.id))
}
</script>

<template>
  <nav class="pd-toc" aria-label="本页目录">
    <div class="pd-toc-title">本页目录</div>

    <div v-if="isEmpty" class="pd-toc-empty">文档没有标题层级</div>

    <ul v-else class="pd-toc-list">
      <li
        v-for="item in items"
        :key="String(item.id)"
        class="pd-toc-item"
        :class="[`is-lv${item.level}`, { 'is-active': String(item.id) === activeId }]"
      >
        <a
          class="pd-toc-link"
          href="#"
          @click.prevent="onClick(item)"
          @mouseenter="emit('navigate', String(item.id))"
        >
          {{ item.text }}
        </a>
      </li>
    </ul>
  </nav>
</template>

<style scoped>
.pd-toc {
  font-size: 13px;
}

.pd-toc-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--pd-text);
  margin-bottom: 10px;
}

.pd-toc-empty {
  font-size: 12px;
  color: var(--pd-text-muted);
  padding: 4px 0;
}

.pd-toc-list {
  list-style: none;
  margin: 0;
  padding: 0;
  border-left: 1px solid var(--pd-border);
}

.pd-toc-item {
  margin: 0;
}

.pd-toc-link {
  display: block;
  padding: 5px 10px;
  color: var(--pd-text-secondary);
  text-decoration: none;
  border-left: 2px solid transparent;
  margin-left: -1px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  transition: color 0.15s;
}

.pd-toc-link:hover {
  color: var(--pd-primary);
}

/* 层级缩进 */
.pd-toc-item.is-lv1 .pd-toc-link {
  padding-left: 10px;
  font-weight: 600;
  color: var(--pd-text);
}

.pd-toc-item.is-lv2 .pd-toc-link {
  padding-left: 22px;
}

.pd-toc-item.is-lv3 .pd-toc-link {
  padding-left: 34px;
}

.pd-toc-item.is-lv4 .pd-toc-link,
.pd-toc-item.is-lv5 .pd-toc-link,
.pd-toc-item.is-lv6 .pd-toc-link {
  padding-left: 46px;
  font-size: 12px;
}

/* 激活项 */
.pd-toc-item.is-active .pd-toc-link {
  color: var(--pd-primary);
  border-left-color: var(--pd-primary);
  font-weight: 500;
}
</style>
