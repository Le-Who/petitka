// Оверлей поверх игры: ряд закреплённых разделов, меню «Ещё» и действия, которые нужны не выходя из игры.
import { html, useEffect, useRef, useState, useApi, useJob, Load, Segments, Button, Icon, Empty, Bar, act, listen, openPicker, openItem,
  count, left, num, serverTime, useNow, go, area, cls } from '../kit.js'
import { useDesktop, setPanelButtons, PanelOptions, sections, tools, panelRoute, openWindow, keys } from '../panel.js'
import { voiceSearch } from '../voice.js'
import { Pinned } from '../pin.js'
import { Screen } from '../screen.js'
import { Action, Actions, Codes, Shopping, TIMES, useNews } from './today.js'

/** Разделы, у которых в оверлее свой вид. Остальные открывают обычную страницу в плотной раскладке. */
const views = { today: Plan, shopping: Purchases, codes: Codes, menu: Menu, setup: Setup }

function Plan({ plan }) {
  const choose = minutes => act('/settings/save', { minutes }, null)
  const reveal = event => { if (event.currentTarget.open) event.currentTarget.scrollIntoView({ block: 'nearest' }) }
  return html`<${Load} from=${plan}>${data => html`
    <${Segments} label="Сколько есть времени" value=${data.minutes} options=${TIMES} onChange=${choose} />
    ${data.now.length ? html`<${Actions} cards=${data.now} compact />`
      : data.later.length ? html`<p class="muted small">Ничего не помещается. Выберите больше минут.</p>`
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

function Setup({ desktop }) {
  return html`<div class="row between"><strong>Оверлей</strong><${Button} small kind="ghost" icon="check" onClick=${() => go('/')}>Готово<//></div>
    <${PanelOptions} desktop=${desktop} />`
}

/** Все разделы одной сеткой. Число на значке: сколько там ждёт внимания. */
function Menu({ desktop, badges }) {
  const tile = (key, label, icon) => html`<a key=${key} class=${area(key)} href=${'#/' + key}><${Icon} name=${icon} /><span>${label}</span>
    ${badges[key] > 0 && html`<span class="count">${num(badges[key])}</span>`}</a>`
  return html`<nav class="compact-menu" aria-label="Все разделы">${Object.entries(sections).map(([key, [label, icon]]) => tile(key, label, icon))}</nav>
    ${desktop.available && html`<div class="row compact-menu-foot">
      <${Button} small icon="sliders-horizontal" href="#/setup">Вид и кнопки<//>
      <${Button} small icon="corners-out" onClick=${openWindow}>Большое окно<//></div>`}`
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
      ? html`<${Button} small kind="ghost" icon="arrow-up" title="Свернуть раздел (Esc)" onClick=${() => go('/')} />`
      : html`<${Button} small icon="grid-four" title="Только кнопки" onClick=${() => setPanelButtons(true)}>Кнопки<//>`)}
  </div>`
}

function PanelHeader({ data, desktop, tab, badges, choose }) {
  const pinned = desktop.tabs || ['today', 'shopping', 'catch', 'tasks', 'market']
  // Раздел из меню показываем на месте «Ещё»: всегда видно, где вы находитесь.
  const guest = tab && sections[tab] && !pinned.includes(tab) ? sections[tab] : null
  const link = (key, label, icon, current, number) => html`<a key=${key} class=${cls(area(key === 'menu' ? guest && tab : key), label.length > 8 && 'long')} href=${'#/' + key} aria-current=${current ? 'page' : null} data-island=${desktop.buttons || null}
    title=${label} aria-label=${label} aria-expanded=${desktop.buttons ? current : null} onClick=${event => choose(event, key)}>
    <${Icon} name=${icon} />${desktop.labels !== false && html`<span>${label}</span>`}${number > 0 && html`<span class="count">${number > 99 ? '99+' : number}</span>`}</a>`
  return html`<header class="compact-head">
    ${!desktop.buttons && html`<${PanelStatus} data=${data} desktop=${desktop} />`}
    <nav class=${cls('compact-tabs', pinned.length > 4 && 'many')} aria-label="Разделы оверлея">
      ${pinned.map(key => link(key, ...sections[key], key === tab, badges[key]))}
      ${link('menu', guest ? guest[0] : 'Ещё', guest ? guest[1] : 'squares-four', !!guest || tab === 'menu' || tab === 'setup')}</nav>
    <${Pinned} pin=${data?.pinned} floating=${desktop.buttons} />
  </header>`
}

/** Итог чтения снимка. Сомнительное сохранить отсюда нельзя: сначала его надо проверить. */
function ShotResult({ draft, island, hide }) {
  const number = (...states) => draft.rows.filter(row => states.includes(row.state)).length
  const doubts = number('doubt', 'newer', 'less'), ready = number('new', 'change'), same = number('same')
  const save = async () => {
    const answer = await act('/imports/apply', {}, ready ? `Записано: ${num(ready)}` : 'Всё уже было записано')
    if (answer) hide()
  }
  const text = !draft.rows.length ? 'На снимке ничего не узнали'
    : doubts ? `Проверить: ${num(doubts)}${ready ? `, готово: ${num(ready)}` : ''}`
      : ready ? `Прочитано: ${count(ready, 'строка', 'строки', 'строк')}` : same ? 'Всё совпадает с записанным' : 'Записывать нечего'
  return html`<div class="compact-shot small" role="status" data-island=${island}><${Icon} name="scan" size="18px" /><span class="grow strong">${text}</span>
    ${doubts || !draft.rows.length ? html`<${Button} small kind="main" href="#/import" onClick=${hide}>${doubts ? 'Проверить' : 'Открыть'}<//>`
      : html`<${Button} small kind="ghost" href="#/import">Смотреть<//><${Button} small kind="main" onClick=${save}>${ready ? 'Сохранить' : 'Готово'}<//>`}
    <${Button} small kind="ghost" icon="x" title="Решить позже. Черновик останется в импорте" onClick=${hide} /></div>`
}

function PanelTools({ desktop, demo, section }) {
  const job = useJob(demo ? 'import-demo' : 'import')
  const draft = useApi(job ? '/imports/draft' : null)
  const [seen, see] = useState(null)
  useEffect(() => listen(event => event.type === 'import' && draft.reload()), [draft.reload])
  const last = draft.data?.pictures.at(-1)?.id
  const search = () => openPicker({ title: 'Найти предмет', keep: true, people: true, onPick: item => openItem(item.id) })
  const actions = {
    find: ['Найти предмет или соседа', search],
    voice: ['Голосовой поиск (Alt+M)', voiceSearch],
    shot: ['Снимок игры в импорт' + (desktop.registered ? ` (${keys(desktop.hotkey)})` : ''), () => act('/desktop/grab', {}, null)],
  }
  const island = desktop.buttons || null
  return html`<footer class="compact-foot">
    <div class="row">
      ${island && html`<span data-island class="compact-grip pywebview-drag-region" title="Перетащите оверлей">
        <${Icon} name="dots-six-vertical" />${demo && html`<b>Пример</b>`}</span>`}
      ${(desktop.tools || ['find', 'voice']).map(key => {
        const [title, onClick] = actions[key]
        return html`<${Button} key=${key} data-island=${island} icon=${tools[key][1]} title=${title} onClick=${onClick}
          kind=${key === 'shot' ? 'main' : 'soft'} aria-label=${title.split(' (')[0]}>${key === 'shot' && html`<span>Снимок</span>`}<//>`
      })}
      ${desktop.available && html`<${Button} data-island=${island} icon="corners-out" onClick=${openWindow}
         title=${'Вернуться в большое окно' + (desktop.swap_registered ? ` (${keys(desktop.swap_hotkey)})` : '')} />
        <${Button} data-island=${island} kind=${island ? 'danger' : 'ghost'} icon="x"
          title=${'Закрыть оверлей' + (desktop.panel_registered ? `. ${keys(desktop.panel_hotkey)} откроет его снова` : '')}
          onClick=${() => act('/desktop/compact', { show: false }, null)} />`}
    </div>
    ${job?.running ? html`<div class="stack tight small" role="status" data-island=${island}>
      <span class="clip">${job.text || 'Читаю снимок…'}</span><${Bar} value=${job.part} label="Чтение снимка" /></div>`
      : last && seen !== last && !draft.data.reading && section !== 'import' && html`<${ShotResult} draft=${draft.data} island=${island} hide=${() => see(last)} />`}
  </footer>`
}

function useBadges(plan) {
  const { badges = {} } = useApi('/today/state').data || {}
  const news = useNews().data
  return {
    ...badges,
    today: plan?.now.length,
    shopping: plan?.shopping.filter(row => !row.got).length,
    codes: news?.codes.filter(row => !row.used).length,
  }
}

export default function Compact({ args: route }) {
  useNow()
  const plan = useApi('/today/plan'), state = useDesktop(), badges = useBadges(plan.data)
  const desktop = state.data || {}
  const { buttons, size = 'normal' } = desktop
  const previous = useRef()
  useEffect(() => {
    if (previous.current !== undefined && buttons !== previous.current) go('/')
    previous.current = buttons
  }, [buttons])

  const args = panelRoute(route)
  const section = args[0] || (buttons ? null : desktop.tabs?.[0] || 'today')
  const choose = (event, key) => {
    if (!buttons || (key !== section && !(key === 'menu' && section === 'setup'))) return
    event.preventDefault()
    go('/')
  }
  useEffect(() => {
    if (!args[0] || !buttons && !['menu', 'setup'].includes(args[0])) return
    const hide = event => {
      if (event.key !== 'Escape' || event.isComposing || document.querySelector('.veil')) return
      document.querySelector('.compact-tabs [aria-current]')?.focus()
      go('/')
    }
    addEventListener('keydown', hide, true)
    return () => removeEventListener('keydown', hide, true)
  }, [args[0], buttons])

  if (!state.data && !state.error) return null
  const View = views[section]
  const rest = args.slice(1)
  return html`<div class=${cls('compact', buttons && 'compact-buttons')} data-size=${size}>
    <div class="compact-deck">
      <${PanelHeader} data=${plan.data} desktop=${desktop} tab=${section} badges=${badges} choose=${choose} />
      <${PanelTools} desktop=${desktop} demo=${plan.data?.demo} section=${section} />
    </div>
    ${section && html`<main class=${cls('compact-list', area(section))} data-island=${buttons || null} key=${JSON.stringify([section, ...rest])}>
      ${state.error && html`<${Load} from=${state} />`}
      ${buttons && section !== 'menu' && section !== 'setup' && html`<${PanelStatus} data=${plan.data} desktop=${desktop} />`}
      ${View ? html`<${View} args=${rest} plan=${plan} desktop=${desktop} badges=${badges} />` : html`<${Screen} name=${section} args=${rest} compact />`}
    </main>`}
  </div>`
}
