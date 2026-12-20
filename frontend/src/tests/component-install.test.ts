import { describe, expect, it } from 'vitest'
import { createApp } from 'vue'
import { installEmailControls } from '../element-components'

describe('production UI registration', () => {
  it('registers every Element Plus control globally or in the component that uses it', () => {
    const app = createApp({})
    installEmailControls(app)
    const templates = import.meta.glob<string>('../**/*.vue', {
      query: '?raw', import: 'default', eager: true,
    })
    let uses = 0
    for (const [file, source] of Object.entries(templates)) {
      const locallyImported = new Set(Array.from(
        source.matchAll(/import\s*\{([^}]+)\}\s*from\s*['"]element-plus['"]/g),
        match => match[1].split(',').map(part => part.trim()),
      ).flat())
      for (const [, tag] of source.matchAll(/<(el-[a-z][a-z0-9-]*)(?=[\s/>])/g)) {
        const name = tag.split('-').map(part => part[0].toUpperCase() + part.slice(1)).join('')
        expect(locallyImported.has(name) || !!app.component(name), `${file}: ${tag}`).toBe(true)
        uses++
      }
    }
    expect(uses).toBeGreaterThan(0)
    for (const name of ['ElAlert', 'ElTable', 'ElTableColumn']) expect(app.component(name)).toBeUndefined()
    expect(app.directive('loading')).toBeDefined()
  })
})
