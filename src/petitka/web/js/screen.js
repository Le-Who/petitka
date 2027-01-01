// Раздел загружается, когда его впервые открыли: в главном окне и в оверлее одинаково.
import { html, useState, useEffect, Fail, Loading } from './kit.js'

const loaded = {}

function useModule(name) {
  const [state, set] = useState({ name, page: loaded[name] })
  useEffect(() => {
    if (loaded[name]) return set({ name, page: loaded[name] })
    import(`./pages/${name}.js`).then(
      module => { loaded[name] = module.default; set({ name, page: module.default }) },
      error => set({ name, error: error.message }))
  }, [name])
  return state.name === name ? state : { name, page: loaded[name] }
}

export function Screen({ name, args, ...rest }) {
  const { page: PageView, error } = useModule(name)
  if (error) return html`<div class="page"><${Fail} error=${error} retry=${() => location.reload()} /></div>`
  return PageView ? html`<${PageView} args=${args} key=${name} ...${rest} />` : html`<div class="page"><${Loading} /></div>`
}
