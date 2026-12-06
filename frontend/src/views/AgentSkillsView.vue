<script setup lang="ts">
/**
 * Skills 管理页（M3.5）。
 *
 * 三块能力：
 * 1. **Skill 列表** —— 系统自带 / 市场安装 / 用户私有三类，按来源分组展示；
 * 2. **新建 / 编辑** —— 用户私有 Skill 的正文在线编辑，保存后**立即可用**；
 * 3. **从 URL 安装** —— 市场下载，走 8 项安全校验，失败不留残留。
 *
 * 准入：与后台其它页一致 —— 需登录 + 在管理员白名单中（`requiresAdmin`）。
 * 前端只与 per_doc 交互，不直连 agent 服务（边界规则 A5）。
 *
 * **页面层只做编排**：取数与写操作在 `useAgentSkills`，提示在组件内。
 */

import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import AgentSkillForm from '@/components/AgentSkillForm.vue'
import PageHeader from '@/components/PageHeader.vue'
import SiteHeader from '@/components/SiteHeader.vue'
import { useAgentSkills } from '@/composables/useAgentSkills'
import type { AgentSkill, AgentSkillPayload } from '@/api/agentSkills'

const skills = useAgentSkills()

/** 是否无权限（后端返回 401 / 403）。 */
const noPermission = ref(false)

/** 安装面板的表单。 */
const installForm = ref({
  url: '',
  scope: 'common',
  replace: false,
})

/** 来源标签的中文名。 */
const SOURCE_LABELS: Record<string, string> = {
  builtin: '系统自带',
  market: '市场安装',
  user: '用户私有',
}

/** 来源标签的类型。 */
const SOURCE_TYPES: Record<string, 'info' | 'success' | 'warning'> = {
  builtin: 'info',
  market: 'success',
  user: 'warning',
}

/** 是否为权限错误。 */
function isPermissionError(status: number): boolean {
  return status === 401 || status === 403
}

/** 加载 Skill 列表。 */
async function loadSkills(): Promise<void> {
  await skills.loadSkills()
  if (isPermissionError(skills.errorStatus.value)) {
    noPermission.value = true
  }
}

/** 打开一个 Skill 的详情（进入编辑态）。 */
async function onOpen(skill: AgentSkill): Promise<void> {
  if (!skill.is_user) {
    ElMessage.info('系统自带与市场安装的 Skill 正文在智能体服务的磁盘目录里，不可在线编辑')
    return
  }
  const ok = await skills.openSkill(skill.name)
  if (!ok) {
    ElMessage.error(skills.error.value || 'Skill 详情加载失败')
  }
}

/** 保存（新建或修改）。 */
async function onSave(name: string, payload: AgentSkillPayload): Promise<void> {
  const ok = name
    ? await skills.updateSkill(name, payload)
    : await skills.createSkill(payload)
  if (!ok) {
    ElMessage.error(skills.error.value || 'Skill 保存失败')
    return
  }
  ElMessage.success('Skill 已保存，对话中立即可用')
}

