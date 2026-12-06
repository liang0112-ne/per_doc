<script setup lang="ts">
/**
 * 模型档案表单（AG15 / M1）。
 *
 * 负责单个模型档案的新增 / 编辑：
 * - 端点地址、模型名、Key、温度、超时等字段；
 * - 「测试连通性」按钮（用草稿值试，不落库）；
 * - 「保存」按钮。
 *
 * **API Key 的处理**：编辑已有档案时，Key 输入框**留空**表示不修改；
 * 下方展示后端返回的脱敏值（`****abcd`）作为提示。
 * 这样用户不会误把脱敏串当成真 Key 存进去。
 *
 * 组件不超过 300 行（前端规则 §6）。
 */

import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'

import type { AgentProfile, AgentProfilePayload, AgentProfileTestResult } from '@/api/agentSettings'

interface Props {
  /** 编辑中的档案；为空表示新增。 */
  profile: AgentProfile | null
  /** 保存中。 */
  busy?: boolean
  /** 正在测试的档案 id。 */
  testingId?: string
}

const props = withDefaults(defineProps<Props>(), {
  busy: false,
  testingId: '',
})

const emit = defineEmits<{
  (e: 'save', payload: AgentProfilePayload): void
  (e: 'test', payload: AgentProfilePayload): void
  (e: 'cancel'): void
  (e: 'test-result', result: AgentProfileTestResult): void
}>()

/** 表单字段的本地副本。 */
const form = reactive({
  name: '',
  base_url: '',
  model: '',
  api_key: '',
  provider: 'openai_compat',
  temperature: 0.3,
  max_tokens: 4096,
  timeout: 60,
  supports_tools: true,
  is_default: false,
  is_active: true,
})

/** 是否有改动。 */
const dirty = ref(false)

/** 展示用的脱敏 Key。 */
const maskedKey = computed(() => props.profile?.api_key_masked ?? '')

/** 是否处于编辑已有档案的状态。 */
const isEditing = computed(() => props.profile !== null)

/** 表单是否可提交。 */
const canSubmit = computed(
  () => form.name.trim() !== '' && form.base_url.trim() !== '' && form.model.trim() !== '',
)

/** 组装提交载荷。 */
function buildPayload(): AgentProfilePayload {
  const payload: AgentProfilePayload = {
    name: form.name.trim(),
    base_url: form.base_url.trim(),
    model: form.model.trim(),
    provider: form.provider,
    temperature: form.temperature,
    max_tokens: form.max_tokens,
    timeout: form.timeout,
    supports_tools: form.supports_tools,
    is_default: form.is_default,
    is_active: form.is_active,
  }
  if (isEditing.value && props.profile) {
    payload.id = props.profile.id
  }
  const key = form.api_key.trim()
  if (key) {
    payload.api_key = key
  }
  return payload
}

/** 提交。 */
function onSave(): void {
  if (!canSubmit.value) {
    ElMessage.warning('请填写名称、端点地址与模型名')
    return
  }
  emit('save', buildPayload())
}

/** 测试连通性。 */
function onTest(): void {
  if (!canSubmit.value) {
    ElMessage.warning('请先填写名称、端点地址与模型名')
    return
  }
  emit('test', buildPayload())
}

// 档案切换时重置表单
watch(
  () => props.profile,
  (profile) => {
    form.name = profile?.name ?? ''
    form.base_url = profile?.base_url ?? ''
    form.model = profile?.model ?? ''
    form.api_key = ''
    form.provider = profile?.provider ?? 'openai_compat'
    form.temperature = profile?.temperature ?? 0.3
    form.max_tokens = profile?.max_tokens ?? 4096
    form.timeout = profile?.timeout ?? 60
    form.supports_tools = profile?.supports_tools ?? true
    form.is_default = profile?.is_default ?? false
    form.is_active = profile?.is_active ?? true
    dirty.value = false
  },
  { immediate: true },
)

watch(
  () => [
    form.name,
    form.base_url,
    form.model,
    form.api_key,
    form.temperature,
    form.max_tokens,
    form.timeout,
    form.supports_tools,
    form.is_default,
    form.is_active,
  ],
  () => {
    dirty.value = true
  },
)
</script>

<template>
  <el-form class="pd-agent-profile-form" label-position="top" @submit.prevent="onSave">
    <div class="pd-agent-form-title">
      {{ isEditing ? `编辑档案：${props.profile?.name ?? ''}` : '新增模型档案' }}
    </div>

    <div class="pd-agent-form-grid">
      <el-form-item label="名称">
        <el-input v-model="form.name" placeholder="如 DeepSeek Chat" maxlength="100" />
      </el-form-item>

      <el-form-item label="模型名">
        <el-input v-model="form.model" placeholder="如 deepseek-chat" maxlength="200" />
      </el-form-item>
    </div>

    <el-form-item label="端点地址">
      <el-input
        v-model="form.base_url"
        placeholder="https://api.deepseek.com/v1"
        maxlength="500"
      />
      <div class="pd-agent-hint">
        OpenAI 兼容端点的基地址，需带 /v1 后缀；末尾斜杠会自动去掉。
      </div>
    </el-form-item>

    <el-form-item label="API Key">
      <el-input
        v-model="form.api_key"
        type="password"
        show-password
        placeholder="留空表示不修改"
        maxlength="500"
      />
      <div class="pd-agent-hint">
        <template v-if="maskedKey">
          已配置（{{ maskedKey }}）。留空即不修改；密文存储，保存后不再回显。
        </template>
        <template v-else>尚未配置。Key 会被加密存储，不会明文落库或回显。</template>
      </div>
    </el-form-item>

    <div class="pd-agent-form-grid">
      <el-form-item label="温度">
        <el-input-number
          v-model="form.temperature"
          :min="0"
          :max="2"
          :step="0.1"
          :precision="1"
        />
      </el-form-item>

      <el-form-item label="最大输出 token">
        <el-input-number v-model="form.max_tokens" :min="1" :max="1000000" :step="256" />
      </el-form-item>

      <el-form-item label="超时（秒）">
        <el-input-number v-model="form.timeout" :min="1" :max="3600" :step="10" />
      </el-form-item>
    </div>

    <div class="pd-agent-form-grid">
      <el-form-item label="支持工具调用">
        <el-switch v-model="form.supports_tools" />
      </el-form-item>

      <el-form-item label="设为默认档案">
        <el-switch v-model="form.is_default" />
      </el-form-item>

      <el-form-item label="启用">
        <el-switch v-model="form.is_active" />
      </el-form-item>
    </div>

    <div class="pd-agent-form-actions">
      <el-button
        type="primary"
        :loading="props.busy"
        :disabled="!canSubmit"
        @click="onSave"
      >
        保存
      </el-button>
      <el-button :loading="props.testingId !== ''" @click="onTest">测试连通性</el-button>
      <el-button @click="emit('cancel')">取消</el-button>
    </div>
  </el-form>
</template>

<style scoped>
.pd-agent-profile-form {
  max-width: 720px;
}

.pd-agent-form-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--pd-text);
  margin-bottom: 16px;
}

.pd-agent-form-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 0 16px;
}

.pd-agent-hint {
  font-size: 12px;
  color: var(--pd-text-muted);
  margin-top: 6px;
  line-height: 1.5;
}

.pd-agent-form-actions {
  display: flex;
  gap: 8px;
  margin-top: 8px;
}
</style>
