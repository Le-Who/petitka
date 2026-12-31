import { html, useApi, useEffect, useRef, useState, listen, act } from './kit.js'

export function useDesktop() {
  const state = useApi('/desktop/status')
  useEffect(() => listen(event => { if (event.type === 'desktop') state.reload() }), [state.reload])
  return state
}

export const transparencyPercent = desktop => Math.round((1 - desktop.opacity) * 100)

export function Transparency({ desktop }) {
  const saved = transparencyPercent(desktop)
  const [value, set] = useState(saved)
  const latest = useRef(null)
  useEffect(() => { if (!latest.current) set(saved) }, [saved])

  const change = async (event, preview) => {
    const next = event.target.valueAsNumber
    set(next)
    if (preview && !desktop.compact) return
    const busy = latest.current
    latest.current = { opacity: (100 - next) / 100, preview }
    if (busy) return
    while (latest.current) {
      const request = latest.current
      const result = await act('/desktop/compact', request, null)
      if (latest.current === request) {
        latest.current = null
        if (!result) set(saved)
      }
    }
  }

  return html`<label class="panel-opacity small">
    <span>Прозрачность</span>
    <input type="range" min="0" max="65" step="1" value=${value} aria-label="Прозрачность панели" aria-valuetext=${value + '%'}
      onInput=${event => change(event, true)} onChange=${event => change(event, false)} />
    <b>${value}%</b></label>`
}
