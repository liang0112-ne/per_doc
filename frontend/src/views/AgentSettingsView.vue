<script setup lang="ts">
/**
 * 智能体管理页（AG15 / M1）。
 *
 * 需求 R1 的落地：**管理员在后台改模型 URL/Key，保存后立即生效，
 * 不重启任何进程**。
 *
 * 三个 Tab：
 * 1. **模型档案** —— 增删改查 + 连通性测试（主要交付物）
 * 2. **检索** —— 向量开关 / 切片策略 / Top-K 等（M2 起生效）
 * 3. **智能体 / 记忆 / 沙箱 / 联网搜索** —— 运行参数（M3 起生效）
 *
 * 准入：与后台其它页一致 —— 需登录 + 在管理员白名单中（`requiresAdmin`）。
 * 前端只与 per_doc 交互，不直连 agent 服务（边界规则 A5）。
 *
 * **页面层只做编排**：取数与写操作在 `useAgentSettings`，提示在组件内。
 */

import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'

import AgentModelProfileForm from '@/components/AgentModelProfileForm.vue'
import PageHeader from '@/components/PageHeader.vue'
import SiteHeader from '@/components/SiteHeader.vue'
import { useAgentSettings } from '@/composables/useAgentSettings'
import type { AgentProfile, AgentProfilePayload } from '@/api/agentSettings'

const agent = useAgentSettings()
const router = useRouter()

/** 跳转到 Skills 管理页。 */
function goSkills(): void {
  void router.push({ name: 'agent-skills' })
}

/** 当前 Tab。 */
type TabName = 'profiles' | 'retrieval' | 'runtime'

const activeTab = ref<TabName>('profiles')

/** 是否无权限（后端返回 401 / 403）。 */
const noPermission = ref(false)

/** 正在编辑的档案；为空表示新增。 */
const editingProfile = ref<AgentProfile | null>(null)

/** 表单是否处于「新增」状态。 */
const creating = ref(false)

/** 是否为权限错误。 */
function isPermissionError(status: number): boolean {
  return status === 401 || status === 403
}

/** 加载模型档案。 */
async function loadProfiles(): Promise<void> {
  await agent.loadProfiles()
  if (isPermissionError(agent.errorStatus.value)) {
    noPermission.value = true
  }
}

/** 加载分组配置。 */
async function loadGroups(): Promise<void> {
  await agent.loadGroups()
  if (isPermissionError(agent.errorStatus.value)) {
    noPermission.value = true
  }
}

/** 保存档案。 */
async function onSaveProfile(payload: AgentProfilePayload): Promise<void> {
  const ok = await agent.saveProfile(payload)
  if (!ok) {
    ElMessage.error(agent.error.value || '模型档案保存失败')
    return
  }
  ElMessage.success('模型档案已保存，智能体将在 30 秒内使用新配置')
  creating.value = false
  editingProfile.value = null
}

