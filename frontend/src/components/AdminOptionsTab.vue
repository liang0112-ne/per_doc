<script setup lang="ts">
/**
 * 后台「配置」Tab（F14）。
 *
 * 消费后端 `GET /admin/options` 与 `PUT /admin/options`。
 *
 * 契约要点：
 * - 配置项由后端 `OPTION_SPECS` 声明，类型分 `string` / `int` / `bool` / `list`，
 *   本组件**按 `value_type` 动态渲染**输入控件，不硬编码配置项清单 ——
 *   后端新增配置项后本 Tab 自动出现，无需改前端；
 * - `editable=false` 的项（存量遗留键）只读展示；
 * - 后端按类型校验：`bool` 只接受 `true` / `false`，`int` 必须为非负整数，
 *   `list` 为逗号分隔。前端提交前按同口径转换，避免无谓的 400。
 *
 * 只有「说明文案」是前端知识（后端不知道某项在业务上意味着什么），
 * 故用 `OPTION_HINTS` 按键映射；未收录的项回退为通用说明。
 */

import { computed, reactive, watch } from 'vue'

import type { AdminOptionOut } from '@/api/types'

interface Props {
  /** 配置项列表。 */
  items: AdminOptionOut[]
  /** 加载中。 */
  loading?: boolean
  /** 保存中。 */
  busy?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
  busy: false,
})

const emit = defineEmits<{
  (e: 'save', values: Record<string, string>): void
}>()

/** 配置项的业务说明（前端知识，后端无从得知）。 */
const OPTION_HINTS: Record<string, string> = {
  site_name: '展示在顶栏与登录页的站点名称',
  site_description: '展示在首页顶部的公告内容',
  logo: '图片地址；留空则使用默认标识',
  default_cover: '图片地址；留空则使用前端占位封面',
  allow_register: '关闭后仅管理员可在「用户」标签页创建账号',
  markdown_theme: '正文渲染所用的主题',
  max_upload_size: '单位为字节；修改后立即生效',
  upload_extensions: '逗号分隔；修改后立即生效',
  admin_accounts: '逗号分隔；在此列表中的账号可进入后台',
  export_font: 'PDF 导出使用的中文字体文件路径；留空则按系统常见路径自动探测',
}

/** 本地编辑副本：键 → 值（原始字符串）。 */
const draft = reactive<Record<string, string>>({})

/** 布尔项的本地勾选状态。 */
const boolDraft = reactive<Record<string, boolean>>({})

/** 可编辑的配置项。 */
const editableItems = computed(() => props.items.filter((item) => item.editable))

/** 只读的配置项（存量遗留键）。 */
const readonlyItems = computed(() => props.items.filter((item) => !item.editable))

/** 附件大小上限的展示值（字节 → MB）。 */
const uploadSizeMb = computed(() => {
  const bytes = Number(draft['max_upload_size'])
  if (!Number.isFinite(bytes) || bytes <= 0) {
    return ''
  }
  return Math.round((bytes / 1024 / 1024) * 10) / 10
})

/** 取某配置项的说明文案。 */
function hintOf(key: string): string {
  return OPTION_HINTS[key] ?? ''
}

/** 把布尔值转为后端接受的字符串。 */
function boolToString(value: boolean): string {
  return value ? 'true' : 'false'
}

/** 把字符串解析为布尔值。 */
function stringToBool(value: string | null): boolean {
  return (value ?? '').trim().toLowerCase() === 'true'
}

/** 是否有改动（用于禁用保存按钮）。 */
const hasChanges = computed(() => {
  for (const item of editableItems.value) {
    if (item.value_type === 'bool') {
      if (boolToString(boolDraft[item.option_key] ?? false) !== (item.option_value ?? '')) {
        return true
      }
      continue
    }
    if ((draft[item.option_key] ?? '').trim() !== (item.option_value ?? '').trim()) {
      return true
    }
  }
  return false
})

/** 保存配置。 */
function onSave(): void {
  const values: Record<string, string> = {}
  for (const item of editableItems.value) {
    if (item.value_type === 'bool') {
      const next = boolToString(boolDraft[item.option_key] ?? false)
      if (next !== (item.option_value ?? '')) {
        values[item.option_key] = next
      }
      continue
    }
    const next = (draft[item.option_key] ?? '').trim()
    if (next !== (item.option_value ?? '').trim()) {
      values[item.option_key] = next
    }
  }
  emit('save', values)
}

// 数据到达后重置本地副本（避免残留上一次的值）
watch(
  () => props.items,
  (items) => {
    for (const key of Object.keys(draft)) {
      delete draft[key]
    }
    for (const key of Object.keys(boolDraft)) {
      delete boolDraft[key]
    }
    for (const item of items) {
      draft[item.option_key] = item.option_value ?? ''
      if (item.value_type === 'bool') {
        boolDraft[item.option_key] = stringToBool(item.option_value)
      }
    }
  },
  { immediate: true, deep: true },
)
</script>

<template>
  <div class="pd-admin-options">
    <div v-if="props.loading" class="pd-admin-loading">
      <el-skeleton :rows="8" animated />
    </div>

    <el-form v-else class="pd-admin-form" label-position="top" @submit.prevent="onSave">
      <div class="pd-admin-form-title">站点配置</div>

      <el-form-item v-for="item in editableItems" :key="item.option_key" :label="item.title">
        <!-- 布尔项：开关 -->
        <el-switch v-if="item.value_type === 'bool'" v-model="boolDraft[item.option_key]" />

        <!-- 字符串项：单行输入（logo / default_cover 等是 URL，允许较长文本） -->
        <el-input
          v-else-if="item.value_type === 'string'"
          v-model="draft[item.option_key]"
          :placeholder="item.title"
        />

        <!-- 整数项：数字输入 -->
        <el-input
          v-else-if="item.value_type === 'int'"
          v-model="draft[item.option_key]"
          type="number"
          min="0"
          :placeholder="item.title"
        />

        <!-- 列表项：逗号分隔的文本 -->
        <el-input
          v-else
          v-model="draft[item.option_key]"
          :placeholder="item.title"
        />

        <div v-if="hintOf(item.option_key)" class="pd-admin-hint">{{ hintOf(item.option_key) }}</div>
        <div v-if="item.option_key === 'max_upload_size' && uploadSizeMb" class="pd-admin-hint">
          约 {{ uploadSizeMb }} MB
        </div>
      </el-form-item>

      <el-button
        type="primary"
        :loading="props.busy"
        :disabled="!hasChanges"
        @click="onSave"
      >
        保存配置
      </el-button>
    </el-form>

    <div v-if="readonlyItems.length > 0" class="pd-admin-readonly">
      <div class="pd-admin-form-title">其他配置项（只读）</div>
      <div class="pd-table-scroll">
        <el-table :data="readonlyItems" size="small" stripe>
          <el-table-column prop="option_key" label="键" min-width="180" />
          <el-table-column prop="option_value" label="值" min-width="200">
            <template #default="{ row }: { row: AdminOptionOut }">
              {{ row.option_value ?? '—' }}
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.pd-admin-loading {
  padding: 16px;
  background: var(--pd-bg-card);
  border: 1px solid var(--pd-border);
  border-radius: var(--pd-radius);
}

.pd-admin-form {
  max-width: 720px;
}

.pd-admin-form-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--pd-text);
  margin-bottom: 16px;
}

.pd-admin-hint {
  font-size: 12px;
  color: var(--pd-text-muted);
  margin-top: 6px;
  line-height: 1.5;
}

.pd-admin-readonly {
  margin-top: 32px;
  padding-top: 24px;
  border-top: 1px solid var(--pd-border);
}
</style>
