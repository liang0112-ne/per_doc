/**
 * 登录 / 注册表单的校验规则。
 *
 * 规则与后端 `core/identity.py` 保持一致 ——
 * 前端校验只是提前给出提示，真正的拦截在后端。
 *
 * 单独成文件的原因：登录与注册两套规则合计 70 行，
 * 放在页面组件里会让 LoginView 超过 300 行的上限（前端规则 §13）。
 */

import type { FormRules } from 'element-plus'

/** 用户名规则：字母或数字开头，长度 3~51 位。 */
export const ACCOUNT_PATTERN = /^[a-zA-Z0-9][a-zA-Z0-9.-]{2,50}$/

/** 邮箱规则。 */
export const EMAIL_PATTERN =
  /^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*$/

/** 登录表单校验规则。 */
export const loginRules: FormRules = {
  account: [
    { required: true, message: '请输入用户名', trigger: 'blur' },
    {
      pattern: ACCOUNT_PATTERN,
      message: '用户名以字母或数字开头，长度 3~51 位',
      trigger: 'blur',
    },
  ],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
}
