import { beforeEach, describe, expect, it, vi } from 'vitest'

import { hasAccessToken, sanitizeHtmlForPreview } from '../utils/email'
import { initializeTheme, THEME_OPTIONS, useTheme } from '../utils/theme'

describe('frontend safety helpers', () => {
  beforeEach(() => localStorage.clear())

  it('removes executable HTML content for sandbox preview', () => {
    const result = sanitizeHtmlForPreview(
      '<p onclick="alert(1)">code</p><script>alert(2)</script><iframe src="evil"></iframe><a href="javascript:alert(3)">x</a>',
    )
    expect(result).toBe('<p>code</p><a>x</a>')
  })

  it('removes embedded documents, external resources, and unquoted handlers', () => {
    const result = sanitizeHtmlForPreview('<div onclick=alert(1) style="background:url(https://x)">x</div><img src="https://x"><a href="https://x">safe</a>')
    expect(result).toBe('<div>x</div><img><a>safe</a>')
    expect(sanitizeHtmlForPreview('<iframe src="x"></iframe><object data="x"></object>')).toBe('')
  })

  it('removes style sheets, SVG and responsive external resource attributes', () => {
    const result = sanitizeHtmlForPreview('<style>@import url(https://tracker.test/a.css); body { background: url(https://tracker.test/pixel) }</style><svg><script>alert(1)</script></svg><img srcset="https://tracker.test/a 1x" src="https://tracker.test/b"><p>readable</p>')
    expect(result).toBe('<img><p>readable</p>')
  })

  it('detects the local JWT session token', () => {
    expect(hasAccessToken()).toBe(false)
    localStorage.setItem('email_access_token', `header.${btoa(JSON.stringify({ exp: Date.now() / 1000 + 60 }))}.signature`)
    expect(hasAccessToken()).toBe(true)
  })

  it('offers all supported themes and persists the selected theme', () => {
    expect(THEME_OPTIONS.map((option) => option.value)).toEqual(['system', 'dark', 'white', 'paper'])

    initializeTheme()
    const { theme, setTheme } = useTheme()
    setTheme('paper')

    expect(theme.value).toBe('paper')
    expect(localStorage.getItem('email_theme_mode')).toBe('paper')
    expect(document.documentElement.dataset.theme).toBe('paper')

    setTheme('dark')
    expect(document.documentElement.dataset.theme).toBe('dark')
  })

  it('applies the selected theme even when browser storage refuses the write', () => {
    localStorage.setItem('email_theme_mode', 'white')
    const write = vi.spyOn(Storage.prototype, 'setItem').mockImplementationOnce(() => {
      throw new DOMException('Full', 'QuotaExceededError')
    })
    try {
      expect(useTheme().setTheme('paper')).toBe(false)
      expect(useTheme().theme.value).toBe('paper')
      expect(document.documentElement.dataset.theme).toBe('paper')
      expect(localStorage.getItem('email_theme_mode')).toBe('white')
    } finally {
      write.mockRestore()
    }
  })
})
