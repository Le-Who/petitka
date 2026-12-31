import { html, useEffect, useRef, useState, useApi, useJob, Load, Segments, Button, Icon, Empty, Bar, act, openPicker, openItem,
  left, serverTime, useNow, go, cls } from '../kit.js'
import { useDesktop, setPanelButtons, PanelOptions, sections, tools } from '../panel.js'
import { voiceSearch } from '../voice.js'
import { Pinned } from '../pin.js'
import { Action, Actions, Codes, Shopping, TIMES } from './today.js'
import TaskBook from './tasks.js'
import Market from './market.js'

const views = { today: Plan, shopping: Purchases, tasks: TaskBook, market: Market, codes: Codes }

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

function PanelHeader({ data, desktop, tab, choose }) {
  const tabs = desktop.tabs || Object.keys(sections)
  return html`<header class="compact-head">
    ${!desktop.buttons && html`<${PanelStatus} data=${data} desktop=${desktop} />`}
    <nav class="compact-tabs" aria-label="Разделы панели">${tabs.map(key => {
      const [label, icon] = sections[key]
      return html`<a key=${key} href=${'#/' + key} aria-current=${key === tab ? 'page' : null} data-island=${desktop.buttons || null}
        title=${label} aria-label=${label} aria-expanded=${desktop.buttons ? key === tab : null} onClick=${event => choose(event, key)}>
        <${Icon} name=${icon} />${desktop.labels !== false && html`<span>${label}</span>`}</a>`
    })}</nav>
    <${Pinned} pin=${data?.pinned} floating=${desktop.buttons} />
  </header>`
}

function PanelTools({ desktop, demo, editing, toggle }) {
  const job = useJob(demo ? 'import-demo' : 'import')
  const search = () => openPicker({ title: 'Найти предмет', keep: true, onPick: item => openItem(item.id) })
  const shortcut = desktop.registered ? ' · ' + desktop.hotkey.toUpperCase() : ''
  const actions = {
    find: ['Найти предмет', search],
    voice: ['Голосовой поиск (Alt+M)', voiceSearch],
    shot: ['Снимок игры в импорт' + shortcut, () => act('/desktop/grab', {}, null)],
  }
  const island = desktop.buttons || null
  return html`<footer class="compact-foot">
    <div class="row">
      ${island && html`<span data-island class="compact-grip pywebview-drag-region" title="Перетащите панель">
        <${Icon} name="dots-six-vertical" />${demo && html`<b>Пример</b>`}</span>`}
      ${(desktop.tools || ['find', 'voice']).map(key => {
        const [title, onClick] = actions[key]
        return html`<${Button} key=${key} data-island=${island} icon=${tools[key][1]} title=${title} onClick=${onClick}
          kind=${key === 'shot' ? 'main' : 'soft'} aria-label=${title.split(' · ')[0]}>${key === 'shot' && html`<span>Снимок</span>`}<//>`
      })}
      ${desktop.available && html`<${Button} data-island=${island} icon="sliders-horizontal" title="Настроить панель"
         aria-expanded=${editing} kind=${editing ? 'leaf' : 'soft'} onClick=${toggle} />
        <${Button} data-island=${island} kind=${island ? 'danger' : 'ghost'} icon="x" title="Закрыть панель"
          onClick=${() => act('/desktop/compact', { show: false }, null)} />`}
    </div>
    ${job?.running && html`<div class="stack tight small" role="status" data-island=${island}>
      <span class="clip">${job.text || 'Читаю снимок…'}</span><${Bar} value=${job.part} label="Чтение снимка" /></div>`}
  </footer>`
}

export default function Compact({ args }) {
  useNow()
  const plan = useApi('/today/plan'), state = useDesktop()
  const [editing, edit] = useState(false)
  const desktop = state.data || {}
  const { buttons, size = 'normal' } = desktop
  const previous = useRef()
  useEffect(() => {
    if (buttons && previous.current === false) go('/')
    if (buttons !== previous.current) edit(false)
    previous.current = buttons
  }, [buttons])

  const opened = editing || !buttons || !!args[0]
  const tab = Object.hasOwn(views, args[0]) ? args[0] : desktop.tabs?.[0] || 'today'
  const View = views[tab]
  const choose = (event, key) => {
    if (buttons && !editing && key === tab && opened) { event.preventDefault(); go('/') }
    edit(false)
  }
  useEffect(() => {
    if (!editing && (!buttons || !opened)) return
    const hide = event => {
      if (event.key !== 'Escape' || event.isComposing || document.querySelector('.veil')) return
      if (editing) { edit(false); return }
      document.querySelector('.compact-tabs [aria-current]')?.focus()
      go('/')
    }
    addEventListener('keydown', hide, true)
    return () => removeEventListener('keydown', hide, true)
  }, [buttons, opened, editing])

  if (!state.data && !state.error) return null
  return html`<div class=${cls('compact', buttons && 'compact-buttons')} data-size=${size}>
    <div class="compact-deck">
      <${PanelHeader} data=${plan.data} desktop=${desktop} tab=${opened && !editing ? tab : null} choose=${choose} />
      <${PanelTools} desktop=${desktop} demo=${plan.data?.demo} editing=${editing} toggle=${() => edit(!editing)} />
    </div>
    ${opened && html`<main class="compact-list" data-island=${buttons || null} key=${editing ? 'settings' : JSON.stringify(args)}>
      ${state.error && html`<${Load} from=${state} />`}
      ${editing ? html`<div class="row between"><strong>Панель</strong><${Button} small kind="ghost" icon="check" onClick=${() => edit(false)}>Готово<//></div>
        <${PanelOptions} desktop=${desktop} />` : html`
        ${buttons && html`<${PanelStatus} data=${plan.data} desktop=${desktop} />`}
        <${View} args=${args.slice(1)} plan=${plan} compact />`}
    </main>`}
  </div>`
}
