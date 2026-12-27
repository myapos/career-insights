// @vitest-environment jsdom
import { createApp } from 'vue'
import { describe, expect, it } from 'vitest'
import ResearchText from '@/features/company-research/ResearchText.vue'

describe('research Markdown', () => {
  it('should distinguish source references in research answers while preserving text', () => {
    const host = document.createElement('div')
    const app = createApp(ResearchText, { text: 'A fact [Source 4], another [Source 2, Source 5].', citations: true })
    app.mount(host)
    try {
      expect(Array.from(host.querySelectorAll('.source-reference'), (item) => item.textContent))
        .toEqual(['[Source 4]', '[Source 2, Source 5]'])
      expect(host.querySelector('p')?.textContent).toBe('A fact [Source 4], another [Source 2, Source 5].')
    } finally {
      app.unmount()
    }
  })
  it('should format Markdown without executing HTML or embedding remote images', () => {
    const host = document.createElement('div')
    const app = createApp(ResearchText, {
      text: '## Research\n\n- **Evidence**\n\n[Safe](https://example.com)\n\n[Unsafe](javascript:alert(1))\n\n<img src=x onerror=alert(1)>\n\n![tracker](https://example.com/pixel)',
    })
    app.mount(host)
    try {
      expect(host.querySelector('h2')?.textContent).toBe('Research')
      expect(host.querySelector('li strong')?.textContent).toBe('Evidence')
      expect(host.querySelector('a')?.getAttribute('href')).toBe('https://example.com')
      expect(host.querySelector('a[href^="javascript:"]')).toBeNull()
      expect(host.querySelector('img')).toBeNull()
      expect(host.textContent).toContain('<img src=x onerror=alert(1)>')
    } finally {
      app.unmount()
    }
  })
})
