<script setup lang="ts">
/**
 * 智能体切换入口。
 *
 * **为什么要单独成组件而不是一个下拉框**：切换智能体不是「选个名字」，
 * 是**在两种工作模式之间做选择**：
 *
 * - `kb_qa` —— 只读，只回答问题，**不会碰你的文档**；
 * - `doc_curation` —— 能改文档，会挂起审批等���确认。
 *
 * 只给一个下拉框（`kb_qa` / `doc_curation`）的话，用户根本不知道
 * 选哪个 —— 而选错的代价是「它要改我的东西」。因此这里必须展示
 * **能力标记**与**一句话描述**。
 *
 * **为什么要展示路由判定**：路由层会替用户挑一个智能体
 * （「你的问法像在查资料」→ `kb_qa`）。用户有时会不同意这个判定 ——
 * 方案 §8 的 R9 明确要求「前端显示判定结果并允许一键切换」。
 * 因此这里把判定结果与「改用别的」放在一起，而不是藏在别处。
 *
 * **为什么写成「显式选择」而不是「自动跟随」**：路由判定的结果是
 * **隐式**的，用户可能没注意到「这轮其实换了智能体」。
 * 一旦用户手动选过，后续几轮就**尊重用户的选择**——
 * 路由不该在用户已经表态后继续抢方向盘。
 */

import { computed } from 'vue'

import type { AgentSummaryOut } from '@/api/types'

interface Props {
  /** 可用智能体清单。 */
  agents: AgentSummaryOut[]
  /** 当前选中的智能体名。 */
  modelValue: string
  /**
   * 用户是否**显式**选过智能体。
   *
   * **为什么必须区分「显式」与「展示默认值」**：没显式选过时，
   * 该用哪个智能体由后端的路由层判定。此时下拉框里显示的名字
   * 只是「上轮路由选的那个」—— 标成「自动」才不会让用户误以为
   * 自己一直锁在某个智能体上。
   */
  explicit?: boolean
  /** 本轮的路由判定（智能体名 + 理由）。 */
  routing?: { agent: string; reason: string } | null
  /** 清单是否在加载。 */
  loading?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  explicit: false,
  routing: null,
  loading: false,
})

const emit = defineEmits<{
  /** 用户切换智能体。 */
  (e: 'update:modelValue', value: string): void
}>()

/**
 * 能力标记的展示文案。
 *
 * **为什么 ``write`` 要显式警告**：它是唯一会改用户数据的��力。
 */
const CAPABILITY_LABELS: Record<string, string> = {
  read: '只读',
  write: '可写',
  web: '联网',
}

/** 能力标记列表（带文案与样式类）。 */
function capabilityItems(agent: AgentSummaryOut): Array<{ key: string; label: string }> {
  const capabilities = agent.capabilities ?? []
  return capabilities
    .filter((key) => key in CAPABILITY_LABELS)
    .map((key) => ({ key, label: CAPABILITY_LABELS[key] }))
}

/**
 * 选中项的能力标记。
 *
 * **为什么单独算而不是在模板里找**：下拉框收起时只显示当前选中项，
 * 需要在模板里按名字查一次清单 —— 那会把「找不到」的情况处理得很乱。
 */
const currentCapabilities = computed(() => {
  const agent = props.agents.find((item) => item.name === props.modelValue)
  return agent ? capabilityItems(agent) : []
})

/**
 * 路由判定与当前选择是否一致。
 *
 * **一致时不该提示「改用别的」**：那是多余的噪音。
 */
const routingDiffers = computed(() => {
  if (!props.routing?.agent) {
    return false
  }
  return props.routing.agent !== props.modelValue
})

/** 路由判定的理由文本。 */
const routingReason = computed(() => props.routing?.reason ?? '')

/**
 * 是否有可切换的其它智能体。
 *
 * **为什么只算一个**：当只有一个智能体时，「换用别的」是空的 ——
 * 显示一个没有内容的按钮只会让人困惑。
 */
const alternatives = computed(() =>
  props.agents.filter((item) => item.name !== props.modelValue),
)

/** 切换到某个智能体。 */
function select(name: string): void {
  if (name && name !== props.modelValue) {
    emit('update:modelValue', name)
  }
}
</script>

