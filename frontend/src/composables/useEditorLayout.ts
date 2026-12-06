/**
 * 编辑页的布局状态 —— 组合式函数。
 *
 * 从 `EditorView.vue` 拆出来的原因（前端规则 §13）：
 * 「预览栏显示与否」「左侧树折叠与否」「窄屏下预览与编辑器分时显示」
 * 三组开关互相牵连，展开写会让页面文件逼近 300 行上限。
 * 它们都是纯 UI 状态，与文档内容无关，单独成模块更清晰。
 */

import { computed, ref, type ComputedRef, type Ref } from 'vue'

import { useResponsive } from '@/composables/useResponsive'

/** 编辑页的布局状态。 */
export interface EditorLayoutState {
  /** 响应式断点管理器（页面需在卸载时调用 `stop()`）。 */
  responsive: ReturnType<typeof useResponsive>
  /** 是否为窄屏（树抽屉化、预览改为与编辑器切换）。 */
  isMobile: ComputedRef<boolean>
  /** 是否显示预览栏。 */
  previewVisible: Ref<boolean>
  /** 左侧树是否展开（桌面端折叠用；窄屏改为抽屉）。 */
  treeVisible: Ref<boolean>
  /** 移动端侧栏抽屉是否展开（F16）。 */
  mobileTreeOpen: Ref<boolean>
  /**
   * 窄屏下预览与编辑器共用同一区域（分时显示），宽屏下并排显示。
   *
   * 用一个布尔而不是两套模板 —— 内容完全相同，只是摆放方式不同。
   */
  mobileShowPreview: Ref<boolean>
  /** 切换预览。 */
  togglePreview: () => void
  /** 切换左侧树。 */
  toggleTree: () => void
}

/** 创建编辑页的布局状态。 */
export function useEditorLayout(): EditorLayoutState {
  /** 响应式断点（F16）。 */
  const responsive = useResponsive()

  /** 是否为窄屏（树抽屉化、预览改为与编辑器切换）。 */
  const isMobile = computed(() => responsive.isMobile.value)

  /** 是否显示预览栏。 */
  const previewVisible = ref(true)

  /** 左侧树是否展开（桌面端折叠用；窄屏改为抽屉）。 */
  const treeVisible = ref(true)

  /** 移动端侧栏抽屉是否展开（F16）。 */
  const mobileTreeOpen = ref(false)

  /** 窄屏下的「编辑 / 预览」切换。 */
  const mobileShowPreview = ref(false)

  /**
   * 切换预览。
   *
   * 宽屏：预览栏与编辑器并排，按钮控制预览栏显示与否；
   * 窄屏：两者共用同一区域，按钮切换「编辑 / 预览」两种视图。
   */
  function togglePreview(): void {
    if (isMobile.value) {
      mobileShowPreview.value = !mobileShowPreview.value
      return
    }
    previewVisible.value = !previewVisible.value
  }

  /**
   * 切换左侧树。
   *
   * 宽屏：折叠 / 展开常驻侧栏；
   * 窄屏：树已改为抽屉，这里改为打开抽屉。
   */
  function toggleTree(): void {
    if (isMobile.value) {
      mobileTreeOpen.value = true
      return
    }
    treeVisible.value = !treeVisible.value
  }

  return {
    responsive,
    isMobile,
    previewVisible,
    treeVisible,
    mobileTreeOpen,
    mobileShowPreview,
    togglePreview,
    toggleTree,
  }
}