/** 删除一个 Skill。 */
async function onRemove(skill: AgentSkill): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确定删除 Skill「${skill.name}」？删除后智能体将不再使用它。`,
      '删除确认',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  const ok = await skills.removeSkill(skill.name)
  if (!ok) {
    ElMessage.error(skills.error.value || 'Skill 删除失败')
    return
  }
  ElMessage.success('Skill 已删除')
}

/** 只校验不上传（预览）。 */
async function onValidate(): Promise<void> {
  if (!installForm.value.url.trim()) {
    ElMessage.warning('请填写下载地址')
    return
  }
  const result = await skills.validate(installForm.value.url.trim())
  if (!result) {
    ElMessage.error(skills.error.value || 'Skill 校验失败')
    return
  }
  if (!result.ok) {
    ElMessage.warning('校验未通过，请查看下方的问题列表')
    return
  }
  ElMessage.success(`校验通过：${result.name}（${result.file_count} 个文件）`)
}

/** 从 URL 安装。 */
async function onInstall(): Promise<void> {
  if (!installForm.value.url.trim()) {
    ElMessage.warning('请填写下载地址')
    return
  }
  const ok = await skills.install(
    installForm.value.url.trim(),
    installForm.value.scope,
    installForm.value.replace,
  )
  if (!ok) {
    ElMessage.error(skills.error.value || 'Skill 安装失败')
    return
  }
  ElMessage.success('安装成功，技能已立即可用')
  installForm.value.url = ''
  skills.validateResult.value = null
}

onMounted(loadSkills)
</script>

<template>
  <div class="pd-agent-skills">
    <SiteHeader :show-search="false" />

    <div class="pd-container pd-agent-skills-container">
      <PageHeader
        title="Skills 管理"
        description="编写自己的技能、从市场安装；所有技能统一走同一套格式与校验"
      />

      <el-alert
        v-if="noPermission"
        class="pd-agent-no-permission"
        type="warning"
        :closable="false"
        title="没有后台管理权限"
        description="此页面仅对管理员账号白名单开放。若你确实是管理员，请联系站点维护者把你的账号加入白名单。"
        show-icon
      />

      <template v-else>
        <!-- 列表 -->
        <div class="pd-agent-section">
          <div class="pd-agent-section-head">
            <div class="pd-agent-section-title">Skill 列表</div>
            <el-button type="primary" @click="skills.startCreate()">新增 Skill</el-button>
          </div>

          <el-alert
            class="pd-agent-tip"
            type="info"
            :closable="false"
            title="三种来源，同一套运行方式"
            description="系统自带、市场安装与用户私有使用完全相同的 Skill 包格式。装进去之后，智能体看到的 Skill 没有区别。"
            show-icon
          />

          <div v-if="skills.loading.value" class="pd-agent-loading">
            <el-skeleton :rows="4" animated />
          </div>

          <el-table v-else :data="skills.skills.value" size="small" stripe>
            <el-table-column prop="name" label="名称" min-width="160" />
            <el-table-column prop="description" label="描述" min-width="240" show-overflow-tooltip />
            <el-table-column label="来源" width="120">
              <template #default="{ row }: { row: AgentSkill }">
                <el-tag :type="SOURCE_TYPES[row.source] ?? 'info'" size="small">
                  {{ SOURCE_LABELS[row.source] ?? row.source }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="scope" label="范围" width="110" />
            <el-table-column label="操作" width="170" fixed="right">
              <template #default="{ row }: { row: AgentSkill }">
                <el-button link type="primary" @click="onOpen(row)">查看</el-button>
                <el-button link type="danger" @click="onRemove(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
        </div>

        <!-- 编辑器 -->
        <div v-if="skills.creating.value || skills.editing.value" class="pd-agent-section">
          <AgentSkillForm
            :skill="skills.editing.value"
            :busy="skills.busy.value"
            @save="onSave"
            @cancel="skills.cancelEdit()"
          />
        </div>

        <!-- 市场安装 -->
        <div class="pd-agent-section">
          <div class="pd-agent-section-title">从市场安装</div>

          <el-alert
            class="pd-agent-tip"
            type="warning"
            :closable="false"
            title="安装前会经过 8 项安全校验"
            description="路径穿越、危险代码、压缩炸弹、超大文件等都会被拒绝；校验不通过时磁盘上不会留下任何残留。"
            show-icon
          />

          <el-form label-position="top" @submit.prevent="onInstall">
            <el-form-item label="下载地址">
              <el-input
                v-model="installForm.url"
                placeholder="https://github.com/user/repo 或任意 ZIP / TAR.GZ / SKILL.md 地址"
                maxlength="1000"
              />
              <div class="pd-agent-hint">
                支持 GitHub 仓库地址（自动转成 ZIP）、任意 ZIP / TAR.GZ 压缩包、以及单个 SKILL.md 文件。
              </div>
            </el-form-item>

            <div class="pd-agent-form-grid">
              <el-form-item label="安装到">
                <el-input v-model="installForm.scope" placeholder="common" maxlength="64" />
                <div class="pd-agent-hint">
                  common 是公共池（所有智能体可引用）；填智能体名则只有该智能体可用。
                </div>
              </el-form-item>

              <el-form-item label="覆盖同名 Skill">
                <el-switch v-model="installForm.replace" />
              </el-form-item>
            </div>

            <div class="pd-agent-form-actions">
              <el-button
                type="primary"
                :loading="skills.installing.value"
                @click="onInstall"
              >
                安装
              </el-button>
              <el-button :loading="skills.installing.value" @click="onValidate">
                只校验
              </el-button>
            </div>
          </el-form>

          <div v-if="skills.validateResult.value" class="pd-agent-validate">
            <el-alert
              :type="skills.validateResult.value.ok ? 'success' : 'error'"
              :closable="false"
              :title="
                skills.validateResult.value.ok
                  ? `校验通过：${skills.validateResult.value.name}`
                  : '校验未通过'
              "
              :description="
                skills.validateResult.value.ok
                  ? `${skills.validateResult.value.file_count} 个文件；描述：${skills.validateResult.value.description}`
                  : ''
              "
              show-icon
            />
            <ul v-if="skills.validateResult.value.issues.length" class="pd-agent-issue-list">
              <li v-for="(issue, index) in skills.validateResult.value.issues" :key="index">
                <code>{{ issue.code }}</code>
                {{ issue.message }}
                <span v-if="issue.path" class="pd-agent-muted">（{{ issue.path }}）</span>
              </li>
            </ul>
          </div>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.pd-agent-skills {
  min-height: 100vh;
  background: var(--pd-bg);
}

.pd-agent-skills-container {
  padding-top: var(--pd-space-3);
}

.pd-agent-no-permission {
  margin-bottom: 16px;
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

.pd-agent-tip {
  margin-bottom: 16px;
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

.pd-agent-form-actions {
  display: flex;
  gap: 8px;
  margin-top: 8px;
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

.pd-agent-validate {
  margin-top: 16px;
}

.pd-agent-issue-list {
  margin: 12px 0 0;
  padding-left: 20px;
  font-size: 13px;
  color: var(--pd-text);
  line-height: 1.8;
}

.pd-agent-issue-list code {
  margin-right: 6px;
  padding: 1px 6px;
  background: var(--pd-bg-card);
  border: 1px solid var(--pd-border);
  border-radius: 4px;
  font-size: 12px;
}

@media (max-width: 768px) {
  .pd-agent-no-permission {
    margin-bottom: 12px;
  }
}
</style>
