<script setup lang="ts">
/**
 * 移动端侧栏抽屉（F16）。
 *
 * 窄屏（≤768px）下，左侧文档树改为「从左滑出」的抽屉：
 * 桌面端保持原有的常驻侧栏，两种形态共用同一份内容。
 *
 * 之所以用独立组件而不是在页面里写 `position: fixed`：
 * 遮罩、层级、点击空白关闭、ESC 关闭这些交互在每个页面都要用，
 * 抽出来后阅读页与编辑页共用一份实现，不会出现两处行为不一致。
 *
 * 内容通过默认插槽传入；抽屉本身不关心里面是树还是别的什么。
 */

interface Props {
  /** 抽屉是否展开。 */
  modelValue: boolean
  /** 抽屉标题。 */
  title?: string
  /** 遮罩是否可点击关闭。 */
  maskClosable?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  title: '目录',
  maskClosable: true,
})

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'close'): void
}>()

/** 关闭抽屉。 */
function close(): void {
  emit('update:modelValue', false)
  emit('close')
}
</script>

<template>
  <el-drawer
    :model-value="props.modelValue"
    :title="props.title"
    direction="ltr"
    size="82%"
    :mask-closable="props.maskClosable"
    class="pd-mobile-drawer"
    @update:model-value="emit('update:modelValue', $event)"
    @close="close"
  >
    <slot />
  </el-drawer>
</template>

<style scoped>
:deep(.pd-mobile-drawer .el-drawer__body) {
  padding: 0;
  overflow: hidden;
}
</style>
