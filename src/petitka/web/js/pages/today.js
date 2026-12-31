// Сегодня: что полезнее всего сделать сейчас, список покупок и уже сделанное.
import { html, useState, useEffect, useMemo, useApi, Load, Segments, Button, Icon, Art, Person, Card, Empty, Item, ItemRow, Fact, Badge,
  act, get, post, go, openItem, openSheet, cls, count, left, ago, date, time, num, toast, useNow, useJob, isCompact, Out, tradeLink } from '../kit.js'
import { openCatch } from './travel.js'
import { Pinned, editPin } from '../pin.js'

const KINDS = { gift: 'gift', talk: 'chat-circle-dots', request: 'clipboard-text', memo: 'note', dinner: 'fork-knife', cook: 'cooking-pot', sell: 'coins',
  trip: 'sailboat', donate: 'butterfly', plant: 'shovel', water: 'drop', harvest: 'basket', breed: 'flower-tulip', craft: 'hammer', check: 'scan' }
export const TIMES = [[10, '10 мин'], [20, '20 мин'], [30, '30 мин'], [0, 'Не спешу']]
const WEATHER = { spring: 'flower', summer: 'sun', autumn: 'leaf', winter: 'snowflake' }

/** Отметка карточки. Поездка сначала спрашивает, где высадились и что удалось найти. */
export function finish(card) {
  if (card.kind === 'trip') return get('/travel/place?id=' + encodeURIComponent(card.data.place)).then(openCatch, error => toast(error.message, { bad: true }))
  return act('/today/done', { id: card.id, seen: card.stamp })
}

const SECTIONS = { travel: 'Экспедиции', neighbors: 'Соседи', kitchen: 'Кухня', farm: 'Огород', flowers: 'Цветы' }

/** Раздел, который не посчитался. Остальной план при этом верен. */
export const Broken = ({ names }) => names.length > 0 && html`<${Card} flat><div class="row top"><${Icon} name="warning-circle" size="24px" /><div class="grow stack tight"><div class="strong">Не посчиталось: ${names.map(name => SECTIONS[name]).join(', ')}</div>
  <div class="muted small">Остальные советы верны. Причина записана в журнал, он есть в настройках.</div></div></div><//>`

const Waiting = ({ cards }) => html`<div class="today-list">${cards.map(card => html`<${Action} key=${card.id} card=${card} />`)}</div>`

export function Action({ card, compact }) {
  const picture = card.face
  const line = card.blocked || card.why[0]
  const more = () => openSheet(card.title, close => html`<${Details} card=${card} close=${close} />`)
  return html`<article class=${cls('today-act', card.blocked && 'blocked')}>
    ${card.blocked ? html`<span class="today-check" style="border-style:dashed" title="Пока не хватает"></span>`
      : html`<button type="button" class="today-check" aria-label=${'Отметить: ' + card.title} title="Готово" onClick=${() => finish(card)}><${Icon} name="check" /></button>`}
    <span class=${cls('today-pic', !picture && card.person && 'face')}>${picture ? html`<${Art} item=${picture} />` : card.person ? html`<${Person} person=${card.person} size=${58} />` : html`<${Icon} name=${KINDS[card.kind] || 'star'} size="30px" />`}
      ${picture && card.person && html`<${Person} person=${card.person} size=${28} />`}</span>
    <button type="button" class="today-text" onClick=${more}><span class="strong">${card.title}</span>${line && html`<span class="muted small">${line}</span>`}</button>
    ${!compact && html`<span class="today-meta">${card.daily && !card.blocked && html`<${Badge} tone="sun">сегодня<//>`}${html`<span>${Math.max(1, Math.round(card.minutes))} мин</span>`}</span>`}</article>`
}

const VISIT = { talk: () => 'Поговорить', gift: card => 'Подарить: ' + card.items[0].item.ru, request: card => card.title.split(': ').slice(1).join(': ') ? 'Просьба: ' + card.title.split(': ').slice(1).join(': ') : 'Выполнить просьбу', memo: () => 'Задание доверия' }

