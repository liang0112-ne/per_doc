/**
 * Node 环境的 Cookie jar。
 *
 * 后端的会话（`per_doc_session`）与访问凭据（`per_doc_access`）都是 HttpOnly Cookie，
 * 浏览器由浏览器自动管理，Node 下必须自行实现，否则每次请求都是「未登录」。
 *
 * 实现要点：不能靠响应拦截器捕获 Set-Cookie —— Axios 的响应拦截器按注册顺序执行，
 * 而 `api/http.ts` 的拦截器先把响应解包成 data，后续拦截器拿不到原始 headers。
 * 因此这里包装 adapter，在原始响应层面取 Set-Cookie、并在请求层面注入 Cookie。
 *
 * 只在自测脚本中使用，不进入生产代码 —— 浏览器端由浏览器接管 Cookie。
 */

import type { AxiosInstance } from 'axios'
import { getAdapter } from 'axios'

/** 从 Set-Cookie 头中解析出键值对（忽略 Path / HttpOnly / SameSite 等属性）。 */
function parseSetCookie(setCookie: string): [string, string] | null {
  const [pair] = setCookie.split(';')
  if (!pair) {
    return null
  }
  const separator = pair.indexOf('=')
  if (separator <= 0) {
    return null
  }
  return [pair.slice(0, separator).trim(), pair.slice(separator + 1).trim()]
}

/** 简易 Cookie jar：按名字存值，不区分域与路径（后端 Cookie 均为 Path=/）。 */
export function installCookieJar(instance: AxiosInstance): void {
  const jar = new Map<string, string>()

  instance.interceptors.request.use((config) => {
    if (jar.size > 0) {
      const cookie = [...jar.entries()].map(([name, value]) => `${name}=${value}`).join('; ')
      config.headers.set('Cookie', cookie)
    }
    return config
  })

  const original = getAdapter(instance.defaults.adapter)
  if (!original) {
    throw new Error('未找到 Axios adapter，无法安装 Cookie jar')
  }

  instance.defaults.adapter = async (config) => {
    const response = await original(config)
    // Axios 1.x 的 headers 是 AxiosHeaders 实例，不是普通对象，
    // 直接用属性下标取不到 set-cookie，必须走 get()
    const raw = response.headers?.get?.('set-cookie')
    const list = Array.isArray(raw) ? raw : raw ? [raw] : []
    for (const item of list) {
      const entry = parseSetCookie(item)
      if (entry) {
        jar.set(entry[0], entry[1])
      }
    }
    return response
  }
}
