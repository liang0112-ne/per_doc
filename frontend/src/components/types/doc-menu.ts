/**
 * 文档树节点管理菜单的命令类型。
 *
 * 放在独立文件而不是 `DocActionMenu.vue` 里 ——
 * `<script setup>` 虽然能导出类型，但编译器对其支持有限，
 * 独立成文件更稳妥，也让引用方不必从 .vue 文件里抠类型。
 */

/** 文档管理菜单的命令。 */
export type DocMenuCommand = 'create' | 'rename' | 'remove'
