import { html, useApi, useEffect, useRef, useState, listen, act, openSheet, toast, Segments, Button, Icon, Load, Switch } from './kit.js'
import { editPin } from './pin.js'

/** Разделы оверлея в порядке меню: подпись и значок. */
export const sections = {
  today: ['Дела', 'sun-horizon'], shopping: ['Покупки', 'basket'], catch: ['Поймать', 'binoculars'], tasks: ['Задания', 'list-checks'],
  neighbors: ['Соседи', 'users-three'], kitchen: ['Кухня', 'cooking-pot'], farm: ['Огород', 'carrot'], flowers: ['Цветы', 'flower-tulip'],
  bag: ['Сумка', 'backpack'], import: ['Импорт', 'scan'], travel: ['Поездки', 'sailboat'], collections: ['Коллекции', 'butterfly'],
  market: ['Рынок', 'storefront'], codes: ['Коды', 'ticket'],
}
export const PINNED = 5
/** Разделы, у которых в главном окне другой адрес. */
const IN_WINDOW = { shopping: ['today', 'shopping'], codes: ['today', 'codes'], catch: ['collections'] }
const join = parts => '/' + parts.map(encodeURIComponent).join('/')

/** Адрес из оверлея на языке главного окна. null: там открывать нечего. */
export function windowRoute([name, ...rest]) {
  if (IN_WINDOW[name]) return join(IN_WINDOW[name])
  return Object.hasOwn(sections, name) ? join([name, ...rest]) : null
}

/** Адрес из главного окна на языке оверлея. Раздела, которого здесь нет, не открываем. */
export function panelRoute([name, ...rest]) {
  if (name === 'today' && IN_WINDOW[rest[0]]) return [rest[0]]
  return Object.hasOwn(sections, name) || name === 'menu' || name === 'setup' ? [name, ...rest] : ['']
}

export const openOverlay = () => act('/desktop/swap', { overlay: true }, null)
export const openWindow = () => act('/desktop/swap', { overlay: false }, null)
export const keys = text => (text || '').split('+').map(key => key[0].toUpperCase() + key.slice(1)).join('+')
export const tools = { find: ['Поиск', 'magnifying-glass'], voice: ['Голос', 'microphone'], shot: ['Снимок', 'camera'] }

export function useDesktop() {
  const state = useApi('/desktop/status')
  useEffect(() => listen(event => { if (event.type === 'desktop') state.reload() }), [state.reload])
  return state
}

const change = fields => act('/desktop/compact', fields, null)
export const setPanelButtons = buttons => change({ buttons })

export function Transparency({ desktop }) {
  const saved = Math.round((1 - desktop.opacity) * 100)
  const [value, set] = useState(saved)
  const pending = useRef()
  useEffect(() => { if (!pending.current) set(saved) }, [saved])

  const slide = async (event, preview) => {
    const next = event.target.valueAsNumber
    set(next)
    if (preview && !desktop.compact) return
    const busy = pending.current
    pending.current = { opacity: (100 - next) / 100, preview }
    if (busy) return
    while (pending.current) {
      const request = pending.current
      const result = await change(request)
      if (pending.current === request) {
        pending.current = null
        if (!result) set(saved)
      }
    }
  }

  return html`<label class="panel-opacity">
    <span>Прозрачность фона</span><b>${value}%</b>
    <input type="range" min="0" max="100" step="1" value=${value} aria-label="Прозрачность фона оверлея" aria-valuetext=${value + '%'}
      onInput=${event => slide(event, true)} onChange=${event => slide(event, false)} />
  </label>`
}

function Arrange({ options, current, onChange, minimum = 0, maximum = 99 }) {
  const move = (from, delta) => {
    const copy = [...current]
    copy.splice(from + delta, 0, ...copy.splice(from, 1))
    return onChange(copy)
  }
  const flip = key => {
    if (current.includes(key)) return onChange(current.filter(item => item !== key))
    if (current.length >= maximum) return toast(`В ряду помещается ${maximum}. Сначала уберите один раздел.`, { bad: true })
    return onChange([...current, key])
  }
  const order = [...current, ...Object.keys(options).filter(key => !current.includes(key))]
  return html`<div class="panel-order">${order.map(key => {
    const index = current.indexOf(key), [label, icon] = options[key]
    return html`<div key=${key}>
      <button type="button" class="panel-pick" aria-pressed=${index >= 0} disabled=${index >= 0 && current.length <= minimum}
        onClick=${() => flip(key)}>
        <${Icon} name=${index >= 0 ? 'check-square' : 'square'} /><${Icon} name=${icon} />${label}</button>
      ${index >= 0 && html`<${Button} small kind="ghost" title=${'Левее · ' + label} icon="arrow-left" disabled=${index === 0} onClick=${() => move(index, -1)} />
        <${Button} small kind="ghost" title=${'Правее · ' + label} icon="arrow-right" disabled=${index === current.length - 1} onClick=${() => move(index, 1)} />`}
    </div>`
  })}</div>`
}

export function PanelOptions({ desktop }) {
  return html`<div class="stack panel-options">
    <${Switch} on=${desktop.buttons} onChange=${setPanelButtons}>Только кнопки<//>
    ${desktop.buttons && html`<${Transparency} desktop=${desktop} />`}
    <div class="row wrap between"><strong>Размер кнопок</strong>
      <${Segments} label="Размер кнопок" options=${[['small', 'Малые'], ['normal', 'Средние'], ['large', 'Крупные']]}
        value=${desktop.size} onChange=${size => change({ size })} /></div>
    <${Switch} on=${desktop.labels} onChange=${labels => change({ labels })}>Подписи разделов<//>
    <div class="row wrap"><${Button} small icon="grid-four" onClick=${customizePanel}>Выбрать кнопки и порядок<//>
      <${Button} small icon="push-pin" onClick=${editPin}>Закреплённая цель<//></div>
  </div>`
}

function Layout() {
  const state = useDesktop()
  return html`<${Load} from=${state}>${data => html`
    <p class="muted small">До пяти разделов в ряду, остальные в «Ещё».</p>
    <h3>Разделы</h3><${Arrange} options=${sections} current=${data.tabs} minimum=${1} maximum=${PINNED} onChange=${tabs => change({ tabs })} />
    <h3>Действия</h3><${Arrange} options=${tools} current=${data.tools} onChange=${tools => change({ tools })} />
    <${Button} icon="arrow-counter-clockwise" small onClick=${() => change({ reset: true })}>Вернуть исходные кнопки<//>`}<//>`
}
export const customizePanel = () => openSheet('Кнопки оверлея', () => html`<${Layout} />`)
