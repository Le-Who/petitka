// Оболочка: меню, страницы, всплывающие панели и сообщения.
import { html, render, useState, useEffect, useMemo, useRef, Icon, Button, Loading, Fail, cls, useApi, useRoute, bindOverlay, connect,
  isCompact, act, planet, Search, Item, Person, Empty, get, go, listen, toast, openPicker, openItem } from './kit.js'
import { ItemCard } from './item.js'
import { Dictation, voiceSearch } from './voice.js'
import { watchPanelShape } from './panel-shape.js'

const PAGES = [
  ['today', 'Сегодня', 'sun-horizon'], ['tasks', 'Задания', 'list-checks'], ['neighbors', 'Соседи', 'users-three'], ['kitchen', 'Кухня', 'cooking-pot'],
  ['bag', 'Сумка', 'backpack'], ['market', 'Торговля', 'storefront'], ['travel', 'Экспедиции', 'sailboat'], ['collections', 'Коллекции', 'butterfly'],
  ['flowers', 'Цветы', 'flower-tulip'], ['farm', 'Огород', 'carrot'],
]
const FOOT = [['import', 'Импорт', 'scan'], ['settings', 'Настройки', 'gear-six']]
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

function Screen({ name, args }) {
  const { page: PageView, error } = useModule(name)
  if (error) return html`<div class="page"><${Fail} error=${error} retry=${() => location.reload()} /></div>`
  return PageView ? html`<${PageView} args=${args} key=${name} />` : html`<div class="page"><${Loading} /></div>`
}

/** Поиск по всему справочнику: Ctrl+K. */
const findAnything = () => openPicker({ title: 'Поиск по игре', keep: true, people: true, onPick: item => openItem(item.id) })

function Nav({ current, badges }) {
  const link = ([key, text, icon]) => html`<a href=${'#/' + key} key=${key} title=${text} aria-current=${current === key ? 'page' : null}>
    <${Icon} name=${icon} size="22px" /><span>${text}</span>${badges[key] > 0 && html`<span class="count">${badges[key]}</span>`}</a>`
  return html`<nav class="nav" aria-label="Разделы"><div class="nav-brand"><img src="/img/app.svg" alt="" /><span>Петитка</span></div>
    <div class="nav-search"><button type="button" class="nav-find" title="Найти предмет (Ctrl+K)" onClick=${findAnything}><${Icon} name="magnifying-glass" /><span>Найти в игре</span></button>
      <${Button} kind="leaf" icon="microphone" title="Голосовой поиск (Alt+M)" onClick=${voiceSearch} /></div>
    ${PAGES.map(link)}<div class="nav-foot">${FOOT.map(link)}</div></nav>`
}

function PickerBody({ options, close }) {
  const [text, type] = useState(options.initial || ''), [{ items: found, people }, set] = useState({ items: null, people: [] })
  const { kinds, allow, onPick, keep } = options
  useEffect(() => {
    const query = new URLSearchParams({ q: text, kinds: (kinds || []).join(','), limit: 60 })
    if (allow) query.set('allow', allow.slice(0, 400).join(','))
    if (options.people) query.set('people', 1)
    const timer = setTimeout(() => get('/bag/search?' + query).then(set, () => set({ items: [], people: [] })), text ? 120 : 0)
    return () => clearTimeout(timer)
  }, [text, kinds, allow])
  return html`<${Search} value=${text} onChange=${type} autofocus />
    ${people.length > 0 && html`<div class="row wrap">${people.map(person => html`<button type="button" class="item-row" style="width:auto" key=${person.id} onClick=${() => go('/neighbors/' + person.id)}><${Person} person=${person} size=${40} /><span class="strong">${person.ru}</span></button>`)}</div>`}
    ${found?.length ? html`<div class="tiles">${found.map(item => html`<${Item} key=${item.id} item=${item} qty=${item.qty}
      onClick=${() => { keep || close(); onPick(item) }} />`)}</div>`
      : found && !people.length && html`<${Empty} icon="magnifying-glass" title=${text ? 'Ничего не нашлось' : 'Начните вводить название'} />`}`
}

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([hidden]), select, textarea, [tabindex="0"]'

/** Боковая панель. Фокус остаётся внутри, а после закрытия возвращается туда, откуда панель открыли. */
function Sheet({ sheet, close, origin }) {
  const box = useRef(), opener = useMemo(() => document.activeElement, [])
  useEffect(() => {
    (box.current.querySelector('[autofocus]') || box.current).focus()
    return () => (opener?.isConnected ? opener : origin.current)?.focus()
  }, [])
  const hold = event => {
    if (event.key !== 'Tab') return
    const all = [...box.current.querySelectorAll(FOCUSABLE)].filter(node => node.offsetParent)
    const edge = event.shiftKey ? all[0] : all.at(-1), next = event.shiftKey ? all.at(-1) : all[0]
    if (document.activeElement === edge || document.activeElement === box.current && event.shiftKey) { event.preventDefault(); next?.focus() }
  }
  const body = sheet.kind === 'item' ? html`<${ItemCard} id=${sheet.item} />`
    : sheet.kind === 'voice' ? html`<${Dictation} options=${sheet} close=${close} />`
    : sheet.kind === 'picker' ? html`<${PickerBody} options=${sheet} close=${close} />` : sheet.render(close)
  return html`<div class=${cls('veil', sheet.center && 'center')} onMouseDown=${event => event.target === event.currentTarget && close()}>
    <aside class=${cls('sheet', sheet.wide && 'wide')} role="dialog" aria-modal="true" aria-label=${sheet.title || 'Подробнее'} tabindex="-1" ref=${box} onKeyDown=${hold}>
      <header><h2>${sheet.title || (sheet.kind === 'picker' ? 'Выберите предмет' : '')}</h2><${Button} kind="ghost" icon="x" title="Закрыть" onClick=${close} /></header>
      ${body}</aside></div>`
}

