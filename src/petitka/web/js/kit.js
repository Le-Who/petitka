// Общий набор интерфейса: запросы к ядру, всплывающие окна и готовые элементы. Страницы берут всё отсюда.
import { html, useState, useEffect, useRef, useCallback } from '../vendor/preact-htm.js'
export * from '../vendor/preact-htm.js'

const params = new URLSearchParams(location.search)
const token = params.get('t') || ''
export const isCompact = params.get('view') === 'compact'

// Запросы ---------------------------------------------------------------------------------------

let version = 0
/** Какая планета сейчас на экране: своя или пример. Правка для другой планеты будет отклонена. */
export const planet = { shown: null }
const watchers = new Set()
const listeners = new Set()
const refresh = () => watchers.forEach(load => load())

function noteVersion(next) {
  if (next > version) {
    version = next
    refresh()
  }
}

async function call(method, path, body, headers) {
  let response
  try {
    response = await fetch('/api' + path, { method, body, headers: { 'X-Petitka': token, ...(planet.shown && { 'X-Planet': planet.shown }), ...headers } })
  } catch {
    throw new Error('Петитка закрыта. Запустите её снова.')
  }
  const answer = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(answer.error || 'Не получилось.')
  noteVersion(Number(response.headers.get('X-Version')))
  return answer
}

export const get = path => call('GET', path)
export const post = (path, body = {}) => call('POST', path, JSON.stringify(body), { 'Content-Type': 'application/json' })
/** Отправляет файл или картинку целиком. */
export const upload = (path, file) => call('POST', path, file, { 'Content-Type': 'application/octet-stream' })

/** Скачивает файл, который отдал сервер. */
export async function download(path) {
  const response = await fetch('/api' + path, { headers: { 'X-Petitka': token } })
  if (!response.ok) return toast((await response.json().catch(() => ({}))).error || 'Не получилось скачать.', { bad: true })
  const name = decodeURIComponent((response.headers.get('Content-Disposition') || '').split("''")[1] || 'petitka')
  const link = Object.assign(document.createElement('a'), { href: URL.createObjectURL(await response.blob()), download: name })
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 5000)
}

/** Данные экрана. Перечитываются сами после любой правки в любом окне. */
export function useApi(path) {
  const [state, set] = useState({ data: null, error: null, loading: true, path })
  const turn = useRef(0)
  const load = useCallback(() => {
    if (!path) return
    const mine = ++turn.current
    get(path).then(
      data => mine === turn.current && set({ data, error: null, loading: false, path }),
      error => mine === turn.current && set(old => ({ ...old, error: error.message, loading: false })))
  }, [path])
  useEffect(() => {
    set(old => ({ ...old, loading: true }))
    load()
    watchers.add(load)
    return () => { watchers.delete(load); turn.current++ }
  }, [load])
  return { ...state, reload: load }
}

/** Действие игрока: выполняет запрос и показывает результат с кнопкой «Отменить», если ответ содержит change_id.
 *  note в ответе заменяет текст done: ядро знает, что получилось не так, как обычно. */
export async function act(path, body = {}, done = 'Готово') {
  try {
    const answer = await post(path, body)
    if (done) toast(answer.note || done, { undo: answer.change_id })
    return answer
  } catch (error) {
    toast(error.message, { bad: true })
    return null
  }
}

export function listen(handler) {
  listeners.add(handler)
  return () => listeners.delete(handler)
}

export function connect() {
  const source = new EventSource('/api/events?t=' + encodeURIComponent(token))
  source.onmessage = ({ data }) => {
    const event = JSON.parse(data)
    if (event.type === 'version') noteVersion(event.version)
    if (event.type === 'job' && !event.job.running) refresh() // задача закончилась: экраны перечитывают, что изменилось
    listeners.forEach(handler => handler(event))
  }
  source.onopen = refresh
  let hour = Math.floor(Date.now() / 3600000)
  const checkClock = () => {
    const now = Math.floor(Date.now() / 3600000)
    if (hour !== now && !document.hidden) { hour = now; refresh() }
  }
  setInterval(checkClock, 30000)
  document.addEventListener('visibilitychange', checkClock)
}

/** Состояние долгой задачи: {running, text, part, error, result} или null. */
export function useJob(key) {
  const [job, set] = useState(null)
  useEffect(() => {
    get('/today/job?key=' + key).then(answer => answer.key && set(answer), () => {})
    return listen(event => event.type === 'job' && event.job.key === key && set(event.job))
  }, [key])
  return job
}

// Навигация ----------------------------------------------------------------------------------------

