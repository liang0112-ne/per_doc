/**
 * F8 文档树组件自测脚本。
 *
 * 分两部分：
 * 1. **纯函数测试**（无需后端）：树查找、同级序号计算、环校验、落点判定；
 * 2. **接口联调测试**（需后端）：建库 → 建文档 → 移动 → 校验树结构。
 *
 * 用法：先启动后端，再执行 `npm run check:tree`
 */

import {
  canDrop,
  childrenOf,
  collectAllIds,
  computeOrder,
  findNodeById,
  findNodePath,
  indexTree,
  isDescendantOf,
  parentIdOf,
} from '../src/utils/tree'
import {
  cleanSnippet,
  collectDescendantIds,
  filterRootSearchItems,
  fixDocCount,
  isRootNode,
  stripRootNode,
} from '../src/utils/contract'
import {
  createDocument,
  deleteDocument,
  fetchTree,
  login,
  moveDocument,
  register,
  setApiBase,
  setCsrfToken,
  fetchCsrfToken,
  http,
  createSpace,
  deleteSpace,
} from '../src/api'
import type { SearchItemOut, TreeNodeOut } from '../src/api/types'

import { installCookieJar } from './cookie-jar'
import { grantAdmin } from './admin-bootstrap'

let failed = 0
let passed = 0

function check(name: string, condition: boolean, detail?: string): void {
  if (condition) {
    passed += 1
    console.log(`  PASS  ${name}`)
  } else {
    failed += 1
    console.log(`  FAIL  ${name}${detail ? ` —— ${detail}` : ''}`)
  }
}

/** 构造一棵测试树：
 *
 * ```
 * 1 root(已剥离)
 * ├─ 2 接口说明
 * │  ├─ 4 用户登录
 * │  └─ 5 用户注册
 * └─ 3 数据字典
 *    └─ 6 订单表
 * ```
 */