function Overlay() {
  const [sheets, setSheets] = useState([]), [toasts, setToasts] = useState([])
  const serial = useRef(0), origin = useRef() // origin: кнопка на странице, с которой началась цепочка панелей
  const close = () => setSheets(list => list.slice(0, -1))
  useEffect(() => {
    bindOverlay((kind, options) => {
      const id = ++serial.current
      if (kind === 'close') return close()
      if (kind === 'toast') {
        setToasts(list => [...list.slice(-2), { id, ...options }])
        return setTimeout(() => setToasts(list => list.filter(row => row.id !== id)), options.bad ? 6500 : options.undo ? 6000 : 2600)
      }
      if (!document.querySelector('.sheet')) origin.current = document.activeElement
      setSheets(list => [...list, { id, kind, ...options }])
    })
    const keys = event => {
      if (event.key === 'Escape') close()
      if (document.querySelector('.dictation')) return
      if (event.altKey && event.code === 'KeyM' && !event.repeat) {
        event.preventDefault()
        const mic = event.target.closest('.voice-field, .stepper')?.querySelector('.voice-mic')
        mic ? mic.click() : voiceSearch()
      }
      if (event.ctrlKey && event.code === 'KeyK' && !isCompact) { event.preventDefault(); findAnything() }
    }
    addEventListener('keydown', keys)
    addEventListener('hashchange', () => setSheets([]))
    return () => removeEventListener('keydown', keys)
  }, [])
  const undo = row => { setToasts(list => list.filter(other => other.id !== row.id)); act('/today/undo', { change_id: row.undo }, 'Отменено') }
  return html`${sheets.map(sheet => html`<${Sheet} key=${sheet.id} sheet=${sheet} close=${close} origin=${origin} />`)}
    <div class=${cls('toasts', sheets.length > 0 && 'up')} role="status">${toasts.map(row => html`<div class=${cls('toast', row.bad && 'bad')} key=${row.id}>${row.text}
      ${row.link && html`<${Button} small icon="arrow-right" href=${row.link[0]}>${row.link[1]}<//>`}
      ${row.undo && html`<${Button} small icon="arrow-counter-clockwise" onClick=${() => undo(row)}>Отменить<//>`}</div>`)}</div>`
}

function Shell() {
  const [name = '', ...args] = useRoute()
  const state = useApi('/today/state')
  const scroller = useRef()
  const page = name || 'today'
  const next = !state.data?.desktop && (state.data?.onboarded || state.data?.demo) ? state.data.codes_next : null
  useEffect(() => {
    if (!next) return
    const check = () => {
      if (!document.hidden && Date.now() >= Date.parse(next)) act('/today/codes/refresh', { auto: true }, null)
    }
    check()
    const timer = setInterval(check, 30000)
    document.addEventListener('visibilitychange', check)
    return () => { clearInterval(timer); document.removeEventListener('visibilitychange', check) }
  }, [next])
  useEffect(() => { scroller.current?.scrollTo({ top: 0, behavior: 'instant' }) }, [page])
  if (state.error && !state.data) return html`<${Fail} error=${state.error} retry=${state.reload} />`
  if (!state.data) return null
  const { demo, onboarded, badges, theme } = state.data
  planet.shown = demo ? 'demo' : 'own'
  if (localStorage.getItem('petitka-theme') !== theme) window.setTheme(theme)
  if (isCompact) return html`<${Screen} name="compact" args=${[name, ...args]} />`
  if (!onboarded && !demo) return html`<div class="main" style="height:100vh"><${Screen} name="welcome" args=${args} /></div>`
  return html`<div class=${cls('shell', demo && 'with-note')}>
    ${demo && html`<div class="demo-note"><${Icon} name="planet" />Это пример планеты. Ваши данные не меняются.
      <${Button} small onClick=${() => act('/settings/demo', { on: false }, null)}>Вернуться к своей<//></div>`}
    <${Nav} current=${page} badges=${badges} /><main class="main" ref=${scroller}><${Screen} name=${page} args=${args} /></main></div>`
}

listen(event => event.type === 'notice' && toast(event.text, { bad: event.bad }))
connect()
render(html`<${Shell} /><${Overlay} />`, document.getElementById('app'))
if (isCompact) watchPanelShape()
