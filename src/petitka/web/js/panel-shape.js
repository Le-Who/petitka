function bounds(node) {
  const { left, top, right, bottom } = node.getBoundingClientRect()
  const radius = parseFloat(getComputedStyle(node).borderTopLeftRadius) || 0
  const box = [left, top, right, bottom, radius].map(n => Math.round(n * devicePixelRatio))
  // Скругление на границе браузер смешивает с фоном WebView2. Убираем этот внешний пиксель.
  if (radius) box[4] += 1
  return box
}

function controls() {
  const sheet = [...document.querySelectorAll('.veil .sheet')].at(-1)
  const nodes = sheet ? [sheet] : [...document.querySelectorAll('[data-island]')]
  nodes.push(...document.querySelectorAll('.toast'))
  return nodes.filter(node => node.getClientRects().length && node.offsetWidth && node.offsetHeight)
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
    const floating = document.querySelector('.compact-buttons')
    const nodes = floating ? controls() : []
    if (nodes.length !== observed.length || nodes.some((node, i) => observed[i] !== node)) {
      sizes.disconnect()
      for (const node of nodes) sizes.observe(node, { box: 'border-box' })
      observed = nodes
    }
    const islands = floating ? nodes.map(bounds) : null
    const deck = floating && !document.querySelector('.sheet') && floating.querySelector('.compact-deck')
    const plate = deck ? bounds(deck) : null
    const key = JSON.stringify([islands, plate])
    if (key === previous) return
    // Пока Windows применяет форму окна, объединяем изменения в один пересчёт.
    scheduled = true
    try {
      await api.panel_shape(islands, plate)
      previous = key
    } catch (error) {
      console.warn('Не удалось изменить контур панели', error)
      setTimeout(schedule, 250)
      return
    } finally {
      scheduled = false
    }
    schedule()
  }
  const app = document.getElementById('app')
  new MutationObserver(schedule).observe(app, {
    childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'data-island', 'data-size', 'hidden', 'open'],
  })
  app.addEventListener('animationend', schedule)
  window.addEventListener('resize', schedule)
  window.addEventListener('pywebviewready', schedule)
  document.addEventListener('visibilitychange', () => { previous = ''; schedule() })
  document.fonts.ready.then(schedule)
  schedule()
}
