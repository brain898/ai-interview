import { createApp } from 'vue'
import {
  ElDialog, ElTabs, ElTabPane,
  ElAlert, ElButton, ElCard, ElCollapse, ElCollapseItem, ElEmpty, ElIcon, ElInput,
  ElMenu, ElMenuItem, ElOption, ElPopover, ElRadio, ElRadioButton, ElRadioGroup,
  ElSelect, ElSkeleton, ElSkeletonItem, ElSwitch, ElTable, ElTableColumn, ElTag,
} from 'element-plus'
import 'element-plus/es/components/alert/style/css'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/card/style/css'
import 'element-plus/es/components/collapse/style/css'
import 'element-plus/es/components/collapse-item/style/css'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/empty/style/css'
import 'element-plus/es/components/icon/style/css'
import 'element-plus/es/components/input/style/css'
import 'element-plus/es/components/menu/style/css'
import 'element-plus/es/components/menu-item/style/css'
import 'element-plus/es/components/message-box/style/css'
import 'element-plus/es/components/popover/style/css'
import 'element-plus/es/components/radio/style/css'
import 'element-plus/es/components/radio-button/style/css'
import 'element-plus/es/components/radio-group/style/css'
import 'element-plus/es/components/select/style/css'
import 'element-plus/es/components/skeleton/style/css'
import 'element-plus/es/components/switch/style/css'
import 'element-plus/es/components/table/style/css'
import 'element-plus/es/components/table-column/style/css'
import 'element-plus/es/components/tabs/style/css'
import 'element-plus/es/components/tab-pane/style/css'
import 'element-plus/es/components/tag/style/css'
import './styles/tokens.css'
import App from './App.vue'
import router from './router'

// 仅注册本项目用到的组件。新增全局组件时，在这里同步引入组件和样式。
const app = createApp(App)
for (const component of [
  ElDialog, ElTabs, ElTabPane,
  ElAlert, ElButton, ElCard, ElCollapse, ElCollapseItem, ElEmpty, ElIcon, ElInput,
  ElMenu, ElMenuItem, ElOption, ElPopover, ElRadio, ElRadioButton, ElRadioGroup,
  ElSelect, ElSkeleton, ElSkeletonItem, ElSwitch, ElTable, ElTableColumn, ElTag,
]) {
  app.component(component.name, component)
}
app.use(router).mount('#app')
