import type { App } from 'vue'
import {
  ElAlert, ElAside, ElButton, ElCard, ElCol, ElContainer, ElDescriptions,
  ElDialog, ElDivider, ElDropdown, ElEmpty, ElForm, ElHeader, ElIcon, ElInput, ElInputNumber,
  ElLink, ElLoading, ElMain, ElMenu, ElMessage, ElMessageBox, ElPagination,
  ElRadioButton, ElRadioGroup, ElResult, ElRow, ElSelect, ElTable, ElTabs,
  ElTag, provideGlobalConfig,
} from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'

// Subscribe only to shipped controls. Parent plugins also register their
// related children (e.g. ElSelect -> ElOption, ElTable -> ElTableColumn).
const controls = [
  ElAlert, ElAside, ElButton, ElCard, ElCol, ElContainer, ElDescriptions,
  ElDialog, ElDivider, ElDropdown, ElEmpty, ElForm, ElHeader, ElIcon, ElInput, ElInputNumber,
  ElLink, ElLoading, ElMain, ElMenu, ElMessage, ElMessageBox, ElPagination,
  ElRadioButton, ElRadioGroup, ElResult, ElRow, ElSelect, ElTable, ElTabs, ElTag,
]

export function installEmailControls(app: App) {
  for (const control of controls) app.use(control)
  provideGlobalConfig({ locale: zhCn }, app, true)
}