/** 删除档案。 */
async function onRemoveProfile(profile: AgentProfile): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确定删除模型档案「${profile.name}」？删除后使用该档案的智能体将不可用。`,
      '删除确认',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  const ok = await agent.removeProfile(profile.id)
  if (!ok) {
    ElMessage.error(agent.error.value || '模型档案删除失败')
    return
  }
  ElMessage.success('模型档案已删除')
}

/** 测试已保存档案的连通性。 */
async function onTestSaved(profile: AgentProfile): Promise<void> {
  const result = await agent.testProfile(profile.id)
  if (!result) {
    ElMessage.error(agent.error.value || '连通性测试失败')
    return
  }
  if (result.success) {
    ElMessage.success(`连通正常（${result.latency_ms} ms）`)
  } else {
    ElMessage.warning(result.message || '连通失败')
  }
}

/** 测试草稿档案的连通性。 */
async function onTestDraft(payload: AgentProfilePayload): Promise<void> {
  const result = await agent.testDraft(payload)
  if (!result) {
    ElMessage.error(agent.error.value || '连通性测试失败')
    return
  }
  if (result.success) {
    ElMessage.success(`连通正常（${result.latency_ms} ms）`)
  } else {
    ElMessage.warning(result.message || '连通失败')
  }
}

/** 开始新增。 */
function onCreate(): void {
  creating.value = true
  editingProfile.value = null
}

/** 开始编辑。 */
function onEdit(profile: AgentProfile): void {
  creating.value = false
  editingProfile.value = profile
}

/** 取消编辑。 */
function onCancelEdit(): void {
  creating.value = false
  editingProfile.value = null
}

/** 检索分组的本地编辑副本。 */
const retrievalDraft = ref<Record<string, unknown>>({})

/** 检索分组的字段说明（前端知识，后端只声明类型）。 */
const RETRIEVAL_FIELDS: Array<{
  key: string
  label: string
  type: 'bool' | 'int' | 'float' | 'text' | 'list' | 'secret'
  hint?: string
}> = [
  { key: 'enable_vector', label: '启用向量检索', type: 'bool', hint: '关闭后退回纯 BM25 关键词检索' },
  { key: 'embedding_provider', label: '嵌入提供方', type: 'text', hint: 'local 或 openai_compat' },
  { key: 'embedding_model', label: '嵌入模型', type: 'text' },
  { key: 'embedding_base_url', label: '嵌入 API 地址', type: 'text', hint: 'openai_compat 提供方必填，如 https://api.siliconflow.cn/v1' },
  {
    key: 'embedding_api_key',
    label: '嵌入 API Key',
    type: 'secret',
    hint: '加密存储；留空或保持 **** 开头的脱敏值即表示不修改',
  },
  { key: 'chunk_strategy', label: '切片策略', type: 'text', hint: 'structure / fixed / separator / heading' },
  { key: 'chunk_size', label: '切片长度', type: 'int' },
  { key: 'chunk_overlap', label: '切片重叠', type: 'int' },
  { key: 'top_k', label: '召回条数', type: 'int' },
  { key: 'rrf_k', label: 'RRF 平滑常数', type: 'int' },
  {
    key: 'vector_index_max_mb',
    label: '向量索引内存上限（MB）',
    type: 'int',
    hint: '超出后自动淘汰最旧的向量，语义召回范围会缩小（关键词检索不受影响）',
  },
]

/** 智能体运行分组的字段说明。 */
const RUNTIME_FIELDS: Array<{
  key: string
  label: string
  type: 'bool' | 'int' | 'text'
  hint?: string
}> = [
  { key: 'write_mode_default', label: '写模式默认', type: 'text', hint: 'auto / manual / mixed' },
  { key: 'approval_ttl', label: '审批超时（秒）', type: 'int' },
  { key: 'max_tool_steps', label: '单轮工具调用上限', type: 'int' },
  { key: 'max_model_calls', label: '单轮模型调用上限', type: 'int' },
  { key: 'max_context_documents', label: '最大上下文文档数', type: 'int' },
]

/** 智能体运行分组的本地编辑副本。 */
const runtimeDraft = ref<Record<string, unknown>>({})

/** 沙箱分组的本地编辑副本。 */
const sandboxDraft = ref<Record<string, unknown>>({})

/** 沙箱分组的字段说明。 */
const SANDBOX_FIELDS: Array<{ key: string; label: string; type: 'bool' | 'int' }> = [
  { key: 'enabled', label: '启用沙箱', type: 'bool' },
  { key: 'timeout', label: '脚本超时（秒）', type: 'int' },
  { key: 'max_memory_mb', label: '内存上限（MB）', type: 'int' },
  { key: 'max_output_bytes', label: '输出上限（字节）', type: 'int' },
]

/** 联网搜索分组的本地编辑副本。 */
const webSearchDraft = ref<Record<string, unknown>>({})

/** 联网搜索分组的字段说明。 */
const WEB_SEARCH_FIELDS: Array<{
  key: string
  label: string
  type: 'text' | 'int' | 'secret'
  hint?: string
}> = [
  { key: 'provider', label: '搜索后端', type: 'text' },
  {
    key: 'external_api_key',
    label: '外部搜索 API Key',
    type: 'secret',
    hint: '加密存储；留空或保持 **** 开头的脱敏值即表示不修改',
  },
  { key: 'timeout', label: '搜索超时（秒）', type: 'int' },
  { key: 'max_calls', label: '单轮调用上限', type: 'int' },
]

/** 分组数据到达后重置本地副本。 */
function resetDrafts(): void {
  retrievalDraft.value = { ...(agent.groups.value.retrieval ?? {}) }
  runtimeDraft.value = { ...(agent.groups.value.agent ?? {}) }
  sandboxDraft.value = { ...(agent.groups.value.sandbox ?? {}) }
  webSearchDraft.value = { ...(agent.groups.value.web_search ?? {}) }
}

/** 保存某个分组。 */
async function onSaveGroup(
  group: string,
  values: Record<string, unknown>,
): Promise<void> {
  const ok = await agent.saveGroup(group, values)
  if (!ok) {
    ElMessage.error(agent.error.value || '智能体配置保存失败')
    return
  }
  ElMessage.success('配置已保存')
}

onMounted(async () => {
  await loadProfiles()
  if (noPermission.value) {
    return
  }
  await loadGroups()
  resetDrafts()
})
</script>

<template>
  <div class="pd-agent-settings">
    <SiteHeader :show-search="false" />

    <div class="pd-container pd-agent-settings-container">
      <PageHeader
        title="智能体管理"
        description="模型档案、检索策略与运行参数；保存后免重启生效"
      >
        <template #extra>
          <el-button link type="primary" @click="goSkills">Skills 管理 →</el-button>
        </template>
      </PageHeader>

      <el-alert
        v-if="noPermission"
        class="pd-agent-no-permission"
        type="warning"
        :closable="false"
        title="没有后台管理权限"
        description="此页面仅对管理员账号白名单开放。若你确实是管理员，请联系站点维护者把你的账号加入白名单。"
        show-icon
      />

      <el-alert
        v-else-if="!agent.hasActiveProfile.value"
        class="pd-agent-no-permission"
        type="info"
        :closable="false"
        title="尚未配置可用的模型档案"
        description="智能体无法调用模型。请先在「模型档案」里新增一个档案，填入端点地址、模型名与 API Key，并勾选「启用」。"
        show-icon
      />

      <el-tabs v-else v-model="activeTab" class="pd-agent-tabs">
        <!-- 模型档案 -->
        <el-tab-pane label="模型档案" name="profiles">
          <div class="pd-agent-section">
            <div class="pd-agent-section-head">
              <div class="pd-agent-section-title">档案列表</div>
              <el-button type="primary" @click="onCreate">新增档案</el-button>
            </div>

            <div v-if="agent.profilesLoading.value" class="pd-agent-loading">
              <el-skeleton :rows="4" animated />
            </div>

            <el-table v-else :data="agent.profiles.value" size="small" stripe>
              <el-table-column prop="name" label="名称" min-width="160" />
              <el-table-column prop="model" label="模型" min-width="140" />
              <el-table-column prop="base_url" label="端点" min-width="220" show-overflow-tooltip />
              <el-table-column label="Key" width="110">
                <template #default="{ row }: { row: AgentProfile }">
                  <span v-if="row.has_api_key">{{ row.api_key_masked }}</span>
                  <span v-else class="pd-agent-muted">未配置</span>
                </template>
              </el-table-column>
              <el-table-column label="状态" width="150">
                <template #default="{ row }: { row: AgentProfile }">
                  <el-tag v-if="row.is_default" type="success" size="small">默认</el-tag>
                  <el-tag v-if="!row.is_active" type="info" size="small">已停用</el-tag>
                  <el-tag v-else-if="!row.is_default" type="primary" size="small">启用</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="230" fixed="right">
                <template #default="{ row }: { row: AgentProfile }">
                  <el-button link type="primary" @click="onEdit(row)">编辑</el-button>
                  <el-button
                    link
                    type="primary"
                    :loading="agent.testingId.value === row.id"
                    @click="onTestSaved(row)"
                  >
                    测试
                  </el-button>
                  <el-button link type="danger" @click="onRemoveProfile(row)">删除</el-button>
                </template>
              </el-table-column>
            </el-table>
          </div>

          <div v-if="creating || editingProfile" class="pd-agent-section">
            <AgentModelProfileForm
              :profile="editingProfile"
              :busy="agent.busy.value"
              :testing-id="agent.testingId.value"
              @save="onSaveProfile"
              @test="onTestDraft"
              @cancel="onCancelEdit"
            />
          </div>
        </el-tab-pane>

        <!-- 检索配置 -->
        <el-tab-pane label="检索" name="retrieval">
          <div class="pd-agent-section">
            <div class="pd-agent-section-title">检索与切片</div>
            <el-form label-position="top" @submit.prevent="onSaveGroup('retrieval', retrievalDraft)">
              <div class="pd-agent-form-grid">
                <el-form-item
                  v-for="field in RETRIEVAL_FIELDS"
                  :key="field.key"
                  :label="field.label"
                >
                  <el-switch
                    v-if="field.type === 'bool'"
                    v-model="(retrievalDraft as Record<string, boolean>)[field.key]"
                  />
                  <el-input-number
                    v-else-if="field.type === 'int'"
                    v-model="(retrievalDraft as Record<string, number>)[field.key]"
                    :min="0"
                  />
                  <el-input
                    v-else-if="field.type === 'secret'"
                    v-model="(retrievalDraft as Record<string, string>)[field.key]"
                    type="password"
                    show-password
                    placeholder="未配置"
                    clearable
                  />
                  <el-input
                    v-else
                    v-model="(retrievalDraft as Record<string, string>)[field.key]"
                  />
                  <div v-if="field.hint" class="pd-agent-hint">{{ field.hint }}</div>
                </el-form-item>
              </div>
              <el-button type="primary" :loading="agent.busy.value" @click="onSaveGroup('retrieval', retrievalDraft)">
                保存检索配置
              </el-button>
            </el-form>
          </div>
        </el-tab-pane>

        <!-- 运行配置 -->
        <el-tab-pane label="运行参数" name="runtime">
          <div class="pd-agent-section">
            <div class="pd-agent-section-title">智能体运行</div>
            <el-form label-position="top" @submit.prevent="onSaveGroup('agent', runtimeDraft)">
              <div class="pd-agent-form-grid">
                <el-form-item
                  v-for="field in RUNTIME_FIELDS"
                  :key="field.key"
                  :label="field.label"
                >
                  <el-input-number
                    v-if="field.type === 'int'"
                    v-model="(runtimeDraft as Record<string, number>)[field.key]"
                    :min="0"
                  />
                  <el-input
                    v-else
                    v-model="(runtimeDraft as Record<string, string>)[field.key]"
                  />
                  <div v-if="field.hint" class="pd-agent-hint">{{ field.hint }}</div>
                </el-form-item>
              </div>
              <el-button type="primary" :loading="agent.busy.value" @click="onSaveGroup('agent', runtimeDraft)">
                保存运行参数
              </el-button>
            </el-form>
          </div>

          <div class="pd-agent-section">
            <div class="pd-agent-section-title">沙箱</div>
            <el-alert
              type="warning"
              :closable="false"
              title="不建议关闭沙箱"
              description="Skills 附带的脚本一律经沙箱执行。关闭后脚本将在 agent 进程内直接运行，等同于放开任意代码执行权限。"
              show-icon
            />
            <el-form label-position="top" @submit.prevent="onSaveGroup('sandbox', sandboxDraft)">
              <div class="pd-agent-form-grid">
                <el-form-item
                  v-for="field in SANDBOX_FIELDS"
                  :key="field.key"
                  :label="field.label"
                >
                  <el-switch
                    v-if="field.type === 'bool'"
                    v-model="(sandboxDraft as Record<string, boolean>)[field.key]"
                  />
                  <el-input-number
                    v-else
                    v-model="(sandboxDraft as Record<string, number>)[field.key]"
                    :min="0"
                  />
                </el-form-item>
              </div>
              <el-button type="primary" :loading="agent.busy.value" @click="onSaveGroup('sandbox', sandboxDraft)">
                保存沙箱配置
              </el-button>
            </el-form>
          </div>

          <div class="pd-agent-section">
            <div class="pd-agent-section-title">联网搜索</div>
            <el-form label-position="top" @submit.prevent="onSaveGroup('web_search', webSearchDraft)">
              <div class="pd-agent-form-grid">
                <el-form-item
                  v-for="field in WEB_SEARCH_FIELDS"
                  :key="field.key"
                  :label="field.label"
                >
                  <el-input-number
                    v-if="field.type === 'int'"
                    v-model="(webSearchDraft as Record<string, number>)[field.key]"
                    :min="0"
                  />
                  <el-input
                    v-else-if="field.type === 'secret'"
                    v-model="(webSearchDraft as Record<string, string>)[field.key]"
                    type="password"
                    show-password
                    placeholder="未配置"
                    clearable
                  />
                  <el-input
                    v-else
                    v-model="(webSearchDraft as Record<string, string>)[field.key]"
                  />
                  <div v-if="field.hint" class="pd-agent-hint">{{ field.hint }}</div>
                </el-form-item>
              </div>
              <el-button type="primary" :loading="agent.busy.value" @click="onSaveGroup('web_search', webSearchDraft)">
                保存搜索配置
              </el-button>
            </el-form>
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>
  </div>
</template>

<style scoped>
.pd-agent-settings {
  min-height: 100vh;
  background: var(--pd-bg);
}

.pd-agent-settings-container {
  padding-top: var(--pd-space-3);
}

.pd-agent-no-permission {
  margin-bottom: 16px;
}

.pd-agent-tabs {
  margin-top: 8px;
}

.pd-agent-section {
  margin-bottom: 32px;
  padding-bottom: 24px;
  border-bottom: 1px solid var(--pd-border);
}

.pd-agent-section:last-child {
  border-bottom: none;
}

.pd-agent-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}

.pd-agent-section-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--pd-text);
  margin-bottom: 16px;
}

.pd-agent-section-head .pd-agent-section-title {
  margin-bottom: 0;
}

.pd-agent-loading {
  padding: 16px;
  background: var(--pd-bg-card);
  border: 1px solid var(--pd-border);
  border-radius: var(--pd-radius);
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

.pd-agent-muted {
  color: var(--pd-text-muted);
}

@media (max-width: 768px) {
  .pd-agent-no-permission {
    margin-bottom: 12px;
  }
}
</style>
