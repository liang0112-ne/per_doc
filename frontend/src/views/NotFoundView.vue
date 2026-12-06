<script setup lang="ts">
/** 404 页：路由兜底。 */
import { useRouter } from 'vue-router'

const router = useRouter()
</script>

<template>
  <div class="pd-notfound">
    <h2>404</h2>
    <p>页面不存在或已被移除。</p>
    <el-button type="primary" @click="router.push('/')">返回首页</el-button>
  </div>
</template>

<style scoped>
.pd-notfound {
  padding: 96px 24px;
  text-align: center;
  color: var(--pd-text-secondary);
}

.pd-notfound h2 {
  font-size: 56px;
  margin-bottom: 8px;
  color: var(--pd-text);
}

.pd-notfound p {
  margin-bottom: 24px;
}
</style>
