// У окна без рамки начало клиентской области совпадает с началом окна Windows.
function bounds(node) {
  const { left, top, right, bottom } = node.getBoundingClientRect()
  const radius = parseFloat(getComputedStyle(node).borderTopLeftRadius) || 0
  return [left, top, right, bottom, radius].map(n => Math.round(n * devicePixelRatio))
}

function controls() {
  if (!document.querySelector('.compact-buttons')) return []
  const sheet = [...document.querySelectorAll('.veil .sheet')].at(-1)
  const nodes = sheet ? [sheet] : [...document.querySelectorAll('[data-island]')]
  nodes.push(...document.querySelectorAll('.toast'))
  return nodes.filter(node => node.getClientRects().length)
}

export function watchPanelShape() {
  let scheduled = false, previous = ''
  const sizes = new ResizeObserver(schedule)
  let observed = []
  function schedule() {
    if (scheduled) return
    scheduled = true
    requestAnimationFrame(update)
  }
  async function update() {
    scheduled = false
    const api = window.pywebview?.api
    if (!api?.panel_shape || !document.querySelector('.compact')) return
    const nodes = controls()
    if (nodes.length !== observed.length || nodes.some((node, i) => observed[i] !== node)) {
      sizes.disconnect()
      for (const node of nodes) sizes.observe(node, { box: 'border-box' })
      observed = nodes
    }
    const islands = nodes.length ? nodes.map(bounds) : null
    const key = JSON.stringify(islands)
    if (key === previous) return
    // Пока Windows применяет форму окна, объединяем изменения в один пересчёт.
    scheduled = true
    try {
      await api.panel_shape(islands)
      previous = key
    } finally {
      scheduled = false
    }
    schedule()
  }
  const app = document.getElementById('app')
  new MutationObserver(schedule).observe(app, {
    childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'data-island', 'hidden', 'open'],
  })
  app.addEventListener('animationend', schedule)
  window.addEventListener('resize', schedule)
  window.addEventListener('pywebviewready', schedule)
  document.fonts.ready.then(schedule)
  schedule()
}
