<script setup lang="ts">
/**
 * 引用来源面板。
 *
 * 智能体回答下方列出「这句话的依据来自哪些文档」。
 *
 * **为什么要可点击**：引用不只是「免责声明」——
 * 用户看到「部署要先装 Redis」时，第一反应是「这说法哪来的」。
 * 点一下就能翻到原文，比复制编号去搜要快得多。
 *
 * **为什么显示章节路径**：同一个文档里可能有多个章节都提到这件事。
 * 「部署指南 > Redis 配置」比「部署指南」精确得多。
 */

import { computed } from 'vue'

import type { AgentSource } from '@/api/types'

interface Props {
  /** 引用来源列表 */
  sources: AgentSource[]
}

const props = defineProps<Props>()

/**
 * 阅读页地址。
 *
 * **为什么拼地址而不是用路由跳转**：引用面板是**通用组件** ——
 * 它不知道自己在哪个页面。把跳转逻辑放在组件里最简单，
 * 免得调用方各自拼一遍（拼错了还各错各的）。
 */
function readerUrl(source: AgentSource): string {
  const query: Record<string, string> = { doc: String(source.document_id) }
  if (source.heading_path) {
    query.anchor = source.heading_path
  }
  const search = new URLSearchParams(query).toString()
  return `/s/${encodeURIComponent(source.space || '')}?${search}`
}

/**
 * 来源的展示数据。
 *
 * **为什么要拼标题与章节**：引用编号（`[KB-1]`）要能和回答里的
 * 编号对上，所以编号必须显眼；文档名与章节则是给人读的上下文。
 */
const items = computed(() =>
  props.sources.map((source) => ({
    ...source,
    index: source.citation_index ?? 0,
    title: source.title || '（未命名文档）',
    spaceLabel: source.space_name || source.space || '',
    location: source.heading_path || '',
    url: readerUrl(source),
  })),
)
</script>

<template>
  <div v-if="items.length" class="pd-cites">
    <p class="pd-cites-title">参考来源</p>
    <ul class="pd-cites-list">
      <li v-for="item in items" :key="`${item.document_id}-${item.index}`">
        <a class="pd-cites-link" :href="item.url" target="_blank" rel="noopener">
          <span v-if="item.index" class="pd-cites-index">[{{ item.index }}]</span>
          <span class="pd-cites-doc">{{ item.title }}</span>
          <span v-if="item.spaceLabel" class="pd-cites-space">{{ item.spaceLabel }}</span>
        </a>
        <p v-if="item.location" class="pd-cites-path">{{ item.location }}</p>
        <p v-if="item.snippet" class="pd-cites-snippet">{{ item.snippet }}</p>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.pd-cites {
  margin-top: 10px;
  padding: 10px 12px;
  border: 1px solid var(--pd-border);
  border-radius: var(--pd-radius-sm);
  background: var(--pd-bg-subtle, rgba(0, 0, 0, 0.03));
}

.pd-cites-title {
  margin: 0 0 6px;
  font-size: 12px;
  font-weight: 600;
  color: var(--pd-text-secondary);
}

.pd-cites-list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.pd-cites-list li + li {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--pd-border);
}

.pd-cites-link {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  font-size: 13px;
  color: var(--pd-primary);
  text-decoration: none;
}

.pd-cites-link:hover {
  text-decoration: underline;
}

/* 引用编号 —— 要能和回答里的 [KB-x] 对上 */
.pd-cites-index {
  font-weight: 600;
  color: var(--pd-text);
}

.pd-cites-doc {
  color: var(--pd-text);
}

.pd-cites-space {
  font-size: 11px;
  color: var(--pd-text-secondary);
}

.pd-cites-path {
  margin: 2px 0 0;
  font-size: 11px;
  color: var(--pd-text-secondary);
}

.pd-cites-snippet {
  margin: 4px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--pd-text-secondary);
}
</style>
