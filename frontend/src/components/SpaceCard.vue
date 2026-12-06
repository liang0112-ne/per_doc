<script setup lang="ts">
/**
 * 文档库卡片（首页卡片网格的单元）。
 *
 * 封面说明（§6.5.10 / §5.4 A-6）：
 * 封面按「库级封面 → 站点默认封面 → 文字封面」的优先级取值：
 * 1. `space.cover` —— 库自己的封面地址（后端 `cover` 字段）；
 * 2. `default_cover` —— 站点级默认封面（后台配置项，公开可读）；
 * 3. 都拿不到时退回「库名首字 + 渐变底色」的文字封面，
 *    避免整库封面都是同一张全站默认图。
 *
 * 文档数口径（§6.5.4 陷阱二）：
 * 后端 `doc_count` 含根节点，展示时减 1（`fixDocCount`）。
 *
 * 「更多」菜单（编辑 / 导出 / 删除）：
 * 删除是**不可恢复**的操作，而整张卡片都是点击热区，
 * 把删除放在卡片主体上极易误触 —— 因此收进封面右上角的下拉菜单，
 * 并要求二次确认。
 * 菜单项集合收敛在 `SpaceMenu.vue`，与阅读页 / 编辑页共用同一份，
 * 避免三处各写一遍导致权限判断漂移。
 * 普通用户只读，整组写入口由 `canWrite` 控制显隐。
 */

import { computed } from 'vue'

import SpaceMenu from '@/components/SpaceMenu.vue'
import type { SpaceBrief } from '@/api'
import { useAppStore } from '@/stores/app'
import { fixDocCount } from '@/utils/contract'

interface Props {
  /** 文档库列表项。 */
  space: SpaceBrief
  /** 在网格中的序号，用于封面配色轮换。 */
  index?: number
  /** 是否支持导出（后端导出能力已开启）。 */
  exportEnabled?: boolean
  /** 导出进行中。 */
  exporting?: boolean
  /** 是否允许写操作（管理员可写，普通用户只读）。 */
  canWrite?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  index: 0,
  exportEnabled: false,
  exporting: false,
  canWrite: false,
})

const emit = defineEmits<{
  (e: 'open', identify: string): void
  (e: 'export', identify: string, name: string): void
  (e: 'edit', identify: string): void
  (e: 'remove', space: SpaceBrief): void
}>()

const appStore = useAppStore()

/** 封面配色档位（0~2），与原型 style.css 的 c1 / c2 / c3 对应。 */
const coverVariant = computed(() => props.index % 3)

/**
 * 封面图片地址。
 *
 * 取库级封面优先，其次站点默认封面；两者都没有时返回空串，
 * 模板据此退回文字封面。
 */
const coverImage = computed(() => {
  const own = (props.space.cover ?? '').trim()
  if (own) {
    return own
  }
  return appStore.defaultCover.trim()
})

/** 是否有可用的封面图片。 */
const hasCoverImage = computed(() => coverImage.value !== '')

/** 封面文字：取库名首字（中文取首个字，英文取首字母）。 */
const coverText = computed(() => {
  const name = props.space.space_name.trim()
  if (!name) {
    return 'P'
  }
  // 中文取第一个字符，英文取首字母大写
  const first = name.charAt(0)
  return /[a-z]/i.test(first) ? first.toUpperCase() : first
})

/** 是否为需密码的私有库。 */
const isPrivate = computed(() => props.space.is_private === 1)

/** 有效文档数（已扣掉根节点）。 */
const docCount = computed(() => fixDocCount(props.space.doc_count))
</script>

<template>
  <div class="pd-space-card" @click="emit('open', space.identify)">
    <div class="pd-space-cover" :class="`c${coverVariant + 1}`">
      <img
        v-if="hasCoverImage"
        class="pd-space-cover-img"
        :src="coverImage"
        :alt="`${space.space_name} 封面`"
        loading="lazy"
      >
      <span v-else class="pd-space-cover-text">{{ coverText }}</span>

      <SpaceMenu
        v-if="props.canWrite"
        :identify="space.identify"
        :space-name="space.space_name"
        :can-write="props.canWrite"
        :export-enabled="props.exportEnabled"
        :exporting="props.exporting"
        @edit="(key) => emit('edit', key)"
        @export="(key, name) => emit('export', key, name)"
        @remove="() => emit('remove', space)"
      />
    </div>

    <div class="pd-space-info">
      <div class="pd-space-name">{{ space.space_name }}</div>

      <div class="pd-space-meta">
        <span class="pd-space-tag" :class="isPrivate ? 'is-private' : 'is-public'">
          {{ isPrivate ? '需密码' : '公开' }}
        </span>
        <span class="pd-space-count">{{ docCount }} 篇文档</span>
      </div>

      <p v-if="space.description" class="pd-space-desc">{{ space.description }}</p>
    </div>
  </div>
</template>

<style scoped>
.pd-space-card {
  background: var(--pd-bg-card);
  border: 1px solid var(--pd-border);
  border-radius: var(--pd-radius);
  overflow: hidden;
  box-shadow: var(--pd-shadow-sm);
  cursor: pointer;
  transition:
    box-shadow 0.15s,
    transform 0.15s;
}

.pd-space-card:hover {
  box-shadow: var(--pd-shadow);
  transform: translateY(-2px);
}

.pd-space-cover {
  height: 140px;
  background: linear-gradient(135deg, #2f6feb, #6f4ff0);
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  font-size: 30px;
  font-weight: 700;
  user-select: none;
}

.pd-space-cover.c2 {
  background: linear-gradient(135deg, #00b578, #0598c7);
}

.pd-space-cover.c3 {
  background: linear-gradient(135deg, #f7861b, #e0433a);
}

/* 封面图片铺满整个封面区，渐变底色仅作为加载失败时的兜底背景 */
.pd-space-cover-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.pd-space-cover-text {
  user-select: none;
}

.pd-space-cover {
  position: relative;
}

/*
 * 「更多」按钮停在封面右上角。
 *
 * 默认半透明，hover 卡片时完全显现 —— 既不干扰封面的视觉主体，
 * 又保证需要时可发现。
 */
.pd-space-card :deep(.pd-space-menu) {
  position: absolute;
  top: 8px;
  right: 8px;
  z-index: 1;
}

.pd-space-card :deep(.pd-space-menu .el-button) {
  opacity: 0.85;
  transition: opacity 0.15s;
}

.pd-space-card:hover :deep(.pd-space-menu .el-button) {
  opacity: 1;
}

.pd-space-info {
  padding: 14px 16px 16px;
}

.pd-space-name {
  font-size: 15px;
  font-weight: 600;
  color: var(--pd-text);
  margin-bottom: 6px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pd-space-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.pd-space-tag {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 10px;
  font-size: 12px;
  line-height: 18px;
}

.pd-space-tag.is-public {
  background: rgba(46, 161, 33, 0.12);
  color: var(--pd-success);
}

.pd-space-tag.is-private {
  background: rgba(216, 150, 20, 0.14);
  color: var(--pd-warning);
}

.pd-space-count {
  font-size: 12px;
  color: var(--pd-text-muted);
}

.pd-space-desc {
  font-size: 13px;
  color: var(--pd-text-secondary);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  margin: 0;
}
</style>
