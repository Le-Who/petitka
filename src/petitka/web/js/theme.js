// Тема ставится до первой отрисовки, чтобы окно не мигало.
(() => {
  const dark = matchMedia('(prefers-color-scheme: dark)')
  const apply = () => {
    const choice = localStorage.getItem('petitka-theme') || 'auto'
    document.documentElement.dataset.theme = choice === 'auto' ? (dark.matches ? 'night' : 'day') : choice
  }
  dark.addEventListener('change', apply)
  window.setTheme = choice => { localStorage.setItem('petitka-theme', choice); apply() }
  apply()
})()
