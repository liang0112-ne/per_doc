/**
 * 组件自测页的演示数据。
 *
 * 抽出来单独成文件的原因：演示数据（差异行、树结构、Markdown 样例）
 * 占了自测页近半的篇幅，与页面逻辑无关，且后续新增组件演示时
 * 数据会持续膨胀（前端规则 §13：单文件不超过 300 行）。
 */

import type { DiffLineOut, TreeNodeOut } from '@/api'

/** 差异演示模式。 */
export type DiffMode = 'mixed' | 'empty' | 'insert-only'

/** 混合差异样例。 */
export const MIXED_LINES: DiffLineOut[] = [
  { kind: 'equal', content: '# 标题', old_line: 1, new_line: 1 },
  { kind: 'delete', content: '旧的第一段内容', old_line: 2, new_line: null },
  { kind: 'insert', content: '新的第一段内容', old_line: null, new_line: 2 },
  { kind: 'equal', content: '中间未变的段落', old_line: 3, new_line: 3 },
  { kind: 'insert', content: '新增的第二段', old_line: null, new_line: 4 },
  { kind: 'equal', content: '', old_line: 4, new_line: 5 },
]

/** 完全一致的差异样例。 */
export const EMPTY_LINES: DiffLineOut[] = []

/** 仅新增的差异样例。 */
export const INSERT_ONLY_LINES: DiffLineOut[] = [
  { kind: 'insert', content: '只有新增内容', old_line: null, new_line: 1 },
]

/**
 * 文档树演示数据。
 *
 * 结构：
 * ```
 * 接口说明
 * ├─ 用户登录
 * └─ 用户注册
 * 数据字典
 * └─ 订单表
 * ```
 */
export const TREE_NODES: TreeNodeOut[] = [
  {
    document_id: 2,
    document_name: '接口说明',
    identify: 'api',
    parent_id: 1,
    order_sort: 1,
    is_open: 1,
    is_dir: true,
    version: 1,
    children: [
      {
        document_id: 4,
        document_name: '用户登录',
        identify: 'login',
        parent_id: 2,
        order_sort: 1,
        is_open: 0,
        is_dir: false,
        version: 1,
        children: [],
      },
      {
        document_id: 5,
        document_name: '用户注册',
        identify: 'reg',
        parent_id: 2,
        order_sort: 2,
        is_open: 0,
        is_dir: false,
        version: 1,
        children: [],
      },
    ],
  },
  {
    document_id: 3,
    document_name: '数据字典',
    identify: 'dict',
    parent_id: 1,
    order_sort: 2,
    is_open: 1,
    is_dir: true,
    version: 1,
    children: [
      {
        document_id: 6,
        document_name: '订单表',
        identify: 'order',
        parent_id: 3,
        order_sort: 1,
        is_open: 0,
        is_dir: false,
        version: 1,
        children: [],
      },
    ],
  },
]

/**
 * Markdown 演示源码：覆盖标题、表格、代码、任务列表、引用、公式与外链。
 */
export const MARKDOWN_SAMPLE = `# 用户登录

通过账号密码完成身份认证，成功后返回 \`token\` 与用户基础信息。

## 请求参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| \`account\` | string | 是 | 登录账号 |
| \`password\` | string | 是 | 密码，长度 8–32 位 |

## 调用示例

\`\`\`python
def login(account, password):
    return {"account": account, "password": password}
\`\`\`

### 成功响应

- [x] 返回 token
- [ ] 记录操作日志

> 提示：token 需通过 \`Authorization: Bearer\` 传递。

## 公式示例

行内公式 $E=mc^2$，块级公式：

$$
\\int_0^1 x^2 \\, dx = \\frac{1}{3}
$$

## 外链

[示例站点](https://example.com)
`
