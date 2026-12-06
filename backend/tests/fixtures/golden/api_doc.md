# 接口文档

## 用户登录

POST `/api/auth/login`

### 请求参数

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| account | string | 是 | 账号 |
| password | string | 是 | 密码 |

### 响应示例

```json
{
  "code": 0,
  "data": {
    "user": { "account": "admin" }
  }
}
```

## 用户注册

- [x] 支持账号注册
- [ ] 支持邮箱验证

> 提示：注册接口需要先获取 CSRF Token。

参见 [用户登录](#用户登录) 与 [快速开始](https://example.com/quickstart)。
