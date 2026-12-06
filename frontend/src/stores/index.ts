/**
 * 状态层统一出口。
 *
 * 组件从 `@/stores` 导入需要的 store，不直接 import 具体文件，
 * 便于后续调整模块划分时调用方不受影响。
 */

export { useAppStore, type ThemeName } from './app'
export { useAuthStore } from './auth'
export { useDocumentStore, AUTOSAVE_DEBOUNCE_MS, AUTOSAVE_IDLE_MS } from './document'
export { useSpacesStore, DEFAULT_GROUP_NAME } from './spaces'
export { useAgentStore, type AgentMessage, type AgentMessageRole } from './agent'
