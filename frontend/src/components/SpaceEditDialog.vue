<script setup lang="ts">
/**
 * 编辑文档库对话框。
 *
 * 与 `SpaceCreateDialog.vue` 的分工：
 * - 创建对话框管「从零建一个库」；
 * - 本组件管「改一个已存在的库」（改名 / 改描述 / 换分组 / 改可见性 / 换封面）。
 *
 * 关键设计：
 * 1. **按 identify 加载详情** —— 首页卡片拿到的是 `SpaceBrief`（列表项），
 *    后台表格拿到的是 `AdminSpaceOut`（后台列表项），两者字段不全。
 *    本组件只认 `identify`，打开时自己拉一次详情，
 *    因此首页与后台可以共用同一个组件，不必各自维护一份表单。
 * 2. **标识不可改** —— `identify` 是 URL 路径，改了会让所有已分享的链接失效，
 *    因此这里只读展示并提示「创建后不可修改」。
 * 3. **访问密码按需填写** —— 留空表示「不改密码」
 *    （后端 `SpaceUpdate.access_password` 为空即不覆盖已存哈希）。
 *
 * 表单字段与后端 `SpaceUpdate` 契约一一对应。
 */

import { computed, reactive, ref, watch } from 'vue'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'

import { fetchSpace, updateSpace } from '@/api'
import type { SpaceOut } from '@/api/types'

interface Props {
  /** 是否显示对话框。 */
  modelValue: boolean
  /** 待编辑的文档库标识；为空表示尚未指定。 */
  identify: string
}

const props = defineProps<Props>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'saved', space: SpaceOut): void
}>()

/** 表单引用。 */
const formRef = ref<FormInstance>()

/** 提交中。 */
const submitting = ref(false)

/** 详情加载中。 */
const loading = ref(false)

/** 已加载的文档库详情。 */
const detail = ref<SpaceOut | null>(null)

/** 表单数据。 */
const form = reactive({
  spaceName: '',
  description: '',
  groupName: '',
  cover: '',
  isPrivate: false,
  accessPassword: '',
})

/** 是否需要展示密码输入框（私库才需要）。 */
const showPasswordField = computed(() => form.isPrivate)

/** 表单校验规则。 */
const rules: FormRules = {
  spaceName: [{ required: true, message: '请输入文档库名称', trigger: 'blur' }],
  accessPassword: [
    {
      validator: (_rule, value: string, callback: (error?: Error) => void) => {
        // 切到私库时必须给密码；已存在的私库改密码时允许留空（= 不改）
        if (form.isPrivate && !value && detail.value?.is_private !== 1) {
          callback(new Error('私有文档库必须设置访问密码'))
          return
        }
        callback()
      },
      trigger: 'blur',
    },
  ],
}

/** 关闭对话框。 */
function close(): void {
  emit('update:modelValue', false)
}

/** 用文档库详情填充表单。 */
function fillForm(space: SpaceOut): void {
  form.spaceName = space.space_name
  form.description = space.description ?? ''
  form.groupName = space.group_name
  form.cover = space.cover ?? ''
  form.isPrivate = space.is_private === 1
  // 密码不回显（后端只存哈希），每次打开都留空
  form.accessPassword = ''
}

/** 拉取详情并填充表单。 */
async function loadDetail(identify: string): Promise<void> {
  loading.value = true
  try {
    const space = await fetchSpace(identify)
    detail.value = space
    fillForm(space)
    formRef.value?.clearValidate()
  } catch {
    ElMessage.error('文档库详情加载失败')
  } finally {
    loading.value = false
  }
}

// 对话框每次打开都重置，避免上一次编辑的残留输入
watch(
  () => props.modelValue,
  (open) => {
    if (!open) {
      return
    }
    detail.value = null
    formRef.value?.clearValidate()
    if (props.identify) {
      void loadDetail(props.identify)
    }
  },
)

/** 提交修改。 */
async function submit(): Promise<void> {
  if (!formRef.value || !detail.value) {
    return
  }
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) {
    return
  }

  submitting.value = true
  try {
    const updated = await updateSpace(detail.value.identify, {
      space_name: form.spaceName.trim(),
      description: form.description.trim(),
      group_name: form.groupName.trim(),
      cover: form.cover.trim() || null,
      is_private: form.isPrivate ? 1 : 0,
      // 留空表示不改密码：后端对空值不做覆盖
      access_password: form.accessPassword.trim() || null,
    })
    ElMessage.success('文档库已更新')
    close()
    emit('saved', updated)
  } catch {
    // 错误提示已由 http 拦截器 / 后端文案处理
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <el-dialog
    :model-value="props.modelValue"
    title="编辑文档库"
    width="480px"
    @close="close"
  >
    <el-form
      ref="formRef"
      v-loading="loading"
      :model="form"
      :rules="rules"
      label-position="top"
      @submit.prevent="submit"
    >
      <el-form-item label="文档库名称" prop="spaceName">
        <el-input v-model="form.spaceName" placeholder="例如：接口文档" clearable />
      </el-form-item>

      <el-form-item label="访问标识">
        <el-input :model-value="detail?.identify ?? ''" disabled />
        <div class="pd-dialog-hint">标识是文档库在 URL 中的唯一标识，创建后不可修改。</div>
      </el-form-item>

      <el-form-item label="描述" prop="description">
        <el-input
          v-model="form.description"
          type="textarea"
          :rows="3"
          placeholder="一句话说明这个文档库的用途"
        />
      </el-form-item>

      <el-form-item label="所属分组" prop="groupName">
        <el-input v-model="form.groupName" placeholder="留空则归入「默认分组」" clearable />
      </el-form-item>

      <el-form-item label="封面地址" prop="cover">
        <el-input
          v-model="form.cover"
          placeholder="留空则使用站点默认封面"
          clearable
        />
      </el-form-item>

      <el-form-item label="访问权限">
        <el-switch
          v-model="form.isPrivate"
          active-text="需要访问密码"
          inactive-text="公开可读"
        />
        <div v-if="!form.isPrivate" class="pd-dialog-hint">
          改为公开后，已保存的访问密码会被清除。
        </div>
      </el-form-item>

      <el-form-item v-if="showPasswordField" label="访问密码" prop="accessPassword">
        <el-input
          v-model="form.accessPassword"
          type="password"
          :placeholder="detail?.is_private === 1 ? '留空表示不修改密码' : '访客凭此密码进入文档库'"
          show-password
        />
      </el-form-item>
    </el-form>

    <template #footer>
      <el-button @click="close">取消</el-button>
      <el-button type="primary" :loading="submitting" @click="submit">保存</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.pd-dialog-hint {
  font-size: 12px;
  color: var(--pd-text-muted);
  margin-top: 6px;
  line-height: 1.5;
}
</style>
