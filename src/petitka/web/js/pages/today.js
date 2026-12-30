// Сегодня: что полезнее всего сделать сейчас, список покупок и уже сделанное.
import { html, useState, useMemo, useApi, Load, Segments, Button, Icon, Art, Person, Card, Section, Empty, Stepper, Item, Fact, Badge,
  act, go, openItem, openSheet, cls, count, left, ago, num, useNow } from '../kit.js'

const KINDS = { gift: 'gift', talk: 'chat-circle-dots', request: 'clipboard-text', memo: 'note', dinner: 'fork-knife', cook: 'cooking-pot', sell: 'coins',
  trip: 'sailboat', donate: 'butterfly', plant: 'shovel', water: 'drop', harvest: 'basket', breed: 'flower-tulip', craft: 'hammer', check: 'scan' }
export const TIMES = [[10, '10 мин'], [20, '20 мин'], [30, '30 мин'], [0, 'Не спешу']]
const WEATHER = { spring: 'flower', summer: 'sun', autumn: 'leaf', winter: 'snowflake' }

/** Отметка карточки. Поездка сначала спрашивает, что удалось найти. */
export function finish(card) {
  if (card.kind === 'trip' && card.items.length) return openSheet('Что удалось найти?', close => html`<${Finds} card=${card} close=${close} />`)
  if (card.data?.ask) return go(card.route.replace(/^#/, ''))
  return act('/today/done', { id: card.id })
}

function Finds({ card, close }) {
  const [found, set] = useState({})
  const save = async () => { if (await act('/today/done', { id: card.id, extra: { caught: found } })) close() }
  return html`<p class="muted">Нажмите на то, что попалось. Количество добавится в сумку, а находка отметится в коллекции.</p>
    <div class="tiles">${card.items.map(({ item }) => html`<div class="stack tight" key=${item.id} style="justify-items:center">
      <${Item} item=${item} picked=${found[item.id] > 0} onClick=${() => set({ ...found, [item.id]: found[item.id] ? 0 : 1 })} />
      ${found[item.id] > 0 && html`<${Stepper} value=${found[item.id]} onChange=${qty => set({ ...found, [item.id]: qty })} />`}</div>`)}</div>
    <${Button} kind="main" icon="check-circle" onClick=${save}>${Object.values(found).some(Boolean) ? 'Записать находки' : 'Поездка была, новых находок нет'}<//>`
}

export function Action({ card, compact }) {
  const picture = card.items[0]?.item
  const line = card.blocked || card.why[0]
  const more = () => openSheet(card.title, () => html`<${Details} card=${card} />`)
  return html`<article class=${cls('today-act', card.blocked && 'blocked')}>
    ${card.blocked ? html`<span class="today-check" style="border-style:dashed" title="Пока не хватает"></span>`
      : html`<button type="button" class="today-check" aria-label=${'Отметить: ' + card.title} title="Готово" onClick=${() => finish(card)}><${Icon} name="check" /></button>`}
    <span class="today-pic">${picture ? html`<${Art} item=${picture} />` : card.person ? html`<${Person} person=${card.person} size=${46} />` : html`<${Icon} name=${KINDS[card.kind] || 'star'} size="30px" />`}
      ${picture && card.person && html`<${Person} person=${card.person} size=${28} />`}</span>
    <button type="button" class="today-text" onClick=${more}><span class="strong">${card.title}</span>${line && html`<span class="muted small">${line}</span>`}</button>
    ${!compact && html`<span class="today-meta">${card.daily && !card.blocked && html`<${Badge} tone="sun">сегодня<//>`}${html`<span>${Math.max(1, Math.round(card.minutes))} мин</span>`}</span>`}</article>`
}

function Details({ card }) {
  return html`<div class="stack">${card.blocked && html`<${Badge} tone="berry" icon="warning-circle">${card.blocked}<//>`}
      <h3>Почему это полезно</h3><ul class="why">${card.why.map(text => html`<li><${Icon} name="check" /><span>${text}</span></li>`)}</ul></div>
    ${card.items.length > 0 && html`<div class="tiles">${card.items.map(row => html`<${Item} key=${row.id} item=${row.item} qty=${row.qty > 1 ? row.qty : undefined} />`)}</div>`}
    ${card.needs.length > 0 && html`<div class="stack tight"><h3>Не хватает</h3>${card.needs.map(need => html`<span class="muted small">${need.why || ''} ${num(need.qty)}</span>`)}</div>`}
    ${card.facts.length > 0 && html`<div class="row wrap">${card.facts.map(id => html`<${Fact} key=${id} id=${id} />`)}</div>`}
    <div class="row wrap">${!card.blocked && html`<${Button} kind="leaf" icon="check-circle" onClick=${() => finish(card)}>Готово<//>`}
      <${Button} icon="arrow-right" href=${'#' + card.route.replace(/^#/, '')}>Открыть раздел<//></div>`
}

const HEIGHT = 216
/** Высота поверхности планеты в пикселях от верха картинки. share: место по ширине от 0 до 1 */
const surface = share => HEIGHT - 84 + 178 * (share - 0.56) ** 2
const TREES = [['tree-evergreen', 0.045, 58], ['house-simple', 0.115, 62], ['tree', 0.185, 56], ['tree-evergreen', 0.245, 40], ['flower-tulip', 0.3, 26], ['flower-tulip', 0.335, 20]]

/** Горизонт: солнце или луна идёт по небу от сброса до сброса, соседи стоят на планете. */
function Horizon({ data }) {
  useNow()
  const { clock, residents } = data
  const since = 1 - Math.max(0, new Date(clock.next_reset) - Date.now()) / 86400000
  const half = Math.min(1, Math.max(0, (clock.is_day ? since : since - 0.5) * 2))
  const orb = { left: 47 + 49 * half + '%', top: 104 - 66 * Math.sin(Math.PI * half) + 'px', color: clock.is_day ? '#ffd968' : '#fdf3cf' }
  const stars = useMemo(() => Array.from({ length: 34 }, (_, i) => [(i * 137.5) % 1000, (i * 53.3) % 120, 0.8 + (i % 3) * 0.6]), [])
  const mood = [6, 17, 18, 19].includes(clock.hour) ? 'dusk' : clock.is_day ? '' : 'dark'
  const busy = person => data.now.concat(data.later).some(card => card.person?.id === person.id)
  const place = index => residents.length === 1 ? 0.62 : 0.42 + 0.52 * index / (residents.length - 1)
  const curve = Array.from({ length: 41 }, (_, i) => `${i * 25},${surface(i / 40).toFixed(1)}`).join(' ')
  return html`<section class=${cls('today-hero', mood)} aria-label="Моя планета">
    <svg class="today-sky" viewBox=${`0 0 1000 ${HEIGHT}`} preserveAspectRatio="none" aria-hidden="true">
      ${mood === 'dark' && stars.map(([a, b, r]) => html`<circle cx=${a} cy=${b} r=${r} fill="#fff" opacity=".75" />`)}
      <polygon class="today-planet back" points=${`${curve} 1000,${HEIGHT} 0,${HEIGHT}`} transform="translate(-70 -16)" /><polygon class="today-planet" points=${`${curve} 1000,${HEIGHT} 0,${HEIGHT}`} /></svg>
    <span class="today-orb" style=${orb}><${Icon} name=${clock.is_day ? 'sun-fill' : 'moon-fill'} size="62px" /></span>
    ${TREES.map(([name, share, size]) => html`<span class="today-tree" key=${share} style=${{ left: share * 100 + '%', top: surface(share) + 8 + 'px' }}><${Icon} name=${name + '-fill'} size=${size + 'px'} /></span>`)}
    <div class="today-info"><h1>${new Date(clock.game_day + 'T12:00').toLocaleDateString('ru-RU', { weekday: 'long', day: 'numeric', month: 'long' }).replace(/^./, c => c.toUpperCase())}</h1>
      <p><${Icon} name="clock-countdown" />До нового дня ${left(clock.next_reset)}</p>
      <p><${Icon} name=${WEATHER[clock.season] || 'planet'} />${[clock.season_name, clock.is_day ? 'день, ночные обитатели с 18:00' : 'ночь, дневные обитатели с 6:00'].filter(Boolean).join(', ')}</p></div>
    ${residents.map((person, i) => html`<button type="button" key=${person.id} class="today-walker" style=${{ left: place(i) * 100 + '%', top: surface(place(i)) + 7 + 'px' }} title=${person.ru} onClick=${() => go('/neighbors/' + person.id)}>
      <${Person} person=${person} size=${residents.length > 7 ? 52 : 62} /><span class=${cls('today-dot', !busy(person) && 'ok')}><${Icon} name=${busy(person) ? 'dots-three' : 'check'} /></span></button>`)}</section>`
}

function Shopping({ rows }) {
  const [all, showAll] = useState(false)
  const shown = all ? rows : rows.slice(0, 7)
  return html`<${Card} title="Купить и собрать" icon="basket" aside=${rows.length > 0 && html`<${Badge}>${rows.filter(row => !row.got).length}<//>`}>
    ${rows.length === 0 ? html`<p class="muted">Для сегодняшних дел всего хватает.</p>` : html`<div>${shown.map(row => html`<div key=${row.key} class=${cls('today-buy', row.got && 'got')}>
      <button type="button" class=${cls('today-tick', row.got && 'on')} aria-pressed=${row.got} aria-label=${'Есть: ' + row.item.ru} onClick=${() => act('/today/got', { key: row.key, on: !row.got }, null)}><${Icon} name="check" size="13px" /></button>
      <button type="button" class=${'item-dot q' + (row.item.rarity || 1)} title=${row.item.ru} onClick=${() => row.fits.length ? openSheet(row.item.ru, () => html`<p class="muted">Подойдёт любое из этого:</p><div class="tiles">${row.fits.map(item => html`<${Item} key=${item.id} item=${item} />`)}</div>`) : openItem(row.item.id)}><${Art} item=${row.item} /></button>
      <span style="min-width:0"><div class="strong clip">${row.item.ru}</div><div class="muted small clip" title=${row.why.map(why => why.text).join('; ')}>${row.where || row.why[0]?.text}</div></span><span class="strong">${num(row.qty)}</span></div>`)}
      ${rows.length > 7 && html`<button type="button" class="today-more" onClick=${() => showAll(!all)}><${Icon} name=${all ? 'caret-up' : 'caret-down'} />${all ? 'Свернуть' : `Ещё ${rows.length - 7}`}</button>`}</div>`}<//>`
}

function Fresh({ info }) {
  if (!info.stock) return null
  const old = info.observed_at && Date.now() - new Date(info.observed_at) > 72 * 3600000
  return html`<${Card} flat><div class="row top"><${Icon} name=${old ? 'clock-countdown' : 'seal-check'} size="26px" /><div class="grow stack tight"><div class="strong">${old ? 'Запасы давно не сверялись' : 'Запасы свежие'}</div>
    <div class="muted small">${count(info.stock, 'предмет', 'предмета', 'предметов')}, последняя сверка ${info.observed_at ? ago(info.observed_at) : 'не проводилась'}${info.doubtful ? `. Под вопросом: ${info.doubtful}` : ''}</div>
      <div><${Button} small icon="scan" href="#/import">Обновить снимком<//></div></div></div><//>`
}

export default function Today() {
  const [minutes, setMinutes] = useState(null)
  const state = useApi('/today/plan' + (minutes === null ? '' : '?minutes=' + minutes))
  const [open, toggle] = useState('')
  const choose = value => { setMinutes(value); act('/settings/save', { minutes: value }, null) }
  const fold = (key, title, cards) => cards.length > 0 && html`<div><button type="button" class="today-more" aria-expanded=${open === key} onClick=${() => toggle(open === key ? '' : key)}>
    <${Icon} name=${open === key ? 'caret-up' : 'caret-down'} />${title} <span class="muted">${cards.length}</span></button>
    ${open === key && html`<div class="today-list">${cards.map(card => html`<${Action} key=${card.id} card=${card} />`)}</div>`}</div>`
  return html`<div class="page"><${Load} from=${state}>${data => {
    const total = Math.round(data.now.reduce((sum, card) => sum + card.minutes, 0))
    const empty = !data.now.length && !data.later.length && !data.blocked.length
    return html`<${Horizon} data=${data} />
      <div class="split"><div class="stack loose">
        <div class="today-bar"><${Segments} label="Сколько есть времени" value=${data.minutes} options=${TIMES} onChange=${choose} />
          <span class="muted">${data.now.length ? `${count(data.now.length, 'дело', 'дела', 'дел')}, около ${count(total, 'минуты', 'минут', 'минут')}` : ''}</span></div>
        ${data.now.length > 0 && html`<div class="today-list">${data.now.map(card => html`<${Action} key=${card.id} card=${card} />`)}</div>`}
        ${empty && (data.done.length ? html`<${Empty} icon="confetti" title="На сегодня всё">Новый игровой день начнётся через ${left(data.clock.next_reset)}.<//>`
          : html`<${Empty} icon="scan" title="Покажите Петитке свою планету" action=${html`<${Button} kind="main" icon="scan" href="#/import">Добавить снимок сумки<//>`}>Нужны соседи и запасы. Хватит снимка экрана с открытой сумкой, остальное можно отметить парой нажатий.<//>`)}
        ${!empty && !data.now.length && html`<p class="muted">В это время ничего не помещается. Выберите больше минут или загляните ниже.</p>`}
        ${fold('later', 'Если останется время', data.later)}${fold('blocked', 'Ждёт материалов', data.blocked)}
        ${data.done.length > 0 && html`<div><button type="button" class="today-more" aria-expanded=${open === 'done'} onClick=${() => toggle(open === 'done' ? '' : 'done')}><${Icon} name=${open === 'done' ? 'caret-up' : 'caret-down'} />Сделано сегодня <span class="muted">${data.done.length}</span></button>
          ${open === 'done' && html`<div class="stack tight">${data.done.map(row => html`<div class="row" key=${row.id}><button type="button" class="today-check on" title="Снять отметку" aria-label=${'Снять отметку: ' + row.title} onClick=${() => act('/today/undone', { id: row.id }, 'Отметка снята')}><${Icon} name="check" /></button><span class="muted">${row.title}</span></div>`)}</div>`}</div>`}
      </div><aside class="stack loose"><${Shopping} rows=${data.shopping} /><${Goals} goals=${data.goals} /><${Fresh} info=${data.freshness} /></aside></div>`
  }}<//></div>`
}

function Goals({ goals }) {
  if (!goals.length) return null
  const routes = { dish: '/kitchen/', flower: '/flowers/', crop: '/farm', critter: '/collections', item: '' }
  return html`<${Card} title="Мои цели" icon="target">${goals.map(goal => html`<div class="row" key=${goal.goal}>
    <button type="button" class="item-row grow" onClick=${() => goal.type === 'item' ? openItem(goal.id) : go(routes[goal.type] + (routes[goal.type].endsWith('/') ? goal.id : ''))}>
      <span class=${'item-dot q' + (goal.item.rarity || 1)}><${Art} item=${goal.item} /></span><span class="grow strong">${goal.item.ru}${goal.qty > 1 ? ` × ${goal.qty}` : ''}</span></button>
    <${Button} kind="ghost" small icon="x" title="Убрать цель" onClick=${() => act('/today/goal/remove', { goal: goal.goal }, 'Цель убрана')} /></div>`)}<//>`
}
