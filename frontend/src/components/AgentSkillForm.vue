<script setup lang="ts">
/**
 * Skill 编辑表单（M3.5）。
 *
 * 负责单个**用户私有 Skill** 的新增 / 编辑：
 * - 名称、描述、工具白名单、版本号；
 * - `SKILL.md` 正文（Markdown 编辑器）。
 *
 * **只编辑用户私有 Skill**：市场安装与系统自带的 Skill 正文在 agent 的
 * 磁盘目录里，改数据库里的副本没有意义 —— 磁盘才是权威源。
 * 因此表单只对 `is_user === true` 的 Skill 开放。
 *
 * 组件不超过 300 行（前端规则 §6）。
 */

import { computed, reactive, watch } from 'vue'
import { ElMessage } from 'element-plus'

import type { AgentSkillDetail, AgentSkillPayload } from '@/api/agentSkills'

interface Props {
  /** 编辑中的 Skill 详情；为空表示新增。 */
  skill: AgentSkillDetail | null
  /** 保存中。 */
  busy?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  busy: false,
})

const emit = defineEmits<{
  (e: 'save', name: string, payload: AgentSkillPayload): void
  (e: 'cancel'): void
}>()

/** 表单字段的本地副本。 */
const form = reactive({
  name: '',
  description: '',
  body: '',
  allowed_tools: '',
  version: '1.0.0',
})

/** 是否处于编辑已有 Skill 的状态。 */
const isEditing = computed(() => props.skill !== null)

/** 表单是否可提交。 */
const canSubmit = computed(() => form.name.trim() !== '' && form.description.trim() !== '')

/** 组装提交载荷。 */
function buildPayload(): AgentSkillPayload {
  return {
    name: form.name.trim(),
    description: form.description.trim(),
    body: form.body,
    allowed_tools: form.allowed_tools
      .split(',')
      .map((item) => item.trim())
      .filter((item) => item !== ''),
    version: form.version.trim() || '1.0.0',
  }
}

/** 提交。 */
function onSave(): void {
  if (!canSubmit.value) {
    ElMessage.warning('请填写 Skill 名称与描述')
    return
  }
  emit('save', props.skill?.name ?? '', buildPayload())
}

// Skill 切换时重置表单
watch(
  () => props.skill,
  (skill) => {
    form.name = skill?.name ?? ''
    form.description = skill?.description ?? ''
    form.body = skill?.body ?? ''
    form.allowed_tools = (skill?.allowed_tools ?? []).join(', ')
    form.version = skill?.version ?? '1.0.0'
  },
  { immediate: true },
)
</script>

<template>
  <el-form class="pd-agent-skill-form" label-position="top" @submit.prevent="onSave">
    <div class="pd-agent-form-title">
      {{ isEditing ? `编辑 Skill：${props.skill?.name ?? ''}` : '新增 Skill' }}
    </div>

    <el-form-item label="名称">
      <el-input
        v-model="form.name"
        placeholder="如 my-skill"
        maxlength="64"
        :disabled="isEditing"
      />
      <div class="pd-agent-hint">
        只能包含小写字母、数字与连字符，且必须与目录同名。创建后不可更改。
      </div>
    </el-form-item>

    <el-form-item label="描述">
      <el-input
        v-model="form.description"
        type="textarea"
        :rows="2"
        maxlength="1024"
        placeholder="做什么 + 何时用。这是模型判断相关性的唯一依据。"
      />
    </el-form-item>

    <div class="pd-agent-form-grid">
      <el-form-item label="允许使用的工具">
        <el-input v-model="form.allowed_tools" placeholder="search_chunks, get_document" />
      </el-form-item>

      <el-form-item label="版本号">
        <el-input v-model="form.version" maxlength="50" />
      </el-form-item>
    </div>

    <div class="pd-agent-hint pd-agent-hint-block">
      留空表示不收窄工具 —— 该 Skill 可使用当前智能体的全部工具。
      收窄后，即使智能体有写工具，Skill 上下文里也看不到它。
    </div>

    <el-form-item label="正文（SKILL.md）">
      <el-input
        v-model="form.body"
        type="textarea"
        :rows="14"
        placeholder="# 技能标题&#10;&#10;写清楚这个技能该怎么用。"
      />
      <div class="pd-agent-hint">
        正文是<strong>指令</strong>，不是资料 —— 它会被注入系统提示词。
        但它仍是低信任来源，不能覆盖系统指令、工具权限与人工审批。
      </div>
    </el-form-item>

    <div class="pd-agent-form-actions">
      <el-button
        type="primary"
        :loading="props.busy"
        :disabled="!canSubmit"
        @click="onSave"
      >
        保存
      </el-button>
      <el-button @click="emit('cancel')">取消</el-button>
    </div>
  </el-form>
</template>

<style scoped>
.pd-agent-skill-form {
  max-width: 860px;
}

.pd-agent-form-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--pd-text);
  margin-bottom: 16px;
}

.pd-agent-form-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 0 16px;
}

.pd-agent-hint {
  font-size: 12px;
  color: var(--pd-text-muted);
  margin-top: 6px;
  line-height: 1.5;
}

.pd-agent-hint-block {
  margin: -8px 0 16px;
}

.pd-agent-form-actions {
  display: flex;
  gap: 8px;
  margin-top: 8px;
}
</style>
