import { createApp } from 'vue'
import { installEmailControls } from './element-components'
import './element-styles'
import './styles.css'
import App from './App.vue'
import router from './router'
import { initializeTheme } from './utils/theme'

initializeTheme()
const app = createApp(App)
installEmailControls(app)
app.use(router).mount('#app')
