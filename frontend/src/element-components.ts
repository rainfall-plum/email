import type { App } from 'vue'
import {
  ElButton, ElCard, ElDialog, ElDropdown, ElForm, ElIcon, ElInput, ElInputNumber,
  ElLoading, ElMessage, ElMessageBox, ElPagination,
  ElRadio, ElResult, ElSelect, ElTabs,
  ElTag, provideGlobalConfig,
} from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'

// Subscribe only to shipped controls. Parent plugins also register their
// related children (e.g. ElSelect -> ElOption, ElTable -> ElTableColumn).
const controls = [
  ElButton, ElCard, ElDialog, ElDropdown, ElForm, ElIcon, ElInput, ElInputNumber,
  ElLoading, ElMessage, ElMessageBox, ElPagination,
  ElRadio, ElResult, ElSelect, ElTabs, ElTag,
]

export function installEmailControls(app: App) {
  for (const control of controls) app.use(control)
  provideGlobalConfig({ locale: zhCn }, app, true)
}
