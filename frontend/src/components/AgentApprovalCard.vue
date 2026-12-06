<script setup lang="ts">
/**
 * 审批卡片。
 *
 * 智能体要执行写操作时展示，让用户决定「同意 / 改参数 / 拒绝」。
 *
 * **为什么要改参数**：审批人常常不是「同意 / 反对」，
 * 而是「同意，但把标题改成这样」。`edit` 让审批人直接修正，
 * 比驳回重来更省事。
 */

import { computed, onBeforeUnmount, ref } from 'vue'

import AgentApprovalDiff from '@/components/AgentApprovalDiff.vue'
import type { AgentApprovalOut } from '@/api/types'

interface Props {
  /** 待审批条目 */
  approval: AgentApprovalOut
  /** 是否正在提交决策 */
  busy?: boolean
  /**
   * 是否已决策。
   *
   * **为什么要保留卡片而不是直接移除**：用户提交决策后仍应能核对
   * 「我批的到底落库了什么」—— 已决策的卡片展示**权威 diff**，
   * 但不再显示「同意 / 改参数 / 拒绝」按钮（已经决策过了，
   * 再点一次会被后端按幂等忽略）。
   */
  decided?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  busy: false,
  decided: false,
})

const emit = defineEmits<{
  /**
   * 提交决策。
   *
   * 带上 `request_id` —— 卡片自己不关心单号，但父组件需要它
   * 才能知道是哪一条审批被决策了（可能有多个待审批）。
   */
  decide: [
    requestId: string,
    decision: 'approve' | 'edit' | 'reject',
    args?: Record<string, unknown>,
    message?: string,
  ]
}>()

/** 是否处于「编辑参数」模式。 */
const editing = ref(false)

/** 编辑后的参数（JSON 文本）。 */
const editedArgs = ref('')

/** 编辑模式下的参数解析错误。 */
const argsError = ref('')

/**
 * 编辑后的参数对象（解析成功时）。
 *
 * **为什么要单独算**：diff 组件要的是**对象**而不是 JSON 文本 ——
 * 逐字段对比需要结构化的值。解析失败时返回 ``null``，
 * 此时不显示 diff（总不能拿半截 JSON 去比）。
 */
const parsedArgs = computed<Record<string, unknown> | null>(() => {
  if (!editing.value) {
    return null
  }
  try {
    const parsed = JSON.parse(editedArgs.value) as unknown
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      return parsed as Record<string, unknown>
    }
    return null
  } catch {
    return null
  }
})

/**
 * 服务端记录的差异（编辑后批准才有）。
 *
 * **为什么卡片自己也要存一份**：「刷新页面后回看」走的是
 * ``GET /api/agent/approvals``，那里带的是服务端权威 diff；
 * 而「对话过程中挂起」走的是 SSE 事件 —— 事件里没有 diff 字段
 * （那时还没编辑过）。
 */
const recordedDiff = computed(() => props.approval.diff ?? [])

/**
 * 决策状态的展示文本。
 *
 * **为什么要有这个**：已决策的卡片只显示「已批准 / 已按修改后的参数执行 /
 * 已拒绝」，否则用户会以为卡片还没处理完。
 */
const decisionLabel = computed(() => {
  switch (props.approval.decision) {
    case 'approve':
      return '已批准'
    case 'edit':
      return '已按修改后的参数执行'
    case 'reject':
      return '已拒绝'
    default:
      return ''
  }
})

/** 参数的展示文本。 */
const argsText = computed(() => JSON.stringify(props.approval.args ?? {}, null, 2))

/**
 * 操作标题。
 *
 * **为什么优先用人话标签**：卡片上写「create_document」没人看得懂；
 * 后端已经把工具名翻译成「新建文档」，直接用。
 */
const actionTitle = computed(() => {
  return props.approval.action_label || props.approval.tool || '写操作'
})

