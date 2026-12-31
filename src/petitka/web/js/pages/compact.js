import { html, useEffect, useRef, useApi, useJob, Load, Segments, Button, Icon, Empty, Bar, act, openPicker, openItem,
  left, serverTime, useNow, go, cls } from '../kit.js'
import { useDesktop, setPanelButtons } from '../panel.js'
import { voiceSearch } from '../voice.js'
import { Action, Actions, Codes, Shopping, TIMES } from './today.js'
import TaskBook from './tasks.js'
import Market from './market.js'

const TABS = [
  ['today', 'Дела', 'sun-horizon', Plan],
  ['shopping', 'Покупки', 'basket', Purchases],
  ['tasks', 'Задания', 'list-checks', TaskBook],
  ['market', 'Рынок', 'storefront', Market],
  ['codes', 'Коды', 'ticket', Codes],
]

function Plan({ plan }) {
  const choose = minutes => act('/settings/save', { minutes }, null)
  const reveal = event => { if (event.currentTarget.open) event.currentTarget.scrollIntoView({ block: 'nearest' }) }
  return html`<${Load} from=${plan}>${data => html`
    <${Segments} label="Сколько есть времени" value=${data.minutes} options=${TIMES} onChange=${choose} />
    ${data.now.length ? html`<${Actions} cards=${data.now} compact />`
      : data.later.length ? html`<p class="muted small">Выберите больше времени, чтобы увидеть оставшиеся дела.</p>`
        : html`<${Empty} icon="confetti" title="Свободное время" action=${html`<${Button} small icon="list-checks" href="#/tasks">Задания сезона<//>`}>
          Можно заглянуть в задания сезона или на базар.<//>`}
    ${data.blocked.length > 0 && html`<details onToggle=${reveal}><summary>Ждут материалов · ${data.blocked.length}</summary>
      <div class="today-list">${data.blocked.map(card => html`<${Action} card=${card} key=${card.id} compact />`)}</div></details>`}
    ${data.done.length > 0 && html`<details onToggle=${reveal}><summary>Готово за сегодня · ${data.done.length}</summary>
      ${data.done.map(row => html`<button type="button" class="item-row" key=${row.id} title="Снять отметку" aria-label=${'Снять отметку «' + row.title + '»'}
        onClick=${() => act('/today/undone', { id: row.id }, 'Отметка снята')}>
        <${Icon} name="check-circle" /><span class="grow">${row.title}</span></button>`)}</details>`}
  `}<//>`
}

function Purchases({ plan }) {
  return html`<${Load} from=${plan}>${data => {
    const total = data.shopping.length, got = data.shopping.filter(row => row.got).length
    return html`${total > 0 && html`<div class="stack tight compact-progress">
      <b class="small">Взято ${got} из ${total}</b><${Bar} value=${got} max=${total} label="Покупки" /></div>`}
      <${Shopping} rows=${data.shopping} known=${data.freshness.stock > 0} />`
  }}<//>`
}

function PanelStatus({ data, desktop }) {
  const clock = data?.clock
  return html`<div class="compact-status small">
    ${clock && html`<span class="compact-time" title="Время на сервере">
      <${Icon} name=${clock.is_day ? 'sun' : 'moon'} />${serverTime(clock)}</span>
      ${data.demo && !desktop?.buttons && html`<span class="compact-demo">Пример</span>`}
      <span class="compact-reset muted" title="До нового дня на сервере">
        <${Icon} name="clock-countdown" />
        <span class="clip">${!data.demo && html`<span class="compact-reset-label">До сброса </span>`}${left(clock.next_reset).replace(' ч', 'ч').replace(' мин', 'м')}</span></span>`}
    ${desktop?.available && (desktop.buttons
      ? html`<${Button} small kind="ghost" icon="arrow-up" title="Свернуть раздел" onClick=${() => go('/')} />`
      : html`<${Button} small icon="grid-four" title="Только кнопки" onClick=${() => setPanelButtons(true)}>Кнопки<//>`)}
  </div>`
}

function PanelHeader({ data, desktop, tab }) {
  const buttons = desktop?.buttons
  const collapse = event => { event.preventDefault(); go('/') }
  return html`<header class="compact-head">
    ${!buttons && html`<${PanelStatus} data=${data} desktop=${desktop} />`}
    <nav class="compact-tabs" aria-label="Разделы панели">${TABS.map(([key, label, icon]) =>
      html`<a key=${key} href=${'#/' + key} aria-current=${key === tab ? 'page' : null} data-island=${buttons || null}
        aria-expanded=${buttons ? key === tab : null} onClick=${buttons && key === tab ? collapse : null}>
        <${Icon} name=${icon} size="21px" />${label}</a>`)}</nav>
  </header>`
}

function PanelTools({ desktop, demo }) {
  const job = useJob(demo ? 'import-demo' : 'import')
  const search = () => openPicker({ title: 'Найти предмет', keep: true, onPick: item => openItem(item.id) })
  const shortcut = desktop?.registered ? ' · ' + desktop.hotkey.toUpperCase() : ''
  const island = desktop?.buttons || null
  return html`<footer class="compact-foot">
    ${job?.running && html`<div class="stack tight small" role="status" data-island=${island}>
      <span class="clip">${job.text || 'Читаю снимок…'}</span><${Bar} value=${job.part} label="Чтение снимка" /></div>`}
    <div class="row">
      ${island && html`<span data-island class="compact-grip pywebview-drag-region" title="Перетащите панель">
        <${Icon} name="dots-six-vertical" />${demo && html`<b>Пример</b>`}</span>`}
      <${Button} data-island=${island} icon="magnifying-glass" title="Найти предмет" onClick=${search} />
      <${Button} data-island=${island} icon="microphone" title="Голосовой поиск (Alt+M)" onClick=${voiceSearch} />
      ${desktop?.available && html`<${Button} data-island=${island} kind="main" icon="camera" title=${'Снимок игры в импорт' + shortcut} aria-label="Снимок игры в импорт"
        onClick=${() => act('/desktop/grab', {}, null)}><span>Снимок</span><//>
        ${island && html`<${Button} data-island icon="app-window" title="Обычная панель" onClick=${() => setPanelButtons(false)} />`}
        <${Button} data-island=${island} kind=${island ? 'danger' : 'ghost'} icon="x" title="Закрыть панель"
          onClick=${() => act('/desktop/compact', { show: false }, null)} />`}</div>
  </footer>`
}

export default function Compact({ args }) {
  useNow()
  const plan = useApi('/today/plan'), desktop = useDesktop()
  const buttons = desktop.data?.buttons
  const previous = useRef()
  useEffect(() => {
    if (buttons && previous.current === false) go('/')
    previous.current = buttons
  }, [buttons])

  // Пустой маршрут оставляет только кнопки. Ссылка или голосовая команда открывает раздел.
  const opened = !buttons || !!args[0]
  const [tab, , , View] = TABS.find(([key]) => key === args[0]) || TABS[0]
  useEffect(() => {
    if (!buttons || !opened) return
    const hide = event => {
      if (event.key !== 'Escape' || event.isComposing || document.querySelector('.veil')) return
      document.querySelector('.compact-tabs [aria-current]')?.focus()
      go('/')
    }
    addEventListener('keydown', hide, true)
    return () => removeEventListener('keydown', hide, true)
  }, [buttons, opened])

  if (!desktop.data && !desktop.error) return null
  return html`<div class=${cls('compact', buttons && 'compact-buttons')}>
    <${PanelHeader} data=${plan.data} desktop=${desktop.data} tab=${opened ? tab : null} />
    ${opened && html`<main class="compact-list" data-island=${buttons || null} key=${JSON.stringify(args)}>
      ${buttons && html`<${PanelStatus} data=${plan.data} desktop=${desktop.data} />`}
      ${desktop.error && html`<${Load} from=${desktop} />`}
      <${View} args=${args.slice(1)} plan=${plan} compact />
    </main>`}
    <${PanelTools} desktop=${desktop.data} demo=${plan.data?.demo} key=${plan.data?.demo} />
  </div>`
}