/** Все дела с одним соседом на одной карточке. */
function Visit({ person, cards, compact }) {
  return html`<article class="today-act today-visit"><span class="today-pic face"><${Person} person=${person} size=${58} /></span>
    <div>${compact ? html`<span class="strong">${person.ru}</span>`
      : html`<button type="button" class="today-text" onClick=${() => go('/neighbors/' + person.id)}><span class="strong">${person.ru}</span></button>`}
      <div class="today-steps">${cards.map(card => html`<div class="today-step" key=${card.id}><button type="button" class="today-check" aria-label=${'Отметить: ' + card.title} title="Готово" onClick=${() => finish(card)}><${Icon} name="check" /></button>
        <button type="button" class="today-text" onClick=${() => openSheet(card.title, close => html`<${Details} card=${card} close=${close} />`)}><span class="strong">${VISIT[card.kind](card)}</span>${!compact && card.kind !== 'talk' && html` <span class="muted small">${card.why[0]}</span>`}</button></div>`)}</div></div>
    ${!compact && html`<span class="today-meta">${cards.some(card => card.daily) && html`<${Badge} tone="sun">сегодня<//>`}<span>${Math.max(1, Math.round(cards.reduce((sum, card) => sum + card.minutes, 0)))} мин</span></span>`}</article>`
}

/** Список дел. Разговор, подарок и просьба одного соседа собираются в один визит. */
export function Actions({ cards, compact }) {
  const seen = new Set()
  return html`<div class="today-list">${cards.map(card => {
    if (!card.person || !VISIT[card.kind]) return html`<${Action} key=${card.id} card=${card} compact=${compact} />`
    if (seen.has(card.person.id)) return null
    seen.add(card.person.id)
    const order = ['talk', 'gift', 'request', 'memo']
    const visit = cards.filter(other => other.person?.id === card.person.id && VISIT[other.kind]).sort((a, b) => order.indexOf(a.kind) - order.indexOf(b.kind))
    return html`<${Visit} key=${'visit:' + card.person.id} person=${card.person} cards=${visit} compact=${compact} />`
  })}</div>`
}