/**
 * 操作摘要。
 *
 * **为什么要单独显示摘要**：原始参数是一坨 JSON，
 * 审批人真正想看的是「要改哪篇文档、改成什么」。
 */
const summary = computed(() => {
  if (props.approval.preview) {
    return props.approval.preview
  }
  return props.approval.description || ''
})

/** 剩余秒数（每秒递减一次）。 */
const remaining = ref(props.approval.remaining_seconds || 0)

/** 倒计时的定时器句柄。 */
let timer: ReturnType<typeof setInterval> | null = null

/**
 * 是否已过期。
 *
 * **为什么要前端也算一次**：后端返回的是**当时的**剩余秒数，
 * 页面开着不动时它不会自己变 —— 过期后按钮还在，用户点了才报错。
 */
const expired = computed(() => remaining.value <= 0 && props.approval.remaining_seconds > 0)

/** 倒计时文本。 */
const countdown = computed(() => {
  const seconds = remaining.value
  if (seconds <= 0) {
    return '已过期'
  }
  const minutes = Math.floor(seconds / 60)
  const rest = seconds % 60
  if (minutes <= 0) {
    return `${rest} 秒后过期`
  }
  return `${minutes} 分 ${rest} 秒后过期`
})

onBeforeUnmount(() => {
  if (timer !== null) {
    clearInterval(timer)
    timer = null
  }
})

// 组件挂载后启动倒计时
;(function startCountdown(): void {
  if (props.approval.remaining_seconds <= 0) {
    return
  }
  timer = setInterval(() => {
    remaining.value = Math.max(0, remaining.value - 1)
  }, 1000)
})()

/** 进入编辑模式。 */
function startEdit(): void {
  editing.value = true
  editedArgs.value = JSON.stringify(props.approval.args ?? {}, null, 2)
  argsError.value = ''
}

/** 取消编辑。 */
function cancelEdit(): void {
  editing.value = false
  argsError.value = ''
}

/**
 * 提交编辑后的参数。
 *
 * 参数不是合法 JSON 时就地报错，不弹窗 —— 错误就在输入框旁边，
 * 弹窗反而让用户找不回是哪个框错了。
 */
function submitEdit(): void {
  try {
    const parsed = JSON.parse(editedArgs.value) as Record<string, unknown>
    editing.value = false
    emit('decide', props.approval.request_id, 'edit', parsed)
  } catch {
    argsError.value = '参数不是合法的 JSON'
  }
}

/** 提交批准。 */
function approve(): void {
  emit('decide', props.approval.request_id, 'approve')
}

/** 提交拒绝。 */
function reject(): void {
  emit('decide', props.approval.request_id, 'reject')
}
</script>

<template>
  <div class="pd-approval" :class="{ 'is-destructive': props.approval.destructive, 'is-decided': props.decided }">
    <div class="pd-approval-head">
      <el-icon class="pd-approval-icon"><Lock /></el-icon>
      <span class="pd-approval-title">需要确认：{{ actionTitle }}</span>
      <span v-if="props.approval.destructive" class="pd-approval-danger-tag">破坏性操作</span>
      <span v-if="props.decided && decisionLabel" class="pd-approval-decided-tag">
        {{ decisionLabel }}
      </span>
    </div>

    <p v-if="summary" class="pd-approval-desc">{{ summary }}</p>

    <p v-if="props.approval.remaining_seconds > 0" class="pd-approval-countdown">
      {{ countdown }}
    </p>

    <div v-if="editing" class="pd-approval-edit">
      <el-input
        v-model="editedArgs"
        type="textarea"
        :rows="5"
        placeholder="以 JSON 形式填写修改后的参数，如 {&quot;title&quot;: &quot;新标题&quot;}"
      />
      <p v-if="argsError" class="pd-approval-error">{{ argsError }}</p>
      <!-- 编辑中的实时 diff：让用户在点「按此执行」之前就看清改了什么 -->
      <AgentApprovalDiff
        v-if="parsedArgs"
        :original="props.approval.args"
        :draft="parsedArgs"
      />
      <div class="pd-approval-actions">
        <el-button size="small" @click="cancelEdit">取消</el-button>
        <el-button size="small" type="primary" @click="submitEdit">按此执行</el-button>
      </div>
    </div>

    <template v-else>
      <!-- 已决策（编辑后批准）的权威差异 —— 刷新后回看时展示 -->
      <AgentApprovalDiff v-if="recordedDiff.length" :diff="recordedDiff" />
      <details class="pd-approval-detail">
        <summary>查看原始参数</summary>
        <pre class="pd-approval-args">{{ argsText }}</pre>
      </details>
      <!-- 已决策后不再显示按钮 —— 重复提交会被后端按幂等忽略，
           给用户一个「点了没反应」的假象反而更糟 -->
      <div v-if="!props.decided" class="pd-approval-actions">
        <el-button
          size="small"
          type="primary"
          :loading="props.busy"
          :disabled="expired"
          @click="approve"
        >
          同意
        </el-button>
        <el-button size="small" :disabled="props.busy || expired" @click="startEdit">
          改参数
        </el-button>
        <el-button size="small" :disabled="props.busy" @click="reject">拒绝</el-button>
      </div>
    </template>
  </div>
