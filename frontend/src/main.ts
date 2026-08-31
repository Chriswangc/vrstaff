/**
 * ================================================================
 * VRstaff 前端入口
 * ================================================================
 * 
 * 初始化 Vue3 应用 + Element Plus + Pinia
 */

import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/dist/locale/zh-cn.mjs'
import 'element-plus/dist/index.css'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'

import App from './App.vue'
import './styles/main.css'

const app = createApp(App)

// 状态管理
app.use(createPinia())

// Element Plus UI 组件库（中文语言包：日期选择器、分页等内置文案显示中文）
app.use(ElementPlus, { locale: zhCn })

// 全局注册 Element Plus 图标
for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(key, component)
}

app.mount('#app')