/** Подробности дела. Окно закрывается само, когда дело сделано или план предложил вместо него другое. */
function Details({ card, close }) {
  const { data } = useApi('/today/plan?minutes=0')
  const stale = data && ![...data.now, ...data.later, ...data.blocked].some(row => row.id === card.id && row.stamp === card.stamp)
  useEffect(() => { if (stale) close() }, [stale])
  return html`<div class="stack">${card.blocked && html`<${Badge} tone="berry" icon="warning-circle">${card.blocked}<//>`}
      <h3>Почему это полезно</h3><ul class="why">${card.why.map(text => html`<li><${Icon} name="check" /><span>${text}</span></li>`)}</ul></div>
    ${card.items.length > 0 && html`<div class="tiles">${card.items.map(row => html`<${Item} key=${row.id} item=${row.item} qty=${row.qty > 1 ? row.qty : undefined} />`)}</div>`}
    ${card.needs.length > 0 && html`<div class="stack tight"><h3>Не хватает</h3>${card.needs.map(need => html`<div class="row between"><span>${need.name}</span><span class="strong nowrap">${num(need.qty)}</span></div>`)}</div>`}
    ${card.facts.length > 0 && html`<div class="row wrap">${card.facts.map(id => html`<${Fact} key=${id} id=${id} named />`)}</div>`}
    <div class="row wrap">${!card.blocked && html`<${Button} kind="leaf" icon="check-circle" onClick=${() => finish(card)}>Готово<//>`}
      ${!isCompact && html`<${Button} icon="arrow-right" href=${'#' + card.route.replace(/^#/, '')}>Открыть раздел<//>`}</div>`
}

const HEIGHT = 216
/** Высота поверхности планеты в пикселях от верха картинки. share: место по ширине от 0 до 1 */
const surface = share => HEIGHT - 84 + 178 * (share - 0.56) ** 2
const TREES = [['tree-evergreen', 0.045, 58], ['house-simple', 0.115, 62], ['tree', 0.185, 56], ['tree-evergreen', 0.245, 40], ['flower-tulip', 0.3, 26], ['flower-tulip', 0.335, 20]]

/** Горизонт: солнце или луна идёт по небу от сброса до сброса, соседи стоят на планете. */
function Horizon({ data, codes }) {
  useNow()
  const desktop = useApi('/desktop/status').data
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
      <polygon class="today-planet back" points=${`${curve} 1000,${HEIGHT} 0,${HEIGHT}`} transform="translate(-70 -16) scale(1.1 1)" /><polygon class="today-planet" points=${`${curve} 1000,${HEIGHT} 0,${HEIGHT}`} /></svg>
    <span class="today-orb" style=${orb}><${Icon} name=${clock.is_day ? 'sun-fill' : 'moon-fill'} size="62px" /></span>
    ${TREES.map(([name, share, size]) => html`<span class="today-tree" key=${share} style=${{ left: share * 100 + '%', top: surface(share) + 8 + 'px' }}><${Icon} name=${name + '-fill'} size=${size + 'px'} /></span>`)}
    <div class="today-info"><h1>${new Date(clock.game_day + 'T12:00').toLocaleDateString('ru-RU', { weekday: 'long', day: 'numeric', month: 'long' }).replace(/^./, c => c.toUpperCase())}</h1>
      <p><${Icon} name="clock-countdown" />До нового дня ${left(clock.next_reset)}</p>
      <p title=${clock.is_day ? 'Ночные обитатели с 18:00' : 'Дневные обитатели с 6:00'}><${Icon} name=${WEATHER[clock.season] || 'planet'} />${[clock.season_name, clock.is_day ? 'День до 18:00' : 'Ночь до 6:00'].filter(Boolean).join(' · ')}</p></div>
    ${residents.map((person, i) => html`<button type="button" key=${person.id} class="today-walker" style=${{ left: place(i) * 100 + '%', top: surface(place(i)) + 7 + 'px' }} title=${person.ru} onClick=${() => go('/neighbors/' + person.id)}>
      <${Person} person=${person} size=${residents.length > 7 ? 52 : 62} /><span class=${cls('today-dot', !busy(person) && 'ok')}><${Icon} name=${busy(person) ? 'dots-three' : 'check'} /></span></button>`)}
    <div class="today-dock">
      <${Button} small icon="ticket" onClick=${() => openSheet('Промокоды', () => html`<${Codes} />`)}>Промокоды ${codes > 0 && html`<span class="count">${codes}</span>`}<//>
      <${Button} small icon="snowflake" href="#/tasks">Сезон и базар<//>
      <${Button} small icon="storefront" href="#/market">Торговля<//>
      ${desktop?.available && html`<${Button} small icon="picture-in-picture" title="Открыть панель поверх игры" onClick=${() => act('/desktop/compact', { show: true }, null)}>Панель<//>`}
    </div></section>`
}

export function Shopping({ rows, known }) {
  const [all, showAll] = useState(false)
  const shown = all ? rows : rows.slice(0, 7)
  return html`<${Card} title="Купить и собрать" icon="basket" aside=${rows.length > 0 && html`<${Badge}>${rows.filter(row => !row.got).length}<//>`}>
    ${rows.length === 0 ? html`<p class="muted">${known ? 'Для сегодняшних дел всего хватает.' : 'Список появится, когда Петитка узнает, что лежит в сумке.'}</p>` : html`<div>${shown.map(row => html`<div key=${row.key} class=${cls('today-buy', row.got && 'got')}>
      <button type="button" class=${cls('today-tick', row.got && 'on')} aria-pressed=${row.got} aria-label=${'Есть: ' + row.item.ru} onClick=${() => act('/today/got', { key: row.key, on: !row.got }, null)}><${Icon} name="check" size="13px" /></button>
      <button type="button" class=${'item-dot q' + (row.item.rarity || 1)} title=${row.item.ru} onClick=${() => row.fits.length ? openSheet(row.item.ru, () => html`<p class="muted">Подойдёт любое из этого:</p><div class="tiles">${row.fits.map(item => html`<${Item} key=${item.id} item=${item} />`)}</div>`) : openItem(row.item.id)}><${Art} item=${row.item} /></button>
      <span style="min-width:0"><div class="strong">${row.item.ru}</div><div class="muted small" title=${row.why.map(why => why.text).join('; ')}>${row.where || row.why[0]?.text}</div></span>
      <span class="strong row">${num(row.qty)}${!row.fits.length && !row.got && html`<a class="today-find" href=${tradeLink(row.item)} aria-label=${'Где купить ' + row.item.ru} title=${'Где купить ' + row.item.ru}><${Icon} name="storefront" /></a>`}</span></div>`)}
      ${rows.length > 7 && html`<button type="button" class="today-more" onClick=${() => showAll(!all)}><${Icon} name=${all ? 'caret-up' : 'caret-down'} />${all ? 'Свернуть' : `Ещё ${rows.length - 7}`}</button>`}</div>`}<//>`
}

