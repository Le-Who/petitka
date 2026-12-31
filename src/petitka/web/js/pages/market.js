import { html, useState, useEffect, useMemo, useRef, Button, Icon, Art, Empty, Search, Segments, Out, Badge, Loading,
  useApi, Load, useNow, post, toast, cls, count, num, ago, left, Chip, openItem, openPicker, planet } from '../kit.js'
import { choices, collectOffers, findListings, islandIndex, planRoute, rackOffers } from '../trading.js'
import History from './market-history.js'

const BOARDS = {
  shop: ['Магазин Гленна', 'storefront', 'glenns-goods'],
  racks: ['Прилавки', 'handshake', 'trading'],
  crops: ['Сдать урожай', 'basket', 'greenmarket'],
}
const GAMETA = 'https://gameta.gg/petit-planet/ru/'
const MP = 'https://miracleparade.com/market'
const RACKS = 'https://glennsgoods.com/'

function useFeed(path, request) {
  const key = JSON.stringify(request)
  const [state, set] = useState({}), run = useRef()
  useEffect(() => {
    if (!request) return
    let disposed = false, busy = false
    const load = async (refresh = false) => {
      if (busy || disposed || document.hidden && !refresh) return
      busy = true
      set(old => ({ ...old, busy: true }))
      try {
        const data = await post('/market/' + path, { ...request, refresh })
        if (!disposed) set({ key, data })
      } catch (error) {
        if (!disposed) set({ key, error: error.message })
      } finally { busy = false }
    }
    run.current = load
    const first = setTimeout(load, path === 'offers' ? 220 : 0)
    const timer = setInterval(load, 60000)
    const resume = () => load()
    document.addEventListener('visibilitychange', resume)
    return () => { disposed = true; clearTimeout(first); clearInterval(timer); document.removeEventListener('visibilitychange', resume) }
  }, [key, path])
  return { ...(state.key === key ? state : { busy: true }), reload: () => run.current?.(true) }
}

function CopyCode({ code, copied, onCopy, main }) {
  const done = copied === code
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code)
      onCopy(code)
      toast('Звёздный код скопирован')
    } catch { toast('Выделите код и нажмите Ctrl+C', { bad: true }) }
  }
  return html`<button type="button" class=${cls('market-copy', main && 'primary', done && 'saved')} onClick=${copy}
    title=${done ? 'Скопировать ещё раз' : 'Скопировать звёздный код'} aria-label=${(done ? 'Скопировано ' : 'Скопировать ') + code}>
    <span>${code}</span><${Icon} name=${done ? 'check' : 'copy'} /></button>`
}

const Price = ({ value, prefix = '' }) => html`<span class="market-price">${prefix}${num(value)} <${Icon} name="coins" /></span>`