export const go = route => { location.hash = route }
export function tradeLink(item, section) {
  const where = section || (['clothing', 'furniture'].includes(item.kind) ? 'shop' : 'racks')
  return '#/market/' + where + '/' + encodeURIComponent(item.ru)
}
export const parseRoute = hash => hash.replace(/^#?\/?/, '').split('/').map(decodeURIComponent)
const parts = () => parseRoute(location.hash)

export function useRoute() {
  const [route, set] = useState(parts)
  useEffect(() => {
    const change = () => set(parts())
    addEventListener('hashchange', change)
    return () => removeEventListener('hashchange', change)
  }, [])
  return route
}

// Формат ---------------------------------------------------------------------------------------------

export const cls = (...names) => names.flat().filter(Boolean).join(' ')

/** Область игры, к которой относится раздел или группа предметов. У каждой свой цвет в app.css. */
const AREAS = {
  plan: ['today', 'tasks'], people: ['neighbors'], food: ['kitchen', 'food', 'dish'], garden: ['farm', 'flowers', 'crop', 'seed', 'flower', 'wild'],
  nature: ['travel', 'catch', 'collections', 'critter', 'forage', 'fish', 'bug', 'shore'], goods: ['bag', 'shopping', 'market', 'codes', 'material', 'furniture', 'clothing', 'item'],
}
const AREA_OF = Object.fromEntries(Object.entries(AREAS).flatMap(([area, names]) => names.map(name => [name, 'area-' + area])))
/** Класс цвета по имени раздела, группы или по адресу: '/farm/plan' относится к саду. */
export const area = where => AREA_OF[where?.replace(/^#?\/?/, '').split('/')[0]]
export const num = value => value == null ? '?' : new Intl.NumberFormat('ru-RU').format(value)
export function plural(n, one, few, many) {
  const a = Math.abs(n) % 100, b = a % 10
  return a > 10 && a < 20 ? many : b === 1 ? one : b > 1 && b < 5 ? few : many
}
export const count = (n, one, few, many) => `${num(n)} ${plural(n, one, few, many)}`
export function ago(iso) {
  const minutes = (Date.now() - new Date(iso)) / 60000
  if (minutes < 2) return 'только что'
  if (minutes < 60) return `${count(Math.round(minutes), 'минуту', 'минуты', 'минут')} назад`
  if (minutes < 60 * 24) return `${count(Math.round(minutes / 60), 'час', 'часа', 'часов')} назад`
  return `${count(Math.round(minutes / 1440), 'день', 'дня', 'дней')} назад`
}
export function left(iso) {
  const minutes = Math.max(0, Math.round((new Date(iso) - Date.now()) / 60000))
  const days = Math.floor(minutes / 1440), hours = Math.floor(minutes / 60) % 24
  return days ? `${days} д ${hours} ч` : hours ? `${hours} ч ${minutes % 60} мин` : `${minutes} мин`
}
/** «30 декабря». Дата без времени это день календаря: в UTC она к западу от Гринвича стала бы вчерашней. */
export const date = iso => new Date(iso.length === 10 ? iso + 'T12:00' : iso).toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' })
export const time = iso => new Date(iso).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })
/** Текущее время для таймеров, обновляется раз в полминуты. */
export function useNow(every = 30000) {
  const [now, set] = useState(Date.now)
  useEffect(() => { const timer = setInterval(() => set(Date.now()), every); return () => clearInterval(timer) }, [every])
  return now
}

/** Время сервера прямо сейчас, «07:45». clock: ответ ядра, в нём есть смещение часового пояса. */
export function serverTime(clock) {
  const [, sign, hours, minutes] = /([+-])(\d\d):(\d\d)$/.exec(clock.local)
  return new Date(Date.now() + (sign === '-' ? -1 : 1) * (hours * 60 + +minutes) * 60000).toISOString().slice(11, 16)
}

// С новым часом меняются план, таймеры и обитатели, поэтому экраны перечитываются сами. Работает и после сна компьютера.
let hour = Math.floor(Date.now() / 3600000)
setInterval(() => {
  const now = Math.floor(Date.now() / 3600000)
  if (now !== hour) { hour = now; refresh() }
}, 15000)

// Всплывающее --------------------------------------------------------------------------------------------

let showOverlay = () => {}
export const bindOverlay = handler => { showOverlay = handler }
/** Короткое сообщение внизу экрана. options: {undo: change_id, bad: true, link: [адрес, подпись]} */
export const toast = (text, options = {}) => showOverlay('toast', { text, ...options })
/** Открывает боковую панель. render получает close(). options: {wide, center} */
export const openSheet = (title, render, options = {}) => showOverlay('sheet', { title, render, ...options })
export const closeSheet = () => showOverlay('close')
/** Карточка любого предмета: запас, защита, кому нравится, где взять, куда применить. */
export const openItem = id => showOverlay('item', { item: id })
/** Выбор предмета с поиском. kinds: ['crop', …], allow: список id, onPick(item) */
export const openPicker = options => showOverlay('picker', options)
export const dictate = options => showOverlay('voice', { title: 'Голосовой ввод', center: true, ...options })
export function confirm(title, text, yes, onYes, danger = true) {
  openSheet(title, close => html`<p>${text}</p><div class="row wrap">
    <${Button} kind=${danger ? 'danger' : 'main'} onClick=${() => { close(); onYes() }}>${yes}<//>
    <${Button} kind="ghost" onClick=${close}>Не сейчас<//></div>`, { center: true })
}

// Элементы --------------------------------------------------------------------------------------------------

/** Значки, у которых один смысл во всём приложении: деньги, доверие, эффект, вода. Цвет в app.css. */
const TRAITS = { coins: 'money', heart: 'heart', 'hand-heart': 'heart', lightning: 'effect', drop: 'water', 'drop-half': 'water', snowflake: 'water' }
export const Icon = ({ name, size, label }) => html`<svg class=${TRAITS[name] ? 'i trait-' + TRAITS[name] : 'i'} style=${size ? { width: size, height: size } : null}
  role=${label ? 'img' : null} aria-label=${label} aria-hidden=${label ? null : 'true'}><use href=${'/vendor/icons.svg#' + name} /></svg>`

/** kind: main (одно главное действие на экран), leaf, soft, ghost, danger */
export function Button({ kind = 'soft', icon, small, wide, busy, disabled, href, onClick, title, children, ...rest }) {
  const [waiting, wait] = useState(false)
  const press = async event => {
    const result = onClick?.(event)
    if (result?.then) { wait(true); try { await result } finally { wait(false) } }
  }
  const names = cls('btn', kind, small && 'small', wide && 'wide', !children && 'icon')
  const body = html`${icon && html`<${Icon} name=${waiting || busy ? 'hourglass-medium' : icon} />`}${children}`
  return href ? html`<a class=${names} href=${href} title=${title} ...${rest}>${body}</a>`
    : html`<button type="button" class=${names} title=${title} aria-label=${children ? null : title} disabled=${disabled || busy || waiting} onClick=${press} ...${rest}>${body}</button>`
}

export const Chip = ({ on, icon, children, onClick, title }) => html`<button type="button" class=${cls('chip', on && 'on')} aria-pressed=${!!on} title=${title} onClick=${onClick}>
  ${icon && html`<${Icon} name=${icon} />`}${children}</button>`

/** options: [[значение, подпись, иконка?], …] */
export const Segments = ({ value, options, onChange, label }) => html`<div class="segments" role="group" aria-label=${label}>
  ${options.map(([key, text, icon]) => html`<button type="button" key=${key} class=${cls(key === value && 'on')} aria-pressed=${key === value} onClick=${() => onChange(key)}>
    ${icon && html`<${Icon} name=${icon} />`}${text}</button>`)}</div>`

export const Switch = ({ on, onChange, children }) => html`<button type="button" class="switch" role="switch" aria-checked=${on ? 'true' : 'false'} onClick=${() => onChange(!on)}><i></i><span>${children}</span></button>`

export function Mic({ mode, label, onText, min, max }) {
  const title = 'Надиктовать · ' + label + ' (Alt+M)'
  return html`<button type="button" class="voice-mic" aria-label=${title} title=${title}
    onClick=${() => dictate({ mode, label, onText, min, max })}><${Icon} name="microphone" /></button>`
}

export const NameField = ({ value, onChange, placeholder, label }) => html`<span class="voice-field">
  <input class="input" value=${value} maxlength="40" placeholder=${placeholder} aria-label=${label} onInput=${e => onChange(e.target.value)} />
  <${Mic} mode="name" label=${label} onText=${onChange} /></span>`

/** Число с кнопками. value === null означает «неизвестно». clear: ниже min снова становится «неизвестно». */
export function Stepper({ value, onChange, min = 0, max = 9999, label = 'Количество', clear }) {
  const set = next => onChange(clear && next < min ? null : Math.min(max, Math.max(min, next)))
  return html`<span class="stepper">
    <button type="button" aria-label="Меньше" disabled=${value == null || value <= min && !clear} onClick=${() => set((value ?? 0) - 1)}><${Icon} name="minus" /></button>
    <input type="number" inputmode="numeric" aria-label=${label} value=${value ?? ''} placeholder="?" min=${min} max=${max}
      onFocus=${e => e.target.select()} onKeyDown=${e => e.key === 'Enter' && e.target.blur()}
      onChange=${e => e.target.value.trim() !== '' && Number.isFinite(+e.target.value) && set(Math.round(+e.target.value))} />
    <button type="button" aria-label="Больше" disabled=${value >= max} onClick=${() => set((value ?? 0) + 1)}><${Icon} name="plus" /></button>
    <${Mic} mode="number" label=${label} min=${min} max=${max} onText=${set} /></span>`
}

export const Search = ({ value, onChange, placeholder = 'Название на русском или английском', autofocus }) => html`<span class="search voice-field">
  <${Icon} name="magnifying-glass" /><input class="input" type="search" value=${value} placeholder=${placeholder} aria-label=${placeholder}
  autofocus=${autofocus} onInput=${e => onChange(e.target.value)} />
  <${Mic} mode="search" label=${placeholder} onText=${onChange} /></span>`

export const Field = ({ label, note, children }) => html`<label class="field"><span>${label}</span>${children}${note && html`<small class="muted">${note}</small>`}</label>`
export const Badge = ({ tone, icon, children, title }) => html`<span class=${cls('badge', tone)} title=${title}>${icon && html`<${Icon} name=${icon} />`}${children}</span>`
export const Bar = ({ value, max = 1, tone, label }) => html`<div class=${cls('bar', tone)} role="progressbar" aria-label=${label} aria-valuenow=${value} aria-valuemax=${max}><i style=${{ width: Math.min(100, 100 * value / (max || 1)) + '%' }}></i></div>`

/** Причины совета: список коротких строк. */
export const Why = ({ items, icon = 'check' }) => items?.length ? html`<ul class="why">${items.map(text => html`<li><${Icon} name=${icon} />${html`<span>${text}</span>`}</li>`)}</ul>` : null

export const Card = ({ title, icon, tone, flat, aside, onClick, children, ...rest }) => html`<${onClick ? 'button' : 'article'} class=${cls('card', flat && 'flat', tone && 'tone-' + tone, rest.class)} onClick=${onClick} style=${rest.style}>
  ${title && html`<div class="card-head">${icon && html`<${Icon} name=${icon} size="24px" />`}<h2>${title}</h2>${aside}</div>`}${children}<//>`

export const Section = ({ title, note, aside, children, ...rest }) => html`<section class=${cls('section', rest.class)}><header><h2>${title}</h2>${note && html`<span class="muted small">${note}</span>`}${aside}</header>${children}</section>`

export const Page = ({ title, note, aside, children }) => html`<div class="page">
  <header class="page-head"><div><h1>${title}</h1>${note && html`<p>${note}</p>`}</div>${aside && html`<div class="row wrap">${aside}</div>`}</header>${children}</div>`

export const Empty = ({ icon = 'planet', title, children, action }) => html`<div class="empty"><${Icon} name=${icon} /><h3>${title}</h3>${children && html`<p>${children}</p>`}${action}</div>`
export const Loading = () => html`<div class="loading" aria-label="Загрузка"><i></i><i></i><i></i></div>`
export const Fail = ({ error, retry }) => html`<${Empty} icon="warning-circle" title="Не получилось загрузить" action=${retry && html`<${Button} icon="arrows-clockwise" onClick=${retry}>Повторить<//>`}>${error}<//>`

/** Обёртка для данных useApi: загрузка, ошибка, готово. children: функция от данных. */
export function Load({ from, children }) {
  if (from.error) return html`<${Fail} error=${from.error} retry=${from.reload} />`
  return from.data && from.path ? children(from.data) : html`<${Loading} />`
}

const KIND_ICONS = { critter: 'fish', crop: 'carrot', forage: 'plant', furniture: 'armchair', clothing: 't-shirt', recipe: 'book-open', item: 'package', currency: 'coins', unknown: 'question' }

/** Картинка предмета с заглушкой, пока иконка не скачана. */
export function Art({ item, size }) {
  const [lost, lose] = useState(null)
  const name = item?.icon
  const spare = item?.cat === 'bug' ? 'bug-beetle' : item?.cat === 'shore' ? 'shrimp' : KIND_ICONS[item?.kind] || 'package'
  return html`<span class="art" style=${size ? { '--s': size + 'px' } : null}>${name && lost !== name
    && html`<img src=${'/icons/' + name} alt="" loading="lazy" decoding="async" onLoad=${event => event.target.classList.add('here')} onError=${() => lose(name)} />`}<${Icon} name=${spare} /></span>`
}

const SYLLABLES = [/([аеёиоуыэюя][ьъй]?)([бвгджзйклмнпрстфхцчшщ][аеёиоуыэюя])/gi, /([аеёиоуыэюя][бвгджзйклмнпрстфхцчшщ])([бвгджзйклмнпрстфхцчшщ][аеёиоуыэюя])/gi]
/** Места для переноса в длинных словах: без них узкая плитка рвёт «кольчатохвостый» где придётся. */
const hyphened = text => text.replace(/[а-яё]{11,}/gi, word => SYLLABLES.reduce((out, rule) => out.replace(rule, '$1\u00AD$2'), word))

/** Плитка предмета. qty: число, null (неизвестно) или undefined (не показывать). need: сколько нужно. title: подсказка вместо имени. */
export function Item({ item, qty, need, name = true, mark, off, picked, title = item.ru, onClick }) {
  const short = need != null && (qty ?? 0) < need
  const label = need != null ? `${qty ?? '?'}/${need}` : qty === undefined ? null : qty === null ? '?' : num(qty)
  return html`<button type="button" class=${cls('item', 'q' + (item.rarity || 1), off && 'off', picked && 'picked')} title=${title}
    onClick=${onClick || (() => openItem(item.id))}>
    <span class="item-pic"><${Art} item=${item} />${label != null && html`<span class=${cls('item-qty', short && 'short', qty === null && need == null && 'unknown')}>${label}</span>`}
    ${mark && html`<span class="item-mark"><${Icon} name=${mark} /></span>`}</span>${name && html`<span class="item-name">${hyphened(item.ru)}</span>`}</button>`
}

/** Строка предмета: картинка, имя, пояснение, справа любое содержимое. */
export const ItemRow = ({ item, qty, note, children, onClick }) => html`<div class="row">
  <button type="button" class="item-row grow" onClick=${onClick || (() => openItem(item.id))}>
    <span class=${cls('item-dot', 'q' + (item.rarity || 1))}><${Art} item=${item} /></span>
    <span class="grow"><span class="strong">${item.ru}${qty != null && html` <span class="muted">× ${num(qty)}</span>`}</span>${note && html`<div class="muted small">${note}</div>`}</span></button>${children}</div>`

export function Person({ person, size = 56 }) {
  const [lost, lose] = useState(false)
  return html`<span class="person" style=${{ '--s': size + 'px' }} title=${person.ru}>${person.icon && !lost
    ? html`<img src=${'/icons/' + person.icon} alt=${person.ru} onError=${() => lose(true)} />` : html`<${Icon} name="user-circle" size=${size * 0.7 + 'px'} />`}</span>`
}

const STATUS = {
  confirmed: ['seal-check', 'Подтверждено'], reported: ['seal-question', 'По одному источнику'],
  disputed: ['seal-warning', 'Источники расходятся'], unknown: ['question', 'Неизвестно'],
}
let factBook
/** Значок достоверности правила. По щелчку показывает текст и ссылки. id из data/mechanics.json. named: рядом название правила. */
export function Fact({ id, short, named }) {
  const [fact, set] = useState(null)
  useEffect(() => {
    factBook ||= get('/today/facts')
    factBook.then(book => set(book.facts[id]), () => { factBook = null })
  }, [id])
  if (!fact) return null
  const [icon, text] = STATUS[fact.status]
  return html`<button type="button" class=${cls('fact', fact.status)} title=${`${fact.title}: ${text.toLowerCase()}`} onClick=${() => openFact(fact)}><${Icon} name=${icon} />${named ? fact.title : !short && text}</button>`
}
export const openFact = fact => openSheet(fact.title, () => html`<${Badge} tone=${{ confirmed: 'leaf', reported: 'sun', disputed: 'sun', unknown: 'berry' }[fact.status]} icon=${STATUS[fact.status][0]}>${STATUS[fact.status][1]}<//>
  <p>${fact.text}</p>${fact.note && html`<p class="muted">${fact.note}</p>`}
  <div class="stack"><h3>Источники</h3>${fact.sources.map(source => html`<${Out} href=${source.url}>${source.title}<//>`)}</div>`)

/** Ссылка наружу: открывается в обычном браузере. */
export const Out = ({ href, children }) => html`<a href=${href} target="_blank" rel="noreferrer" onClick=${event => { event.preventDefault(); post('/desktop/open', { url: href }).catch(() => open(href, '_blank', 'noreferrer')) }}>${children} <${Icon} name="arrow-square-out" size="14px" /></a>`