</template>

<style scoped>
.pd-approval {
  margin-top: 12px;
  padding: 12px 14px;
  border: 1px solid var(--pd-warning, #e6a23c);
  border-radius: var(--pd-radius-sm);
  background: var(--pd-warning-light, #fdf6ec);
}

/* 破坏性操作要更醒目 —— 删除会连同后代节点一起删 */
.pd-approval.is-destructive {
  border-color: var(--pd-danger, #f56c6c);
  background: var(--pd-danger-light, #fef0f0);
}

.pd-approval-head {
  display: flex;
  align-items: center;
  gap: 6px;
  font-weight: 600;
  color: var(--pd-text);
}

.pd-approval-icon {
  color: var(--pd-warning, #e6a23c);
}

.pd-approval.is-destructive .pd-approval-icon {
  color: var(--pd-danger, #f56c6c);
}

.pd-approval-danger-tag {
  padding: 1px 6px;
  border-radius: 10px;
  background: var(--pd-danger, #f56c6c);
  color: #fff;
  font-size: 11px;
  font-weight: 500;
}

/* 已决策的卡片：褪成中性色 —— 它不再是「等你决策」的东西 */
.pd-approval.is-decided {
  border-color: var(--pd-border);
  background: var(--pd-bg-card);
}

.pd-approval.is-decided .pd-approval-icon {
  color: var(--pd-text-secondary);
}

.pd-approval-decided-tag {
  padding: 1px 6px;
  border-radius: 10px;
  background: var(--pd-success-light, rgba(46, 161, 33, 0.12));
  color: var(--pd-success, #2ea121);
  font-size: 11px;
  font-weight: 500;
}

.pd-approval-desc {
  margin: 8px 0 0;
  font-size: 13px;
  color: var(--pd-text-secondary);
  white-space: pre-wrap;
}

.pd-approval-countdown {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--pd-text-secondary);
  opacity: 0.8;
}

/* 原始参数默认收起 —— 审批人先看摘要，需要细节再展开 */
.pd-approval-detail {
  margin-top: 10px;
  font-size: 12px;
  color: var(--pd-text-secondary);
}

.pd-approval-detail summary {
  cursor: pointer;
  user-select: none;
}

.pd-approval-args {
  margin: 8px 0 0;
  padding: 8px 10px;
  max-height: 160px;
  overflow: auto;
  border-radius: var(--pd-radius-sm);
  background: var(--pd-bg-subtle, rgba(0, 0, 0, 0.04));
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
}

.pd-approval-edit {
  margin-top: 10px;
}

.pd-approval-error {
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--pd-danger, #f56c6c);
}

.pd-approval-actions {
  display: flex;
  gap: 8px;
  margin-top: 10px;
}
</style>
