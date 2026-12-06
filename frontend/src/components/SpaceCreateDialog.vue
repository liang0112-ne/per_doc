<script setup lang="ts">
/**
 * 新建文档库对话框。
 *
 * 只做「表单 + 校验 + 调用 store 建库」，成功后由父组件刷新列表。
 * 表单字段与后端 `SpaceCreate` 契约一一对应（§6.5.9）。
 *
 * 标识规则：留空时后端会从名称自动推导；纯中文名无法转出 ASCII 前缀，
 * 后端会退化为「前缀 + 随机后缀」，故前端不做强制校验。
 */

import { reactive, ref, watch } from 'vue'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'

import { useSpacesStore } from '@/stores/spaces'

interface Props {
  /** 是否显示对话框。 */
  modelValue: boolean
}

const props = defineProps<Props>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'created', identify: string): void
}>()

const spacesStore = useSpacesStore()

/** 表单引用。 */
const formRef = ref<FormInstance>()

/** 提交中。 */
const submitting = ref(false)

/** 表单数据。 */
const form = reactive({
  spaceName: '',
  identify: '',
  description: '',
  groupName: '',
  isPrivate: false,
  accessPassword: '',
})

/** 表单校验规则。 */
const rules: FormRules = {
  spaceName: [{ required: true, message: '请输入文档库名称', trigger: 'blur' }],
  identify: [
    {
      pattern: /^[a-z0-9][a-z0-9-]{0,49}$/,
      message: '标识只能包含小写字母、数字与短横线，且以字母或数字开头',
      trigger: 'blur',
    },
  ],
  accessPassword: [
    {
      validator: (_rule, value: string, callback: (error?: Error) => void) => {
        if (form.isPrivate && !value) {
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

/** 重置表单。 */
function reset(): void {
  form.spaceName = ''
  form.identify = ''
  form.description = ''
  form.groupName = ''
  form.isPrivate = false
  form.accessPassword = ''
  formRef.value?.clearValidate()
}

// 对话框每次打开都重置，避免上一次的残留输入
watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      reset()
    }
  },
)

/** 提交建库。 */
async function submit(): Promise<void> {
  if (!formRef.value) {
    return
  }
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) {
    return
  }

  submitting.value = true
  try {
    const space = await spacesStore.createSpace({
      space_name: form.spaceName.trim(),
      identify: form.identify.trim() || null,
      description: form.description.trim(),
      group_name: form.groupName.trim(),
      is_private: form.isPrivate ? 1 : 0,
      access_password: form.isPrivate ? form.accessPassword : null,
    })
    ElMessage.success('文档库创建成功')
    close()
    emit('created', space.identify)
  } catch {
    // 错误提示已由 http 拦截器 / 后端文案处理（403/404/409 交给调用方，
    // 5xx 与网络错误由拦截器统一提示）
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <el-dialog
    :model-value="modelValue"
    title="新建文档库"
    width="480px"
    @close="close"
  >
    <el-form
      ref="formRef"
      :model="form"
      :rules="rules"
      label-position="top"
      @submit.prevent="submit"
    >
      <el-form-item label="文档库名称" prop="spaceName">
        <el-input v-model="form.spaceName" placeholder="例如：接口文档" clearable />
      </el-form-item>

      <el-form-item label="访问标识" prop="identify">
        <el-input
          v-model="form.identify"
          placeholder="留空则自动生成，例如 api-docs"
          clearable
        />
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

      <el-form-item label="访问权限">
        <el-switch
          v-model="form.isPrivate"
          active-text="需要访问密码"
          inactive-text="公开可读"
        />
      </el-form-item>

      <el-form-item v-if="form.isPrivate" label="访问密码" prop="accessPassword">
        <el-input
          v-model="form.accessPassword"
          type="password"
          placeholder="访客凭此密码进入文档库"
          show-password
        />
      </el-form-item>
    </el-form>

    <template #footer>
      <el-button @click="close">取消</el-button>
      <el-button type="primary" :loading="submitting" @click="submit">创建</el-button>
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