function Destinations({ row, section, server, region, island, wanted, query, board, basket }) {
  const [copied, mark] = useState(''), [pages, setPages] = useState([0])
  const offset = pages.at(-1), racks = section === 'racks', selling = section === 'crops'
  const { data, error, reload, busy } = useFeed('offers', racks ? null : { server, section, item: row.id, offset })
  const now = useNow(10000)
  const available = racks ? rackOffers(row, island, wanted, query).slice(offset, offset + 12)
    : data?.offers.filter(o => Date.parse(o.until) > now && (!selling || !row.high || o.price >= row.low && o.price <= row.high))
  const next = racks ? (row.codes.length > offset + 12 ? offset + 12 : null) : data?.next
  const first = available?.[0]
  return html`<aside class="card market-trip"><div class="row between"><h2><${Icon} name="rocket-launch" /> Куда лететь</h2>
      ${!racks && html`<${Button} small kind="ghost" title="Обновить коды" icon="arrows-clockwise" busy=${busy} onClick=${reload} />`}</div>
    <div class="row"><${Art} size=${54} item=${row.item} /><div class="stack tight grow"><strong>${row.item.ru}</strong>
      <span class="muted small">${region} · ${BOARDS[section][0]}</span>
      ${selling && row.high && html`<span class="small">Диапазон цен ${row.low}–${row.high}</span>`}</div></div>
    ${!selling && html`<${Chip} icon=${basket.has(row.item) ? 'check' : 'path'} on=${basket.has(row.item)}
      onClick=${() => basket.toggle(row.item)}>${basket.has(row.item) ? 'В маршруте' : 'Добавить в маршрут'}<//>`}
    ${data?.stale && html`<p class="market-warning">Нет связи. Последняя проверка ${ago(data.at)}.</p>`}
    ${error ? html`<p class="market-warning">${error}</p>` : !available ? html`<${Loading} />` : !first
      ? html`<p class="muted">У этой позиции пока нет доступных кодов. Проверьте другой товар или откройте Gameta.</p>`
      : html`<div class="market-ticket"><div class="row between"><span class="strong grow">${first.name || (selling ? 'Продажа урожая' : 'Покупка')}</span>
          <${Price} value=${first.price ?? row.price} prefix=${racks ? 'от ' : ''} /></div>
        <${CopyCode} code=${first.code} copied=${copied} onCopy=${mark} main />
        <span class="small">${racks ? 'Это минимум по всему серверу. На этой планете цена может отличаться.' : `Объявление ${ago(first.at)} · ещё ${left(first.until)}`}</span>
      </div>`}
    <${History} row=${row} section=${section} server=${server} at=${board.at} offline=${board.stale || data?.stale || !first} />
    ${first && html`
      ${racks && first.also.length > 0 && html`<div class="market-same"><h3>Ещё на этой планете</h3>
        ${first.also.map(({ item }) => html`<button type="button" class="item-row" key=${item.id} onClick=${() => openItem(item.id)}>
          <${Art} size=${32} item=${item} /><span class="grow small strong">${item.ru}</span>
          ${wanted.has(item.id) && html`<${Badge} tone="leaf" icon="basket">Нужно<//>`}</button>`)}
      </div>`}
      ${!racks && data?.complete === false && html`<p class="small muted">Сейчас доступна только часть предложений.</p>`}
      <p class="small muted">Скопируйте код. В игре откройте звёздную карту, выберите «Звёздный код» и вставьте его.</p>
      ${available.length > 1 && html`<div class="market-others"><h3>Другие планеты</h3>
        ${available.slice(1).map(offer => html`<div key=${offer.code} class="row between">
          <div class="grow stack tight">${offer.name && html`<span class="small clip" title=${offer.name}>${offer.name}</span>`}
            ${racks && offer.also.length > 0 && html`<span class="small clip" title=${offer.also.map(o => o.item.ru).join(', ')}>
              ${offer.needed ? 'Из покупок · ' + offer.needed : '+ ' + offer.also[0].item.ru}${!offer.needed && offer.also.length > 1 ? '…' : ''}</span>`}
            ${offer.price != null && html`<${Price} value=${offer.price} />`}</div>
          <${CopyCode} code=${offer.code} copied=${copied} onCopy=${mark} /></div>`)}</div>`}`}
    ${(offset > 0 || next != null) && html`<div class="row between"><${Button} small icon="caret-left" title="Предыдущие коды" disabled=${!offset || busy} onClick=${() => setPages(pages.slice(0, -1))} />
        <span class="muted small">Страница ${pages.length}</span>
        <${Button} small icon="caret-right" title="Следующие коды" disabled=${next == null || busy} onClick=${() => setPages([...pages, next])} /></div>`}</aside>`
}

function Gameta({ url, back, region, section }) {
  return html`<div class="market-site"><div class="row wrap between">
    <${Button} small icon="arrow-left" onClick=${back}>К списку<//>
    <span class="small muted">На сайте выберите свой сервер · ${region}</span>
    <${Out} href=${url}>Открыть в браузере<//></div>
    <iframe title=${'Gameta · ' + BOARDS[section][0]} src=${url} referrerpolicy="no-referrer"
      sandbox="allow-scripts allow-same-origin allow-forms" allow="clipboard-write https://gameta.gg; microphone 'none'; camera 'none'"></iframe></div>`
}

function Listings({ server, section, region, compact, text, type, openSite, basket }) {
  const [sort, order] = useState('common'), [selected, choose] = useState(null), [mine, onlyMine] = useState(false)
  const [limit, show] = useState(24)
  const { data, error, reload, busy } = useFeed('board', { server, section })
  const now = useNow(10000)
  const racks = section === 'racks', selling = section === 'crops'
  const expired = data && (racks ? Date.parse(data.at) + 86400000 : Date.parse(data.until)) <= now
  const offline = !!(error || expired || data?.stale)
  const archive = useApi(offline ? '/market/history?' + new URLSearchParams({ server, section }) : null)
  const rows = offline ? archive.data?.rows : data?.rows
  const wanted = useMemo(() => new Set(selling ? [] : basket.shopping.flatMap(choices)), [basket.shopping, selling])
  const matches = rows?.filter(row => wanted.has(row.item.id)).length || 0
  const island = useMemo(() => racks && !offline && rows ? islandIndex(rows) : null, [rows, racks, offline])
  const visible = useMemo(() => findListings(rows || [], text, offline && sort === 'common' ? 'name' : sort,
    mine ? wanted : null), [text, rows, offline, sort, mine, wanted])
  const chosen = visible.find(r => r.id === selected) || (!compact && visible[0])
  const pick = id => { choose(id); if (compact) document.querySelector('.compact-list')?.scrollTo(0, 0) }
  const trip = chosen && (offline ? html`<aside class="card market-trip"><h2>${chosen.item.ru}</h2>
    <p class="market-warning">Последняя цена ${num(chosen.price)} · ${ago(chosen.at)}. Коды недоступны.</p>
    <${History} key=${chosen.id} row=${chosen} section=${section} server=${server} at=${chosen.at} offline /></aside>`
    : html`<${Destinations} key=${chosen.id} row=${chosen} section=${section} server=${server}
      region=${region} island=${island} wanted=${wanted} query=${text} board=${data} basket=${basket} />`)
  if (compact && trip) return html`<div class="stack"><div><${Button} small icon="arrow-left" onClick=${() => pick(null)}>Все товары<//></div>${trip}</div>`
  return html`<div class="stack market-body">
    <div class="row wrap between market-meta"><div class="row wrap muted small">
      <${Out} href=${racks ? RACKS : MP}>${racks ? "Glenn’s Goods" : 'Miracle Parade'}<//>
      ${data && html`<span title=${new Date(data.at).toLocaleString('ru-RU')}>Данные ${ago(data.at)}${data.until && !expired ? ' · смена через ' + left(data.until) : ''}</span>`}</div>
      <div class="row"><${Button} small icon="arrows-clockwise" kind="ghost" busy=${busy} onClick=${reload} title="Обновить цены" />
        ${!compact ? html`<${Button} small icon="app-window" onClick=${openSite}>Открыть Gameta<//>` : html`<${Out} href=${GAMETA + BOARDS[section][2] + '/'}>Gameta<//>`}
      </div></div>
    ${offline && !!rows?.length && html`<p class="market-warning">Нет свежих цен. Показываем историю за последние 7 дней без кодов планет.</p>`}
    ${offline && !rows?.length ? html`<${Empty} icon="wifi-slash" title="Нет свежих цен" action=${html`<${Button} onClick=${reload} busy=${busy}>Проверить ещё раз<//>`}>${archive.error || error || 'Ждём список после смены цен.'}<//>`
    : !rows ? html`<${Loading} />` : html`<div class="market-grid">
      <div class="market-goods card"><div class="market-tools"><${Search} value=${text} placeholder=${selling ? 'Найти культуру' : racks && !offline ? 'Товар или код планеты' : 'Найти товар'} onChange=${q => { type(q); show(24); choose(null) }} />
        <select class="input" value=${sort} aria-label="Сортировка" onChange=${e => { order(e.target.value); choose(null); show(24) }}>
          <option value="common">${offline ? 'По алфавиту' : 'По популярности'}</option><option value="cheap">Сначала дешевле</option>
          <option value="high">Сначала дороже</option>${!offline && html`<option value="name">По алфавиту</option>`}</select></div>
        <div class="row wrap between small muted"><span>${count(visible.length, 'товар', 'товара', 'товаров')}</span>
          ${(!!matches || mine) && html`<${Chip} icon="basket" on=${mine} onClick=${() => { onlyMine(!mine); choose(null); show(24) }}>Из покупок · ${matches}<//>`}
          <span>${selling ? 'Платят за штуку' : 'Цена за штуку'}</span></div>
        ${!visible.length && html`<${Empty} icon="magnifying-glass" title="Товаров не нашлось">Проверьте название, другой раздел или Gameta.<//>`}
        <div>${visible.slice(0, limit).map(row => html`<button type="button" key=${row.id} class="market-item" aria-pressed=${row === chosen} onClick=${() => pick(row.id)}>
          <span class=${'item-dot q' + (row.item.rarity || 1)}><${Art} item=${row.item} /></span>
          <span class="grow"><span class="strong">${row.item.ru} ${wanted.has(row.item.id) && html`<${Icon} name="basket" label="В покупках" />`}</span>
            <span class="small muted">${offline ? ago(row.at) : racks ? count(row.planets, 'прилавок', 'прилавка', 'прилавков') : count(row.planets, 'планета', 'планеты', 'планет')}</span></span>
          <${Price} value=${row.price} prefix=${selling ? 'до ' : 'от '} /><${Icon} name="caret-right" />
        </button>`)}</div>
        ${visible.length > limit && html`<${Button} wide onClick=${() => show(limit + 36)}>Показать ещё ${Math.min(36, visible.length - limit)}<//>`}
      </div>${trip}</div>`}
    ${!compact && !offline && html`<p class="small muted">${racks ? 'Обновление прилавков зависит от обхода планет. Цены показаны от минимальной.' : 'Список проверяется раз в минуту. Продавцы могут обновляться реже.'}
      ${' '}Товар могли раскупить. ${section === 'shop' && html`<${Out} href="https://gameta.gg/petit-planet/glenns-goods/?page=9">Страница 9 на Gameta<//>`}</p>`}
  </div>`
}

function Itinerary({ needs, snapshot, region, compact }) {
  const [copied, mark] = useState('')
  const card = useRef()
  useEffect(() => {
    if (compact) card.current?.scrollIntoView({ block: 'start' })
  }, [snapshot])
  const now = useNow(10000)
  const { stops, exact, missing, expired } = planRoute(needs, snapshot.offers, now)
  const partial = snapshot.incomplete.map(id => BOARDS[id][0]).join(', ')
  return html`<section ref=${card} class="card market-route-result">
    <div class="row wrap between"><h2>${count(stops.length, 'перелёт', 'перелёта', 'перелётов')}</h2>
      <${Badge} icon="basket" tone=${missing.length ? 'sun' : 'leaf'}>Найдено ${needs.length - missing.length} из ${needs.length}<//></div>
    <div class="small muted">${region}${snapshot.racksAt && ' · прилавки ' + ago(snapshot.racksAt)}${snapshot.shopAt && ' · Гленн ' + ago(snapshot.shopAt)}</div>
    ${partial && html`<p class="market-warning">Не все коды доступны (${partial}). Маршрут учитывает только найденные предложения.</p>`}
    ${expired && html`<p class="market-warning">Часть предложений истекла. Пересчитайте маршрут.</p>`}
    ${!!stops.length && html`<p class="small muted">${exact ? 'Минимум перелётов по найденным кодам.' : 'Приблизительный маршрут для большого списка.'}
      ${' '}Проверьте запасы и лимиты покупки в игре. Цены указаны за штуку.</p>`}
    ${stops.map(({ code, buy }, index) => html`<article class="market-stop" key=${code}>
      <div class="row wrap between"><h3><span>${index + 1}</span> ${buy.find(o => o.name)?.name || 'Планета'}</h3>
        <${CopyCode} code=${code} copied=${copied} onCopy=${mark} /></div>
      ${buy.map(({ item, need, price, until }) => html`<div class="row">
        <${Art} size=${36} item=${item} /><div class="grow stack tight"><b>${item.ru} × ${num(need.qty)}</b>
          <span class="muted small">${price == null ? 'Прилавок · цена на месте' : 'Гленн · ещё ' + left(until)}
            ${need.group && ' · ' + need.group}</span></div>
        ${price != null && html`<${Price} value=${price} />`}</div>`)}
    </article>`)}
    ${!!missing.length && html`<div class="stack tight"><h3>Нет действующих кодов</h3>
      <p class="muted small">${missing.map(row => row.item.ru + ' × ' + num(row.qty)).join(', ')}</p></div>`}
  </section>`
}

function Route({ server, region, basket, plan, compact }) {
  const { shopping, selected, needs, skip, remember, route } = basket
  const key = JSON.stringify([server, plan.data?.clock.game_day, needs.map(row => [choices(row), row.qty])])
  const [pending, wait] = useState(null)
  const turn = useRef(0)
  useEffect(() => {
    wait(null)
    return () => { turn.current++ }
  }, [key])
  const add = () => openPicker({ title: 'Добавить в маршрут', onPick: item => {
    if (basket.has(item)) toast('Товар уже в маршруте')
    else basket.toggle(item)
  } })
  const build = async () => {
    const mine = ++turn.current
    const cancelled = () => mine !== turn.current
    wait(key)
    try {
      const snapshot = await collectOffers(needs, (path, data) => post('/market/' + path, { server, ...data }), cancelled)
      if (!cancelled()) remember({ route: { key, snapshot } })
    } catch {
      if (!cancelled()) toast('Не удалось проверить коды. Повторите расчёт.', { bad: true })
    } finally { if (!cancelled()) wait(null) }
  }
  const current = route?.key === key ? route : null
  const busy = pending === key
  return html`<div class="market-route">
    <section class="card">
      <div class="card-head"><${Icon} name="basket" /><h2>За покупками</h2></div>
      ${plan.error && html`<p class="market-warning">${plan.error}</p>`}
      ${!!shopping.length && html`<details><summary>Из покупок · ${selected.length} из ${shopping.length}</summary>
        <div class="stack tight">
          ${shopping.map(row => html`<label class="row"><input type="checkbox" checked=${!skip.includes(row.key)}
            onChange=${() => basket.toggleRow(row)} />
            <span>${row.item.ru} × ${num(row.qty)}</span></label>`)}
        </div></details>`}
      ${!needs.length && html`<p class="small muted">Добавьте товары из справочника или нажмите «Добавить в маршрут» на карточке продавца.</p>`}
      ${basket.items.map(item => html`<div class="row" key=${item.id}><${Art} item=${item} size=${32} />
        <span class="grow strong">${item.ru}</span>
        <${Button} small kind="ghost" title=${'Убрать ' + item.ru} icon="x" onClick=${() => basket.toggle(item)} /></div>`)}
      <${Button} icon="plus" onClick=${add}>Добавить товар<//>
      <${Button} kind="main" icon="path" busy=${busy} disabled=${!needs.length || !plan.data && plan.loading} onClick=${() => { build() }}>
        ${busy ? 'Проверяем коды…' : current ? 'Пересчитать' : 'Построить маршрут'}<//>
      ${busy && html`<${Button} small kind="ghost" onClick=${() => { turn.current++; wait(null) }}>Отмена<//>`}
      <p class="small muted">Проверим прилавки на Glenn’s Goods и запросим коды товаров Гленна у Miracle Parade.</p>
    </section>
    ${busy ? html`<${Loading} />` : current ? html`<${Itinerary} needs=${needs} snapshot=${current.snapshot} region=${region} compact=${compact} />`
      : !compact && html`<${Empty} icon="path" title="Куда лететь за покупками">Соберём товары на одних планетах, чтобы сократить число перелётов. Для каждой остановки покажем звёздный код.<//>`}
  </div>`
}

// При сворачивании панели оставляем покупки в памяти окна. Пример и своя планета разделены.
const sessions = new Map()

function useBasket(plan, scope) {
  const [state, set] = useState(() => sessions.get(scope) || { items: [], skip: [] })
  const remember = update => set(old => {
    const next = { ...old, ...update }
    sessions.set(scope, next)
    return next
  })
  const { skip, items } = state
  const shopping = useMemo(() => (plan.data?.shopping || []).filter(r => !r.got), [plan.data])
  const selected = shopping.filter(r => !skip.includes(r.key))
  const rowFor = item => shopping.find(row => !row.fits.length && row.item.id === item.id)
  const extra = items.filter(item => !rowFor(item))
  const needs = [...selected, ...extra.map(item => ({ item, qty: 1 }))]
  const has = item => needs.some(row => !row.fits?.length && row.item.id === item.id)
  const toggleRow = row => remember({ skip: skip.includes(row.key) ? skip.filter(k => k !== row.key) : [...skip, row.key] })
  const toggle = item => {
    const row = rowFor(item)
    if (row) toggleRow(row)
    else remember({ items: has(item) ? items.filter(i => i.id !== item.id) : [...items, item] })
  }
  return { ...state, shopping, selected, items: extra, needs, has, toggle, toggleRow, remember }
}

function MarketView({ regions, args, compact, plan, scope }) {
  const basket = useBasket(plan, scope)
  const server = basket.server || regions.home
  const [section, changeSection] = useState(args[0] === 'route' || Object.hasOwn(BOARDS, args[0]) ? args[0] : basket.section || 'shop')
  const [site, showSite] = useState(false)
  const [text, type] = useState(args[1] || '')
  const region = regions.names[server]
  const sections = Object.entries(BOARDS).map(([key, [title, icon]], i) =>
    [key, compact ? ['Гленн', 'Прилавки', 'Урожай'][i] : title, compact ? null : icon])
  sections.push(['route', 'Маршрут' + (!compact && basket.needs.length ? ' · ' + basket.needs.length : ''), compact ? null : 'path'])
  const controls = html`<div class="row wrap between market-controls">
    <${Segments} label="Торговля" options=${sections} value=${section} onChange=${id => { changeSection(id); basket.remember({ section: id }); showSite(false) }} />
    <select class="input" aria-label="Сервер торговли" value=${server} onChange=${e => basket.remember({ server: e.target.value })}>
      ${Object.entries(regions.names).map(([id, name]) => html`<option key=${id} value=${id}>${name}</option>`)}</select></div>`
  return html`<div class=${compact ? 'market-mini stack' : 'market page'}>
    ${!compact && html`<header class="market-head"><h1>Торговля</h1><p class="muted">${site ? 'Gameta' : 'Найдите товар, сравните цены и скопируйте код планеты.'}</p></header>`}
    ${controls}
    ${server !== regions.home && html`<div><${Badge} tone="sun">Коды другого сервера не подойдут для вашей планеты<//></div>`}
    ${section === 'route' ? html`<${Route} key=${server} region=${region} server=${server} basket=${basket} plan=${plan} compact=${compact} />`
      : site ? html`<${Gameta} key=${section} region=${region} section=${section} url=${GAMETA + BOARDS[section][2] + '/'} back=${() => showSite(false)} />`
      : html`<${Listings} key=${server + section} region=${region} section=${section} server=${server} text=${text} type=${type} compact=${compact} basket=${basket} openSite=${() => showSite(true)} />`}
  </div>`
}

export default function Market({ args = [], compact, plan: panelPlan }) {
  const regions = useApi('/market/regions')
  const plan = useApi(panelPlan ? null : '/today/plan')
  const scope = planet.shown + '/' + regions.data?.home
  return html`<${Load} from=${regions}>${data => html`<${MarketView} key=${JSON.stringify([scope, ...args])} scope=${scope}
    regions=${data} args=${args} compact=${compact} plan=${panelPlan || plan} />`}<//>`
}
