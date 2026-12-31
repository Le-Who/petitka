import { html, useState, useEffect, useMemo, useRef, Button, Icon, Art, Empty, Search, Segments, Out, Badge, Loading,
  useApi, Load, useNow, post, toast, cls, count, num, ago, left, Chip, openItem } from '../kit.js'
import { findListings, islandIndex, rackOffers } from '../trading.js'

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

function Destinations({ row, section, server, region, island, wanted, query }) {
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
    ${data?.stale && html`<p class="market-warning">Нет связи. Последняя проверка ${ago(data.at)}.</p>`}
    ${error ? html`<p class="market-warning">${error}</p>` : !available ? html`<${Loading} />` : !first
      ? html`<p class="muted">У этой позиции пока нет доступных кодов. Проверьте другой товар или откройте Gameta.</p>`
      : html`<div class="market-ticket"><div class="row between"><span class="strong grow">${first.name || (selling ? 'Продажа урожая' : 'Покупка')}</span>
          <${Price} value=${first.price ?? row.price} prefix=${racks ? 'от ' : ''} /></div>
        <${CopyCode} code=${first.code} copied=${copied} onCopy=${mark} main />
        <span class="small">${racks ? 'Это минимум по всему серверу. На этой планете цена может отличаться.' : `Объявление ${ago(first.at)} · ещё ${left(first.until)}`}</span>
      </div>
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

function Listings({ server, section, region, compact, text, type, openSite }) {
  const [sort, order] = useState('common'), [selected, choose] = useState(null), [mine, onlyMine] = useState(false)
  const [limit, show] = useState(24)
  const { data, error, reload, busy } = useFeed('board', { server, section })
  const now = useNow(10000)
  const racks = section === 'racks', selling = section === 'crops'
  const expired = data?.until && Date.parse(data.until) <= now
  const plan = useApi(selling ? null : '/today/plan').data
  const wanted = useMemo(() => new Set((plan?.shopping || []).filter(r => !r.got)
    .flatMap(row => row.fits.length ? row.fits.map(item => item.id) : [row.item.id])), [plan])
  const matches = data?.rows.filter(row => wanted.has(row.item.id)).length || 0
  const island = useMemo(() => racks && data ? islandIndex(data.rows) : null, [data, racks])
  const visible = useMemo(() => findListings(data?.rows || [], text, sort, mine ? wanted : null), [text, data, sort, mine, wanted])
  const chosen = visible.find(r => r.id === selected) || (!compact && visible[0])
  const pick = id => { choose(id); if (compact) document.querySelector('.compact-list')?.scrollTo(0, 0) }
  const trip = chosen && !expired && html`<${Destinations} key=${chosen.id} row=${chosen} section=${section} server=${server}
    region=${region} island=${island} wanted=${wanted} query=${text} />`
  if (compact && trip) return html`<div class="stack"><div><${Button} small icon="arrow-left" onClick=${() => pick(null)}>Все товары<//></div>${trip}</div>`
  return html`<div class="stack market-body">
    <div class="row wrap between market-meta"><div class="row wrap muted small">
      <${Out} href=${racks ? RACKS : MP}>${racks ? "Glenn’s Goods" : 'Miracle Parade'}<//>
      ${data && html`<span title=${new Date(data.at).toLocaleString('ru-RU')}>Данные ${ago(data.at)}${data.until && !expired ? ' · смена через ' + left(data.until) : ''}</span>`}</div>
      <div class="row"><${Button} small icon="arrows-clockwise" kind="ghost" busy=${busy} onClick=${reload} title="Обновить цены" />
        ${!compact ? html`<${Button} small icon="app-window" onClick=${openSite}>Открыть Gameta<//>` : html`<${Out} href=${GAMETA + BOARDS[section][2] + '/'}>Gameta<//>`}
      </div></div>
    ${data?.stale && html`<p class="market-warning">Связь прервалась. Показываем последний список.</p>`}
    ${error || expired ? html`<${Empty} icon="wifi-slash" title="Нет свежих цен" action=${html`<${Button} onClick=${reload} busy=${busy}>Проверить ещё раз<//>`}>${error || 'Ждём список после смены цен.'}<//>`
    : !data ? html`<${Loading} />` : html`<div class="market-grid">
      <div class="market-goods card"><div class="market-tools"><${Search} value=${text} placeholder=${selling ? 'Найти культуру' : racks ? 'Товар или код планеты' : 'Найти товар'} onChange=${q => { type(q); show(24); choose(null) }} />
        <select class="input" value=${sort} aria-label="Сортировка" onChange=${e => { order(e.target.value); choose(null); show(24) }}>
          <option value="common">По популярности</option><option value="cheap">Сначала дешевле</option>
          <option value="high">Сначала дороже</option><option value="name">По алфавиту</option></select></div>
        <div class="row wrap between small muted"><span>${count(visible.length, 'товар', 'товара', 'товаров')}</span>
          ${(!!matches || mine) && html`<${Chip} icon="basket" on=${mine} onClick=${() => { onlyMine(!mine); choose(null); show(24) }}>Из покупок · ${matches}<//>`}
          <span>${selling ? 'Платят за штуку' : 'Цена за штуку'}</span></div>
        ${!visible.length && html`<${Empty} icon="magnifying-glass" title="Товаров не нашлось">Проверьте название, другой раздел или Gameta.<//>`}
        <div>${visible.slice(0, limit).map(row => html`<button type="button" key=${row.id} class="market-item" aria-pressed=${row === chosen} onClick=${() => pick(row.id)}>
          <span class=${'item-dot q' + (row.item.rarity || 1)}><${Art} item=${row.item} /></span>
          <span class="grow"><span class="strong">${row.item.ru} ${wanted.has(row.item.id) && html`<${Icon} name="basket" label="В покупках" />`}</span>
            <span class="small muted">${racks ? count(row.planets, 'прилавок', 'прилавка', 'прилавков') : count(row.planets, 'планета', 'планеты', 'планет')}</span></span>
          <${Price} value=${row.price} prefix=${selling ? 'до ' : 'от '} /><${Icon} name="caret-right" />
        </button>`)}</div>
        ${visible.length > limit && html`<${Button} wide onClick=${() => show(limit + 36)}>Показать ещё ${Math.min(36, visible.length - limit)}<//>`}
      </div>${trip}</div>`}
    ${!compact && html`<p class="small muted">${racks ? 'Обновление прилавков зависит от обхода планет. Цены показаны от минимальной.' : 'Список проверяется раз в минуту. Продавцы могут обновляться реже.'}
      ${' '}Товар могли раскупить. ${section === 'shop' && html`<${Out} href="https://gameta.gg/petit-planet/glenns-goods/?page=9">Страница 9 на Gameta<//>`}</p>`}
  </div>`
}

function MarketView({ regions, args, compact }) {
  const [server, changeServer] = useState(regions.home)
  const [section, changeSection] = useState(Object.hasOwn(BOARDS, args[0]) ? args[0] : 'shop')
  const [site, showSite] = useState(false)
  const [text, type] = useState(args[1] || '')
  const region = regions.names[server]
  const controls = html`<div class="row wrap between market-controls">
    <${Segments} label="Торговля" options=${Object.entries(BOARDS).map(([key, [title, icon]], i) =>
      [key, compact ? ['Гленн', 'Прилавки', 'Урожай'][i] : title, compact ? null : icon])} value=${section} onChange=${changeSection} />
    <select class="input" aria-label="Сервер торговли" value=${server} onChange=${e => changeServer(e.target.value)}>
      ${Object.entries(regions.names).map(([id, name]) => html`<option key=${id} value=${id}>${name}</option>`)}</select></div>`
  return html`<div class=${compact ? 'market-mini stack' : 'market page'}>
    ${!compact && html`<header class="market-head"><h1>Торговля</h1><p class="muted">${site ? 'Gameta' : 'Найдите товар, сравните цены и скопируйте код планеты.'}</p></header>`}
    ${controls}
    ${server !== regions.home && html`<div><${Badge} tone="sun">Коды другого сервера не подойдут для вашей планеты<//></div>`}
    ${site ? html`<${Gameta} key=${section} region=${region} section=${section} url=${GAMETA + BOARDS[section][2] + '/'} back=${() => showSite(false)} />`
      : html`<${Listings} key=${server + section} region=${region} section=${section} server=${server} text=${text} type=${type} compact=${compact} openSite=${() => showSite(true)} />`}
  </div>`
}

export default function Market({ args = [], compact }) {
  const regions = useApi('/market/regions')
  return html`<${Load} from=${regions}>${data => html`<${MarketView} key=${JSON.stringify([data.home, ...args])} regions=${data} args=${args} compact=${compact} />`}<//>`
}
