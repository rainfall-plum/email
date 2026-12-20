import { describe, expect, it } from 'vitest'
import { createApp } from 'vue'
import { installEmailControls } from '../element-components'

describe('production UI registration', () => {
  it('registers all Element Plus tags used by real application templates', () => {
    const app = createApp({})
    installEmailControls(app)
    const templates = import.meta.glob<string>('../**/*.vue', {
      query: '?raw', import: 'default', eager: true,
    })
    const tags = new Set(Object.values(templates).flatMap(source =>
      Array.from(source.matchAll(/<(el-[a-z][a-z0-9-]*)(?=[\s/>])/g), match => match[1]),
    ))
    expect(tags.size).toBeGreaterThan(0)
    for (const tag of tags) {
      const name = tag.split('-').map(part => part[0].toUpperCase() + part.slice(1)).join('')
      expect(app.component(name), tag).toBeDefined()
    }
    expect(app.directive('loading')).toBeDefined()
  })
})