<template>
  <div class="pd-agent-switch">
    <el-select
      :model-value="props.modelValue"
      class="pd-agent-switch-select"
      placeholder="选择智能体"
      :loading="props.loading"
      @update:model-value="select"
    >
      <el-option
        v-for="item in props.agents"
        :key="item.name"
        :label="item.name"
        :value="item.name"
      >
        <div class="pd-agent-option">
          <div class="pd-agent-option-head">
            <span class="pd-agent-option-name">{{ item.name }}</span>
            <span
              v-for="cap in capabilityItems(item)"
              :key="cap.key"
              class="pd-agent-cap"
              :class="`is-${cap.key}`"
            >{{ cap.label }}</span>
          </div>
          <div v-if="item.description" class="pd-agent-option-desc">
            {{ item.description }}
          </div>
        </div>
      </el-option>
    </el-select>

    <!-- 当前选中项的能力标记 —— 下拉框收起时也要看得见 -->
    <span v-if="currentCapabilities.length" class="pd-agent-switch-caps">
      <span
        v-for="cap in currentCapabilities"
        :key="cap.key"
        class="pd-agent-cap"
        :class="`is-${cap.key}`"
      >{{ cap.label }}</span>
    </span>

    <!-- 路由判定：让用户知道「这轮是谁接的、为什么」 -->
    <span v-if="props.routing?.agent" class="pd-agent-switch-routing">
      <span v-if="!props.explicit" class="pd-agent-switch-auto">自动</span>
      <span class="pd-agent-switch-routing-agent">{{ props.routing.agent }}</span>
      <span v-if="routingReason" class="pd-agent-switch-routing-reason">{{ routingReason }}</span>
    </span>

    <!-- 判定与当前选择不一致时，给一键切换的出口（R9） -->
    <el-dropdown
      v-if="routingDiffers && alternatives.length"
      trigger="click"
      @command="select"
    >
      <el-button text size="small" class="pd-agent-switch-override">
        改用别的
        <el-icon><ArrowDown /></el-icon>
      </el-button>
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item
            v-for="item in alternatives"
            :key="item.name"
            :command="item.name"
          >
            <span class="pd-agent-option-name">{{ item.name }}</span>
            <span
              v-for="cap in capabilityItems(item)"
              :key="cap.key"
              class="pd-agent-cap"
              :class="`is-${cap.key}`"
            >{{ cap.label }}</span>
          </el-dropdown-item>
        </el-dropdown-menu>
      </template>
    </el-dropdown>
  </div>
</template>

<style scoped>
.pd-agent-switch {
  display: flex;
  align-items: center;
  gap: 8px;
}

.pd-agent-switch-select {
  width: 180px;
}

/* 能力标记 —— 三种能力的视觉区分度必须够大 */
.pd-agent-cap {
  display: inline-block;
  padding: 0 6px;
  border-radius: 8px;
  font-size: 11px;
  line-height: 18px;
  white-space: nowrap;
}

.pd-agent-cap.is-read {
  background: var(--pd-primary-light);
  color: var(--pd-primary);
}

.pd-agent-cap.is-write {
  background: var(--pd-warning-light);
  color: var(--pd-warning);
}

.pd-agent-cap.is-web {
  background: var(--pd-success-light);
  color: var(--pd-success);
}

.pd-agent-switch-caps {
  display: inline-flex;
  gap: 4px;
}

/* 路由判定 —— 弱化显示，它是「背景信息」不是「操作对象」 */
.pd-agent-switch-routing {
  display: inline-flex;
  align-items: baseline;
  gap: 4px;
  font-size: 12px;
  color: var(--pd-text-secondary);
}

.pd-agent-switch-routing-agent {
  color: var(--pd-text);
}

/* 「自动」标记 —— 提醒用户「现在这个不是你选的，是路由判的」 */
.pd-agent-switch-auto {
  padding: 0 5px;
  border-radius: 8px;
  background: var(--pd-primary-light);
  color: var(--pd-primary);
  font-size: 11px;
  line-height: 18px;
}

.pd-agent-switch-routing-reason {
  opacity: 0.8;
}

.pd-agent-switch-override {
  padding: 0;
  font-size: 12px;
  color: var(--pd-primary);
}

/* 下拉选项里的两行布局 */
.pd-agent-option {
  padding: 4px 0;
}

.pd-agent-option-head {
  display: flex;
  align-items: center;
  gap: 6px;
}

.pd-agent-option-name {
  font-weight: 600;
  color: var(--pd-text);
}

.pd-agent-option-desc {
  margin-top: 2px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--pd-text-secondary);
  white-space: normal;
}
</style>