function buildTree(): TreeNodeOut[] {
  return [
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
}

/** 自测账号。 */
const ACCOUNT = 'treetest'
const PASSWORD = 'treetest1234'
const RUN_ID = Math.random().toString(36).slice(2, 8)

/**
 * 接口联调：建库 → 建文档 → 移动 → 校验树结构 → 清理。
 *
 * 覆盖 F8 的核心写路径：拖拽排序最终落到 `POST .../move`。
 */
async function checkApiFlow(): Promise<void> {
  console.log('\n[接口联调：移动与排序]')

  setApiBase(process.env.PER_DOC_API_BASE || 'http://127.0.0.1:8281/api')
  installCookieJar(http)

  // 登录（账号不存在则先注册）
  const token = (await fetchCsrfToken()).csrf_token
  setCsrfToken(token)
  try {
    await register({
      account: ACCOUNT,
      password: PASSWORD,
      password_confirm: PASSWORD,
      real_name: 'Tree 自测',
    })
    console.log('  INFO  已注册自测账号')
  } catch {
    console.log('  INFO  账号已存在，跳过注册')
  }

  // 自测需要建库 / 建文档 / 拖拽 / 删除等写操作，普通用户只读会被 403 拒绝，
  // 因此把自测账号写进管理员白名单（详见 scripts/admin-bootstrap.ts）。
  try {
    await grantAdmin(ACCOUNT)
  } catch (error) {
    console.warn('  WARN  写入管理员白名单失败，接口联调部分可能被 403 拒绝')
    console.warn(String(error))
  }

  try {
    await login({ account: ACCOUNT, password: PASSWORD, remember: false })
  } catch {
    console.log('  INFO  自测账号不可用，跳过接口联调部分')
    return
  }

  const key = `tree-selftest-${RUN_ID}`
  const space = await createSpace({
    space_name: 'Tree 自测库',
    identify: key,
    group_name: '默认分组',
    is_private: 0,
  })
  check('创建自测文档库', space.identify === key)

  // 建三篇顶层文档
  const docA = await createDocument(key, { document_name: 'A 文档', parent_id: 0 })
  const docB = await createDocument(key, { document_name: 'B 文档', parent_id: 0 })
  const docC = await createDocument(key, { document_name: 'C 文档', parent_id: 0 })
  check('新建三篇顶层文档', docA.document_id > 0 && docB.document_id > 0 && docC.document_id > 0)

  const treeBefore = await fetchTree(key)
  const visibleBefore = stripRootNode(treeBefore.tree)
  // 建库时后端会自动创建一篇「空白文档」，故顶层可见节点为 4 篇
  check('树顶层可见节点为 4 篇（含建库自带的空白文档）', visibleBefore.length === 4)
  check(
    '空白文档排在首位，其后为 A/B/C',
    visibleBefore[0].document_name === '空白文档' &&
      visibleBefore[1].document_name === 'A 文档' &&
      visibleBefore[2].document_name === 'B 文档' &&
      visibleBefore[3].document_name === 'C 文档',
    visibleBefore.map((n) => n.document_name).join('/'),
  )

  // 把 C 移到 A 之前。
  // 后端 `order` 的语义是「在同级（排除自身）列表中的 1-based 插入下标」：
  // 同级为 [空白文档, A, B]，A 的下标为 2，故 order=2 表示插到 A 之前，
  // 最终顺序为 空白 / C / A / B。
  await moveDocument(key, docC.document_id, { parent_id: 0, order: 2 })
  const treeAfter = await fetchTree(key)
  const visibleAfter = stripRootNode(treeAfter.tree)
  check(
    '拖到 A 之前后顺序变为 空白/C/A/B',
    visibleAfter[0].document_name === '空白文档' &&
      visibleAfter[1].document_name === 'C 文档' &&
      visibleAfter[2].document_name === 'A 文档' &&
      visibleAfter[3].document_name === 'B 文档',
    visibleAfter.map((n) => n.document_name).join('/'),
  )

  // 把 C 拖到 B 之后（order = 4）
  await moveDocument(key, docC.document_id, { parent_id: 0, order: 4 })
  const treeMoved = await fetchTree(key)
  const visibleMoved = stripRootNode(treeMoved.tree)
  check(
    '拖到 B 之后后顺序变为 空白/A/B/C',
    visibleMoved[0].document_name === '空白文档' &&
      visibleMoved[1].document_name === 'A 文档' &&
      visibleMoved[2].document_name === 'B 文档' &&
      visibleMoved[3].document_name === 'C 文档',
    visibleMoved.map((n) => n.document_name).join('/'),
  )

  // 把 A 拖进 B 之内（成为 B 的子节点）
  await moveDocument(key, docA.document_id, { parent_id: docB.document_id, order: null })
  const treeNested = await fetchTree(key)
  const visibleNested = stripRootNode(treeNested.tree)
  check('拖入子级后顶层剩 3 篇', visibleNested.length === 3)
  const bNode = findNodeById(visibleNested, docB.document_id)
  check('A 已成为 B 的子节点', bNode?.children.some((c) => c.document_id === docA.document_id) === true)
  check('A 的 order_sort 为 1', bNode?.children[0]?.order_sort === 1)

  // 环校验：把 B 拖进自己的子节点 A 之下 → 后端应拒绝
  let cycleRejected = false
  try {
    await moveDocument(key, docB.document_id, { parent_id: docA.document_id, order: null })
  } catch {
    cycleRejected = true
  }
  check('成环移动被后端拒绝', cycleRejected)

  // 根节点不可删除
  const rootNode = treeNested.tree.find((n) => n.identify === 'root')
  let rootProtected = false
  if (rootNode) {
    try {
      await deleteDocument(key, rootNode.document_id)
    } catch {
      rootProtected = true
    }
  }
  check('根节点受写保护（不可删除）', rootProtected)

  // 删除 C（校验级联与返回值）
  const removed = await deleteDocument(key, docC.document_id)
  check('删除文档返回 removed 数量', removed.removed >= 1)

  // 清理
  await deleteSpace(key)
  check('自测文档库已清理', true)
}

async function main(): Promise<void> {
  console.log('F8 文档树自测\n')

  console.log('[树查找]')
  const tree = buildTree()
  check('按 id 查找顶层节点', findNodeById(tree, 2)?.document_name === '接口说明')
  check('按 id 查找深层节点', findNodeById(tree, 6)?.document_name === '订单表')
  check('查找不存在的 id 返回 null', findNodeById(tree, 999) === null)

  const path = findNodePath(tree, 6)
  check('路径的父级 id 正确', path?.parentId === 3)
  check('路径的同级列表正确', path?.siblings.length === 1)
  check('顶层节点的父级 id 为 0', parentIdOf(tree, 2) === 0)
  check('嵌套节点的父级 id 正确', parentIdOf(tree, 6) === 3)
  check('取子节点列表', childrenOf(tree, 2).length === 2)
  check('取叶子节点的子节点为空', childrenOf(tree, 4).length === 0)

  const index = indexTree(tree)
  check('索引包含全部节点', index.size === 5)
  check('索引可按 id 取节点', index.get(6)?.document_name === '订单表')

  check('收集全部 id', collectAllIds(tree).length === 5)
  check('收集后代 id', collectDescendantIds(tree[0]).length === 2)

  console.log('\n[环校验]')
  check('拖到自己身上不合法', canDrop(tree, 2, 2, 'inside') === false)
  check('拖进自己的直接子节点不合法', canDrop(tree, 2, 4, 'inside') === false)
  check('拖进自己的深层后代不合法', canDrop(tree, 3, 6, 'inside') === false)
  check('拖到别的分支合法', canDrop(tree, 2, 6, 'inside') === true)
  check('拖到兄弟节点之前合法', canDrop(tree, 2, 3, 'before') === true)
  check('目标不存在时不合法', canDrop(tree, 2, 999, 'inside') === false)
  check(
    'isDescendantOf 判定正确',
    isDescendantOf(tree[0], 5) === true && isDescendantOf(tree[0], 6) === false,
  )

  console.log('\n[同级序号计算]')
  const topSiblings = tree
  // 拖动 3（第二个顶层节点）到 2 之前 → 序号 1
  check('拖到首节点之前 → 序号 1', computeOrder(topSiblings, 2, 'before', 3) === 1)
  // 拖动 2（第一个顶层节点）到 3 之后 → 序号 2
  check('拖到末节点之后 → 序号 2', computeOrder(topSiblings, 3, 'after', 2) === 2)
  // 拖动 4 到 5 之前 → 序号 1
  const childSiblings = childrenOf(tree, 2)
  check('拖到同级首节点之前 → 序号 1', computeOrder(childSiblings, 4, 'before', 5) === 1)
  // 拖动 4 到 5 之后 → 序号 2
  check('拖到同级末节点之后 → 序号 2', computeOrder(childSiblings, 5, 'after', 4) === 2)
  // 排除被拖动节点自身：拖动 2 到 3 之前，同级只剩 3 → 序号 1
  check('排除被拖动节点后序号不偏移', computeOrder(topSiblings, 3, 'before', 2) === 1)

  console.log('\n[契约口径修正]')
  check('识别根节点', isRootNode({ identify: 'root' }) === true)
  check('普通节点不是根节点', isRootNode({ identify: 'doc-1' }) === false)
  check('文档数修正减 1', fixDocCount(3) === 2)
  check('文档数修正不会出现负数', fixDocCount(0) === 0)

  const withRoot: TreeNodeOut[] = [
    {
      document_id: 1,
      document_name: 'root',
      identify: 'root',
      parent_id: 0,
      order_sort: 0,
      is_open: 1,
      is_dir: true,
      version: 1,
      children: buildTree(),
    },
  ]
  check('剥离根节点后返回其子节点', stripRootNode(withRoot).length === 2)
  check('剥离根节点幂等', stripRootNode(stripRootNode(withRoot)).length === 2)
  check('无根节点时返回原树', stripRootNode(tree).length === 2)

  const searchItems: SearchItemOut[] = [
    {
      document_id: 1,
      document_name: '空白文档',
      space_id: 1,
      space_name: '库',
      space_identify: 'k',
      parent_id: 0,
      version: 1,
      snippet: '',
      score: 0,
      modify_time: null,
    },
    {
      document_id: 2,
      document_name: '用户登录',
      space_id: 1,
      space_name: '库',
      space_identify: 'k',
      parent_id: 1,
      version: 1,
      snippet: '用户登录 POST /api/auth/login',
      score: 0,
      modify_time: null,
    },
  ]
  check('搜索结果过滤掉根节点', filterRootSearchItems(searchItems).length === 1)

  console.log('\n[摘要清理]')
  check(
    '去掉标题标记',
    cleanSnippet('# 用户登录\n正文') === '用户登录 正文',
    cleanSnippet('# 用户登录\n正文'),
  )
  check(
    '去掉表格分隔行',
    cleanSnippet('| 参数 | 说明 |\n| --- | --- |\n| a | b |') === '参数 说明 a b',
    cleanSnippet('| 参数 | 说明 |\n| --- | --- |\n| a | b |'),
  )
  check(
    '去掉围栏代码标记',
    cleanSnippet('```bash\nnpm run dev\n```') === 'npm run dev',
    cleanSnippet('```bash\nnpm run dev\n```'),
  )
  check('空串返回空串', cleanSnippet('') === '')

  console.log(`\n结果：${passed} 条通过，${failed} 条失败`)
  if (failed > 0) {
    process.exitCode = 1
  }
}

await checkApiFlow()

console.log(`\n最终结果：${passed} 条通过，${failed} 条失败`)
if (failed > 0) {
  process.exitCode = 1
}
