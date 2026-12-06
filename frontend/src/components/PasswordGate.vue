<script setup lang="ts">
/**
 * 私有文档库访问密码遮罩（§6.5.7）。
 *
 * 游客访问私有库时，后端 `GET /spaces/{key}/access` 返回 `granted: false`，
 * 需要提交密码才能拿到 HttpOnly 的授权 Cookie。
 *
 * 组件只负责收集密码并把结果抛给父组件，不直接调 API（前端规则 §4.1）。
 */

import { ref } from 'vue'

interface Props {
  /** 文档库名称。 */
  spaceName: string
  /** 是否正在校验。 */
  loading?: boolean
  /** 错误信息；为空表示无错误。 */
  error?: string
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
  error: '',
})

const emit = defineEmits<{
  (e: 'submit', password: string): void
}>()

/** 密码输入框的内容。 */
const password = ref('')

/** 提交密码。 */
function onSubmit(): void {
  const value = password.value
  if (!value || props.loading) {
    return
  }
  emit('submit', value)
}
</script>

<template>
  <div class="pd-gate">
    <div class="pd-gate-card">
      <el-icon class="pd-gate-icon"><Lock /></el-icon>

      <div class="pd-gate-title">「{{ spaceName }}」需要访问密码</div>
      <div class="pd-gate-desc">该文档库已设为私有，请输入访问密码以查看内容</div>

      <el-input
        v-model="password"
        type="password"
        placeholder="访问密码"
        show-password
        autofocus
        class="pd-gate-input"
        @keyup.enter="onSubmit"
      />

      <div v-if="error" class="pd-gate-error">{{ error }}</div>

      <el-button
        type="primary"
        class="pd-gate-submit"
        :loading="loading"
        :disabled="!password"
        @click="onSubmit"
      >
        解锁
      </el-button>
    </div>
  </div>
</template>

<style scoped>
.pd-gate {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--pd-bg);
  padding: 24px;
  z-index: 10;
}

.pd-gate-card {
  width: 100%;
  max-width: 360px;
  padding: 32px 28px;
  background: var(--pd-bg-card);
  border: 1px solid var(--pd-border);
  border-radius: var(--pd-radius);
  box-shadow: var(--pd-shadow);
  text-align: center;
}

.pd-gate-icon {
  font-size: 36px;
  color: var(--pd-primary);
  margin-bottom: 12px;
}

.pd-gate-title {
  font-size: 16px;
  font-weight: 600;
  color: var(--pd-text);
  margin-bottom: 6px;
}

.pd-gate-desc {
  font-size: 13px;
  color: var(--pd-text-secondary);
  margin-bottom: 20px;
}

.pd-gate-input {
  margin-bottom: 12px;
}

.pd-gate-error {
  font-size: 12px;
  color: var(--pd-danger);
  margin-bottom: 12px;
  text-align: left;
}

.pd-gate-submit {
  width: 100%;
}
</style>