function Fresh({ info }) {
  if (!info.stock) return null
  const old = info.observed_at && Date.now() - new Date(info.observed_at) > 72 * 3600000
  return html`<${Card} flat><div class="row top"><${Icon} name=${old ? 'clock-countdown' : 'seal-check'} size="26px" /><div class="grow stack tight"><div class="strong">${old ? 'Запасы давно не сверялись' : 'Запасы свежие'}</div>
    <div class="muted small">${count(info.stock, 'предмет', 'предмета', 'предметов')}, последняя сверка ${info.observed_at ? ago(info.observed_at) : 'не проводилась'}${info.doubtful ? `. Под вопросом: ${info.doubtful}` : ''}</div>
      <div><${Button} small icon="scan" href="#/import">Обновить снимком<//></div></div></div><//>`
}

export default function Today({ args = [] }) {
  const news = useNews().data
  const state = useApi('/today/plan')
  const [open, toggle] = useState('')
  useEffect(() => {
    if (args[0] === 'shopping' && state.data) document.querySelector('.today-shopping')?.scrollIntoView({ block: 'start' })
  }, [args[0], !!state.data])
  const choose = minutes => act('/settings/save', { minutes }, null)
  const fold = (key, title, cards) => cards.length > 0 && html`<div><button type="button" class="today-more" aria-expanded=${open === key} onClick=${() => toggle(open === key ? '' : key)}>
    <${Icon} name=${open === key ? 'caret-up' : 'caret-down'} />${title} <span class="muted">${cards.length}</span></button>
    ${open === key && html`<${key === 'blocked' ? Waiting : Actions} cards=${cards} />`}</div>`
  return html`<div class="page"><${Load} from=${state}>${data => {
    const total = Math.round(data.now.reduce((sum, card) => sum + card.minutes, 0))
    const empty = !data.now.length && !data.later.length && !data.blocked.length
    return html`<${Horizon} data=${data} codes=${news?.codes.filter(row => !row.used).length} />
      <div class="split"><div class="stack loose">
        <div class="today-bar"><${Segments} label="Сколько есть времени" value=${data.minutes} options=${TIMES} onChange=${choose} />
          <span class="muted">${data.now.length ? `${count(data.now.length, 'дело', 'дела', 'дел')}, около ${count(total, 'минуты', 'минут', 'минут')}` : ''}</span></div>
        <${Broken} names=${data.broken} />
        ${!empty && !data.residents.length && html`<${Card} flat><div class="row top"><${Icon} name="users-three" size="26px" /><div class="grow stack tight"><div class="strong">Кто живёт на вашей планете?</div>
          <div class="muted small">Отметьте соседей, и здесь появятся подарки, просьбы и совместные ужины.</div><div><${Button} small icon="users-three" href="#/neighbors">Отметить соседей<//></div></div></div><//>`}
        ${!empty && !data.freshness.stock && html`<${Card} flat><div class="row top"><${Icon} name="backpack" size="26px" /><div class="grow stack tight"><div class="strong">Что лежит в сумке?</div>
          <div class="muted small">Без запасов Петитка не советует подарки и блюда наугад. Хватит снимка экрана с открытой сумкой.</div><div><${Button} small icon="scan" href="#/import">Показать сумку<//></div></div></div><//>`}
        ${data.now.length > 0 && html`<${Actions} cards=${data.now} />`}
        ${empty && (data.done.length ? html`<${Empty} icon="confetti" title="На сегодня всё">Новый игровой день начнётся через ${left(data.clock.next_reset)}.<//>`
          : html`<${Empty} icon="scan" title="Покажите Петитке свою планету" action=${html`<${Button} kind="main" icon="scan" href="#/import">Добавить снимок сумки<//>`}>Нужны соседи и запасы. Хватит снимка экрана с открытой сумкой, остальное можно отметить парой нажатий.<//>`)}
        ${!empty && !data.now.length && html`<p class="muted">В это время ничего не помещается. Выберите больше минут или загляните ниже.</p>`}
        ${fold('later', 'Если останется время', data.later)}${fold('blocked', 'Ждёт материалов', data.blocked)}
        ${data.done.length > 0 && html`<div><button type="button" class="today-more" aria-expanded=${open === 'done'} onClick=${() => toggle(open === 'done' ? '' : 'done')}><${Icon} name=${open === 'done' ? 'caret-up' : 'caret-down'} />Сделано сегодня <span class="muted">${data.done.length}</span></button>
          ${open === 'done' && html`<div class="stack tight">${data.done.map(row => html`<div class="row" key=${row.id}><button type="button" class="today-check on" title="Снять отметку" aria-label=${'Снять отметку: ' + row.title} onClick=${() => act('/today/undone', { id: row.id }, 'Отметка снята')}><${Icon} name="check" /></button><span class="muted">${row.title}</span></div>`)}</div>`}</div>`}
      </div><aside class="stack loose"><${Goals} goals=${data.goals} pin=${data.pinned} />
        <${SeasonWarning} groups=${news?.deadlines} />
        <div class="today-shopping"><${Shopping} rows=${data.shopping} known=${data.freshness.stock > 0} /></div>
        <${GameNow} data=${news} /><${Fresh} info=${data.freshness} /></aside></div>`
  }}<//></div>`
}

function Goals({ goals, pin }) {
  const routes = { dish: '/kitchen/', flower: '/flowers/', crop: '/farm', critter: '/collections', item: '' }
  return html`<${Card} title="Мои цели" icon="target"
    aside=${html`<${Button} small icon=${pin ? 'pencil-simple' : 'push-pin'} onClick=${editPin}>${pin ? 'Изменить' : 'Закрепить'}<//>`}>
    <${Pinned} pin=${pin} />
    ${goals.map(goal => html`<div class="row" key=${goal.goal}>
    <button type="button" class="item-row grow" onClick=${() => goal.type === 'item' ? openItem(goal.id) : go(routes[goal.type] + (routes[goal.type].endsWith('/') ? goal.id : ''))}>
      <span class=${'item-dot q' + (goal.item.rarity || 1)}><${Art} item=${goal.item} /></span><span class="grow strong">${goal.item.ru}${goal.qty > 1 ? ` × ${goal.qty}` : ''}</span></button>
    <${Button} kind="ghost" small icon="push-pin" title="Закрепить на панели" aria-pressed=${pin?.goal === goal.goal}
      onClick=${() => pin?.goal === goal.goal ? editPin() : act('/today/pin', { goal: goal.goal }, 'Цель закреплена')} />
    <${Button} kind="ghost" small icon="x" title="Убрать цель" onClick=${() => act('/today/goal/remove', { goal: goal.goal }, 'Цель убрана')} /></div>`)}<//>`
}

function useNews() {
  const state = useApi('/today/news')
  const now = useNow()
  if (!state.data) return state
  const active = row => !row.until || Date.parse(row.until) > now
  return { ...state, data: { ...state.data, codes: state.data.codes.filter(active), deadlines: (state.data.deadlines || []).filter(active) } }
}

function SeasonList({ groupKey }) {
  const state = useNews()
  const mark = item => act('/travel/mark', { ids: [item.id], field: 'caught', value: true }, 'Поимка отмечена')
  return html`<${Load} from=${state}>${data => {
    const group = data.deadlines.find(row => row.key === groupKey)
    if (!group) return html`<${Empty} icon="check-circle" title="В списке больше никого нет" />`
    return html`<p class="muted small">До ${group.server_time} по времени сервера. Здесь только те, кого нет в сумке и в коллекции.</p>
      <div class="stack">${group.items.map(item => html`<${ItemRow} key=${item.id} item=${item}
        note=${item.now ? 'Можно встретить сейчас · ' + item.where : item.where}>
        <${Button} small icon="check" title=${'Отметить поимку · ' + item.ru} onClick=${() => mark(item)} /><//>`)}</div>`
  }}<//>`
}

function SeasonWarning({ groups }) {
  if (!groups?.length) return null
  return html`<${Card} tone="sun" icon="clock-countdown" title="Успеть поймать">
    ${groups.map(group => html`<div class="stack tight" key=${group.key}>
      <strong>${group.title}</strong>
      <span class="small">До ${group.server_time} по серверу · ${left(group.until)}</span>
      <span class="small muted">${group.items.slice(0, 3).map(item => item.ru).join(', ')}${group.items.length > 3 && '…'}</span>
      <div><${Button} small icon="binoculars" onClick=${() => openSheet(group.title, () => html`<${SeasonList} groupKey=${group.key} />`)}>
        Где найти · ${count(group.items.length, 'вид', 'вида', 'видов')}<//></div></div>`)}
  <//>`
}

function GameNow({ data }) {
  if (!data) return null
  const soon = data.events.find(row => row.started && row.until)
  return html`<${Card} title="Сейчас в игре" icon="planet"><div class="stack tight">
      ${data.timers.map(timer => html`<div class="row between" key=${timer.title + timer.at}><span class="row" style="gap:8px"><${Icon} name=${timer.icon} />${timer.title}</span><span class="strong nowrap">${left(timer.at)}</span></div>`)}</div>
    <div class="row wrap">
      ${data.events.length > 0 && html`<${Button} small icon="calendar-star" title=${soon ? `${soon.name}: ещё ${left(soon.until)}` : ''} onClick=${() => openSheet('События', () => html`<${Events} rows=${data.events} />`)}>События ${data.events.length}<//>`}</div><//>`
}

async function copyCode(row) {
  try { await navigator.clipboard.writeText(row.code) }
  catch { return toast('Не удалось скопировать. Выделите код вручную.', { bad: true }) }
  if (!row.copied) {
    try { await post('/today/code', { code: row.code, copied: true }) }
    catch { return toast('Код скопирован, но отметку сохранить не удалось.', { bad: true }) }
  }
  toast('Код скопирован')
}

function CodeRow({ row }) {
  const toggle = () => act('/today/code', { code: row.code, used: !row.used }, row.used ? 'Отметка снята' : 'Код отмечен как введённый')
  const reward = row.reward.replaceAll(' ×', '\u00a0×')
  return html`<article class=${cls('today-code', row.copied && 'copied', row.used && 'used')}>
    <div class="row wrap between"><strong class="today-code-name">${row.code}</strong>
      ${row.last && html`<span class="muted small">до ${date(row.last)}</span>`}</div>
    <div class="muted small">${[reward, !row.sure && 'Не проверен'].filter(Boolean).join(' · ')}</div>
    <div class="today-code-actions row wrap">
      <${Button} small icon=${row.copied ? 'check' : 'copy'} title=${row.copied ? 'Скопировать ещё раз' : 'Скопировать код'}
        onClick=${() => copyCode(row)}>${row.copied ? 'Скопировано' : 'Скопировать'}<//>
      <${Button} small kind="ghost" icon=${row.used ? 'check-circle' : 'circle'} aria-pressed=${row.used}
        title=${row.used ? 'Снять отметку' : 'Отметить введённым в игре'} onClick=${toggle}>Введён<//>
    </div></article>`
}

export function Codes() {
  const state = useNews(), job = useJob('codes')
  const [filter, select] = useState('all')
  const status = job?.running ? 'Проверяю промокоды…' : job?.error || 'Автопроверка каждые 4 часа.'
  return html`<${Load} from=${state}>${data => {
    const used = data.codes.filter(row => row.used)
    const groups = [
      ['all', 'Все', data.codes],
      ['new', 'Не копировали', data.codes.filter(row => !row.used && !row.copied)],
      ['copied', 'Скопированы', data.codes.filter(row => !row.used && row.copied)],
      ['used', 'Введены', used],
    ]
    const rows = groups.find(([id]) => id === filter)[2]
    return html`<div class="stack">
    <div class="row between"><div class="grow small">
      <div class="strong">Miracle Parade</div>
      <div class="muted">${data.codes_checked ? `Обновлено ${date(data.updated)} в ${time(data.updated)}` : `Справочник от ${date(data.updated)}`}</div>
    </div><${Button} small icon="arrows-clockwise" busy=${job?.running} onClick=${() => act('/today/codes/refresh', {}, null)}>Обновить<//></div>
    <p class="muted small" role="status">${status} ${data.codes.length ? 'После активации отметьте «Введён».' : 'Сейчас нет действующих промокодов.'}</p>
    ${!!data.codes.length && html`<div class="row wrap between"><span class="strong small">Осталось ${data.codes.length - used.length} из ${data.codes.length}</span>
      <select class="input code-filter" aria-label="Какие промокоды показать" value=${filter} onChange=${e => select(e.target.value)}>
        ${groups.map(([id, title, list]) => html`<option value=${id}>${title} · ${list.length}</option>`)}</select></div>`}
    ${rows.map(row => html`<${CodeRow} row=${row} key=${row.code} />`)}
    ${!rows.length && !!data.codes.length && html`<${Button} small onClick=${() => select('all')}>Показать все промокоды<//>`}
  </div>`}}<//>`
}

const Events = ({ rows }) => rows.map(row => html`<div class="row" key=${row.id}><${Icon} name=${row.started ? 'calendar-check' : 'calendar-blank'} size="24px" /><div class="grow"><div class="strong">${row.name}</div>
  <div class="muted small">${row.started ? row.until ? `ещё ${left(row.until)}, до ${date(row.last)}` : 'пока не заберёте все награды' : `начнётся ${date(row.start)}`}</div></div>${row.url && html`<${Out} href=${row.url}>Новость<//>`}</div>`)
