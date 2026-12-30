// Цветы: каталог с моими кустами, цепочка к нужному цвету и клумбы.
import { html, useState, useEffect, useRef, useApi, Load, Page, Card, Section, Segments, Chip, Button, Icon, Item, ItemRow, Art, Badge,
  Stepper, Switch, Why, Fact, Empty, act, toast, go, cls, count, num, openSheet, openPicker, closeSheet, confirm, date } from '../kit.js'

const GROUND = ['', 'path', 'block']
const bushes = n => count(n, 'куст', 'куста', 'кустов')
const days = n => count(n, 'день', 'дня', 'дней')
const low = text => text[0].toLowerCase() + text.slice(1)
const newPlot = (pair, group) => `/flowers/plots/new/${pair.join('+')}${group ? '/' + group : ''}`

export default function Flowers({ args }) {
  if (args[0] === 'plots') return args[1] ? html`<${PlotPage} key=${args[1] + (args[2] || '')} id=${args[1]} pairs=${args[2] || ''} group=${args[3] || ''} />` : html`<${Plots} />`
  return args[0] ? html`<${Colour} key=${args[0]} id=${args[0]} />` : html`<${Catalogue} />`
}

const Tabs = ({ value }) => html`<${Segments} label="Раздел цветов" value=${value} options=${[['', 'Цвета', 'flower-tulip'], ['/plots', 'Клумбы', 'grid-four']]}
  onChange=${key => go('/flowers' + key)} />`

async function savePlants(item, plants) {
  const answer = await act('/flowers/plants', { id: item.id, plants }, null)
  if (answer?.goal_closed) toast(`Цель достигнута: ${low(item.ru)}`, { undo: answer.change_id })
}

// Каталог -------------------------------------------------------------------------------------------

const FILTERS = [['all', 'Все', () => true], ['have', 'Растут у меня', c => c.plants > 0], ['ready', 'Можно вывести сейчас', c => c.ready && !c.plants], ['none', 'Ещё нет', c => !c.plants]]
const ORIGIN = { shop: 'семена у Гленна', islet: 'кусты с островков' }

function Catalogue() {
  const state = useApi('/flowers/list')
  const [filter, setFilter] = useState('all'), [marking, mark] = useState(null)
  return html`<${Page} title="Цветы" note=${state.data && `Растёт ${count(state.data.have, 'цвет', 'цвета', 'цветов')} из ${state.data.total}. Срезанные цветы считаются отдельно, в сумке.`} aside=${html`<${Tabs} value="" />`}>
    <${Load} from=${state}>${data => {
      const on = marking ?? !data.marked
      const save = (item, plants) => { mark(true); savePlants(item, plants) } // первая отметка не выключает режим
      const test = FILTERS.find(([key]) => key === filter)[2]
      const rows = data.species.map(row => ({ ...row, shown: row.colours.filter(test) })).filter(row => row.shown.length)
      return html`<${Goals} data=${data} />
        <${Section} title="Все цвета" aside=${html`<${Switch} on=${on} onChange=${mark}>Отмечать кусты<//>`}
          note=${on ? 'Нажмите на цветок, который растёт у вас в саду. Число можно поправить под картинкой.' : 'Нажмите на цветок, чтобы увидеть, как его получить.'}>
          <div class="row wrap">${FILTERS.map(([key, text, check]) => html`<${Chip} key=${key} on=${filter === key} onClick=${() => setFilter(key)}>${text}
            <span class="muted">${data.species.flatMap(row => row.colours).filter(check).length}</span><//>`)}</div>
          ${rows.length ? html`<div class="card flowers-book">${rows.map(row => html`<${Species} key=${row.id} row=${row} save=${on && save} />`)}</div>`
            : html`<${Empty} icon="flower-tulip" title="Здесь пока пусто">Включите «Отмечать кусты» и нажмите на цветы, которые уже растут в саду.<//>`}<//>`
    }}<//><//>`
}

const Species = ({ row, save }) => html`<div class="flowers-species">
  <div class="stack tight"><h3>${row.ru}</h3><span class="muted small">${row.have} из ${row.colours.length}</span>
    <span class="muted small">${ORIGIN[row.origin]}</span>${!row.bred_known && html`<span class="muted small">пары неизвестны</span>`}</div>
  <div class="flowers-tiles">${row.shown.map(item => html`<div key=${item.id} class="flowers-tile">
    <${Item} item=${item} qty=${item.plants || undefined} off=${!item.plants} mark=${item.ready && !item.plants ? 'sparkle' : null}
      onClick=${() => save ? save(item, (item.plants || 0) + 1) : go('/flowers/' + item.id)} />
    ${save ? html`<${Stepper} value=${item.plants} max=${999} label=${'Кустов в саду: ' + item.ru} onChange=${qty => save(item, qty)} />`
      : item.cut > 0 && html`<span class="muted small nowrap" title="Срезанные цветы в сумке"><${Icon} name="backpack" /> ${num(item.cut)}</span>`}</div>`)}</div></div>`

const Goals = ({ data }) => html`<div class="cols" style="--min:360px">
  <${Card} title="Мои цели" icon="target">${data.goals.length ? data.goals.map(row => html`<${ItemRow} key=${row.goal} item=${row.item} onClick=${() => go('/flowers/' + row.item.id)}
      note=${row.next ? row.next.blocked || row.next.title : row.plants >= row.qty ? 'Уже растёт' : 'Ждём бутон на клумбе'}><${Icon} name="caret-right" /><//>`)
    : html`<p class="muted">Откройте любой цвет и нажмите «Хочу этот цвет». Покажу самый короткий путь и напомню о каждом шаге.</p>`}<//>
  <${Card} title="Можно вывести сейчас" icon="sparkle">${data.ready.length ? html`<div class="flowers-mixes">${data.ready.slice(0, 6).map(row => html`<button type="button" class="flowers-mix"
      onClick=${() => go(newPlot(row.pair))} title=${`${row.a.ru} и ${low(row.b.ru)}: посадить`}><${Mix} ...${row} /><span class="small strong grow">${row.result.ru}</span></button>`)}</div>`
    : html`<p class="muted">${data.marked ? 'Из отмеченных кустов новых пар не складывается. Отметьте другие цвета или купите семена.' : 'Отметьте кусты, которые растут в саду, и здесь появятся новые цвета.'}</p>`}<//></div>`

const Mix = ({ a, b, result }) => html`<span class="flowers-sum" aria-hidden="true"><${Art} item=${a} size=${30} /><${Icon} name="plus" size="12px" /><${Art} item=${b} size=${30} />
  <${Icon} name="arrow-right" size="14px" /><${Art} item=${result} size=${38} /></span>`

// Один цвет -----------------------------------------------------------------------------------------------

const SIZES = [[4, '2 на 2'], [10, '2 на 5'], [20, '2 на 10']]

function Colour({ id }) {
  const [group, setGroup] = useState(10), [turn, setTurn] = useState(0)
  const state = useApi(`/flowers/colour?id=${encodeURIComponent(id)}&group=${group}`)
  return html`<${Load} from=${state}>${data => {
    const { item, routes } = data, route = routes[Math.min(turn, routes.length - 1)]
    const want = () => data.goal ? act('/today/goal/remove', { goal: data.goal }, 'Цель убрана') : act('/today/goal', { type: 'flower', id, qty: Math.max(1, (item.plants || 0) + 1) }, 'Цель добавлена')
    return html`<${Page} title=${item.ru} note=${`${data.species}, ${item.tier_ru.toLowerCase()} качество. ${item.sell ? `Срезанный цветок продаётся по ${num(item.sell)}.` : ''}`}
      aside=${html`<${Button} kind="ghost" icon="arrow-left" href="#/flowers">Все цвета<//>
        <${Button} kind=${data.goal || item.plants ? 'soft' : 'main'} icon=${data.goal ? 'check' : 'target'} onClick=${want}>${data.goal ? 'Это моя цель' : 'Хочу этот цвет'}<//>`}>
      <div class="split" style="--side:300px"><div class="stack loose">
        ${route ? html`<${Chain} data=${data} route=${route} turn=${turn} setTurn=${setTurn} group=${group} setGroup=${setGroup} />` : html`<${Origin} data=${data} />`}
        ${data.children.length > 0 && html`<${Card} title="Что из него выводят"><div class="flowers-tiles">${data.children.map(child => html`<${Item} key=${child.id} item=${child} onClick=${() => go('/flowers/' + child.id)} />`)}</div><//>`}</div>
      <${Mine} item=${item} /></div><//>`
  }}<//>`
}

function Mine({ item }) {
  const spare = (item.plants || 0) - item.reserve, worn = item.wear && item.harvests >= item.wear - 1
  return html`<div class="stack loose"><${Card} title="В саду" icon="potted-plant">
      <div class="row between"><span>Кустов растёт</span><${Stepper} value=${item.plants} max=${999} label="Кустов в саду" onChange=${qty => savePlants(item, qty)} /></div>
      ${item.wear && html`<div class="row between"><span>Не срезать</span><${Stepper} value=${item.reserve} max=${999} label="Сколько кустов не срезать" onChange=${reserve => act('/flowers/reserve', { id: item.id, reserve }, null)} /></div>
        <p class="small muted">Из запасных кустов цвет разводят заново, если остальные станут обычными.</p>`}<//>
    <${Card} title="Срезанные цветы" icon="backpack"><div class="row between"><span>В сумке</span><span class="strong">${item.cut == null ? 'неизвестно' : num(item.cut)}</span></div>
      ${item.wear && item.plants > 0 && html`<div class="stack tight"><div class="row between small"><span>Сборов с этих кустов</span><span class="strong">${item.harvests}</span></div>
        <div class="flowers-cuts" role="img" aria-label=${`${item.harvests} из ${item.wear}`}>${Array.from({ length: item.wear }, (_, n) => html`<i class=${cls(n < item.harvests && 'on', n >= item.wear - 2 && 'late')}></i>`)}</div>
        <span class="small muted">Игроки теряли такой цвет примерно после ${item.wear} сборов. <${Fact} id="flowers.reversion-count" /></span></div>`}
      ${worn && html`<${Badge} tone="berry" icon="warning">Дальше лучше не срезать<//>`}
      ${item.plants > 0 && html`<div class="row wrap">${spare <= 0 ? html`<span class="small muted">Все кусты в запасе, срезать нечего.</span>`
          : !worn && html`<${Button} small icon="scissors" onClick=${() => act('/flowers/harvest', { id: item.id, qty: spare }, `Срезано: ${spare}`)}>Срезать ${spare}<//>`}
        ${item.harvests > 0 && html`<${Button} small kind="ghost" onClick=${() => openFaded(item)}>Цвет пропал<//>`}</div>`}
      <p class="small muted">Срезанный цветок посадить нельзя. Чтобы перенести куст, выкопайте его лопатой.</p><//></div>`
}

const openFaded = item => openSheet('Что случилось с кустом', close => html`<div class="stack"><${Button} wide onClick=${() => { close(); act('/flowers/faded', { id: item.id }, 'Одним кустом меньше') }}>Один куст стал обычного цвета<//>
  <${Button} wide onClick=${() => { close(); act('/flowers/fresh', { id: item.id }, 'Счётчик начат заново') }}>Старые кусты заменены новыми<//></div>`, { center: true })

const Origin = ({ data }) => {
  const { seed, islet, source } = data
  if (source === 'unknown') return html`<${Card}><${Empty} icon="question" title="Как получить, пока неизвестно">Источники не называют ни пары, ни семян для этого цвета. Как только пара найдётся, обновите справочник в настройках.<//><//>`
  return html`<${Card} title="Где взять" icon=${seed?.offer ? 'storefront' : 'island'}>
    ${seed?.offer ? html`<${ItemRow} item=${seed.item} note=${`Магазин Гленна, ${seed.offer.price} монетки за штуку, до ${seed.offer.limit} за раз`}>${seed.bag != null && html`<${Badge}>в сумке ${seed.bag}<//>`}<//>`
      : html`<p>${seed.ru}: в известных магазинах не продаются. ${islet.names.length ? 'Выкопайте куст целиком на островке:' : islet.kin.length
          ? 'На каком островке растёт именно этот цвет, источники не пишут. Другие цвета того же вида видели здесь:' : 'Кусты растут на островках, точный островок неизвестен.'}</p>
        <div class="row wrap">${[...islet.names, ...islet.kin].map(name => html`<${Badge} tone="water" icon="island">${name}<//>`)}</div>
        ${islet.grade && html`<p class="muted small">Чаще встречается, когда островок ${islet.grade}. <${Fact} id="flowers.islet-colors" /></p>`}`}<//>`
}

const STATE = { growing: ['drop', 'water', 'Растёт на клумбе'], ready: ['check', 'leaf', 'Можно сажать'], busy: ['hourglass-medium', 'sun', 'Кусты заняты в другой паре'], wait: ['hourglass-medium', '', 'Ждёт родителей'] }

function Chain({ data, route, turn, setTurn, group, setGroup }) {
  const first = route.steps.findIndex(step => step.state !== 'growing' && !step.result.plants)
  return html`<${Card} title="Как вывести" icon="tree-structure" aside=${data.routes.length > 1 && html`<${Segments} label="Цепочка" value=${turn} onChange=${setTurn} options=${data.routes.map((_, n) => [n, n ? 'Запасная' : 'Короткая'])} />`}>
      <div class="flowers-tree-box"><${Tree} node=${route.tree} root /></div>
      <div class="row wrap"><${Badge} tone="plum" icon="stack">${count(route.generations, 'поколение', 'поколения', 'поколений')}<//>
        <${Badge} tone="sun" icon="clock">не раньше чем через ${days(route.days)}<//>
        <span class="small muted flowers-chance">Шанс нового цвета: <${Fact} id="flowers.chance" /></span></div>
      <${Why} items=${[...route.why, 'Срок считается так: каждое поколение ждёт хотя бы одну смену дня. Рост из семян и удача добавят ещё, сколько именно, неизвестно.']} icon="info" /><//>
    <${Section} title="Шаги" aside=${html`<${Segments} label="Размер группы" value=${group} options=${SIZES} onChange=${setGroup} />`} note="Размер группы: чем больше пар, тем больше попыток">
      ${(route.shop.length > 0 || route.dig.length > 0) && html`<${Gather} route=${route} />`}
      ${route.steps.map((step, index) => html`<${StepRow} key=${step.result.id} step=${step} group=${group} number=${index + 1} main=${index === first && (data.goal || data.item.plants)} />`)}<//>`
}

function Gather({ route }) {
  const cost = route.shop.reduce((sum, row) => sum + row.cost, 0)
  return html`<${Card} title="Сначала соберите" icon="basket" aside=${cost > 0 && html`<${Badge} tone="sun" icon="coins">${num(cost)}<//>`}>
    <div class="flowers-gather">${route.shop.map(row => html`<${ItemRow} key=${row.colour.id} item=${row.seed.item} qty=${row.buy || row.qty}
        note=${row.buy ? `Магазин Гленна, ${row.seed.offer.price} за штуку${row.seed.bag ? `, в сумке уже ${row.seed.bag}` : ''}` : 'Уже в сумке'} />`)}
      ${route.dig.map(row => html`<${ItemRow} key=${row.colour.id} item=${row.colour} qty=${row.qty} onClick=${() => go('/flowers/' + row.colour.id)}
        note=${`Куст с островка${row.islet.grade ? ` (${row.islet.grade})` : ''}${row.islet.names.length ? ': ' + row.islet.names[0] + (row.islet.names.length > 1 ? ` и ещё ${row.islet.names.length - 1}` : '') : ''}`} />`)}</div><//>`
}

function StepRow({ step, group, number, main }) {
  const [icon, tone, text] = STATE[step.state]
  return html`<div class="card flowers-step"><span class="flowers-number">${number}</span>
    <div class="flowers-parents">${step.parents.map((parent, index) => html`${index > 0 && html`<${Icon} name="plus" size="14px" />`}<${Bush} item=${parent} text=${`нужно ${parent.need}${parent.plants == null ? '' : `, есть ${parent.plants}`}`} />`)}
      <${Icon} name="arrow-right" /><${Bush} item=${step.result} text=${step.result.plants ? `уже ${bushes(step.result.plants)}` : step.reserve ? `${step.reserve} не срезать` : ''} /></div>
    <div class="stack tight flowers-step-side"><span class="row"><${Badge} tone=${tone} icon=${icon}>${step.result.plants && step.state !== 'growing' ? 'Уже растёт' : text}<//>${step.single && html`<${Badge} tone="sun" title="Эту пару называет только Miracle Parade">один источник<//>`}</span>
      ${step.plot ? html`<${Button} small icon="grid-four" href=${'#/flowers/plots/' + step.plot}>Открыть клумбу<//>`
        : html`<${Button} small kind=${main ? 'main' : 'soft'} icon="shovel" href=${'#' + newPlot(step.pair, group)}>Разметить клумбу<//>`}</div></div>`
}

const Bush = ({ item, text }) => html`<button type="button" class="flowers-bush" onClick=${() => go('/flowers/' + item.id)}><span class=${'item-dot q' + (item.rarity || 1)}><${Art} item=${item} /></span>
  <span class="small"><b>${item.ru}</b><br /><span class="muted">${text}</span></span></button>`

const FROM = { shop: 'семена', islet: 'с островка', breed: 'вывести', unknown: 'неизвестно' }

const Tree = ({ node, root }) => html`<div class="flowers-tree">
  ${node.parents.length > 0 && html`<div class="flowers-branch">${node.parents.map(parent => html`<div class="flowers-twig" key=${parent.item.id}><${Tree} node=${parent} /></div>`)}</div>`}
  <button type="button" class=${cls('flowers-node', root && 'root')} onClick=${() => root || go('/flowers/' + node.item.id)}>
    <span class=${'item-dot q' + (node.item.rarity || 1)}><${Art} item=${node.item} />${!root && html`<span class="item-qty">${node.need}</span>`}</span>
    <span class="flowers-node-name">${node.item.ru}</span>
    ${!root && html`<span class=${cls('flowers-node-from', node.plants >= node.need && 'have')}>${node.plants ? `есть ${node.plants}` : FROM[node.source]}</span>`}</button></div>`

// Клумбы -----------------------------------------------------------------------------------------------------

function Plots() {
  const state = useApi('/flowers/plots')
  return html`<${Page} title="Клумбы" note="Полив отмечается одним нажатием и сбрасывается с новым игровым днём." aside=${html`<${Tabs} value="/plots" />
      ${state.data?.plots.length > 0 && html`<${Button} kind="main" icon="plus" href="#/flowers/plots/new">Новая клумба<//>`}`}>
    <${Load} from=${state}>${({ plots }) => plots.length ? html`<div class="cols" style="--min:300px">${plots.map(plot => html`<${PlotCard} key=${plot.id} plot=${plot} />`)}</div>`
      : html`<${Card}><${Empty} icon="shovel" title="Клумб пока нет" action=${html`<${Button} kind="main" icon="plus" href="#/flowers/plots/new">Разметить первую<//>`}>Выберите цвет, который хотите вывести, и я расставлю кусты так, чтобы осталось место для новых и проход с лейкой.<//><//>`}<//><//>`
}

const PlotCard = ({ plot }) => html`<${Card}><a class="flowers-mini" href=${'#/flowers/plots/' + plot.id} aria-label=${`Открыть клумбу «${plot.name}»`} style=${{ '--cols': plot.cols }}>
    ${plot.cells.map((value, index) => html`<i key=${index} class=${GROUND.includes(value) ? value : 'plant'}>${!GROUND.includes(value) && html`<${Art} item=${plot.palette[value]} />`}</i>`)}</a>
  <div class="row between"><div><h3>${plot.name}</h3><span class="muted small">${plot.planted ? `Посажена ${plot.days ? days(plot.days) + ' назад' : 'сегодня'}, ${bushes(plot.bushes)}` : `План, ${bushes(plot.bushes)}`}</span></div>
    ${plot.planted && (plot.watered ? html`<${Badge} tone="water" icon="check">Полито<//>` : html`<${Water} id=${plot.id} />`)}</div>
  ${plot.results.length > 0 && html`<div class="row small muted"><span>Может вырасти:</span>${plot.results.map(item => html`<span title=${item.ru}><${Art} item=${item} size=${28} /></span>`)}</div>`}<//>`

const Water = ({ id, kind = 'leaf' }) => html`<${Button} kind=${kind} icon="drop" onClick=${() => act('/flowers/plot/water', { id }, 'Полито')}>Полито<//>`

function PlotPage({ id, pairs, group }) {
  const state = useApi(id === 'new' ? `/flowers/plot?pairs=${encodeURIComponent(pairs)}&group=${group}` : `/flowers/plot?id=${id}`)
  const [editing, edit] = useState(id === 'new')
  return html`<${Load} from=${state}>${data => editing || !data.planted ? html`<${Editor} data=${data} done=${() => edit(false)} />` : html`<${Care} data=${data} edit=${() => edit(true)} />`}<//>`
}

/** Сетка клумбы. Стрелки двигают выбор, Enter нажимает. onPaint получает номер клетки при нажатии и протягивании. */
function Grid({ plot, onPaint, drag, label }) {
  const [active, activate] = useState(0), box = useRef()
  const { rows, cols, cells, palette, report } = plot
  const name = (value, index) => value === 'path' ? 'дорожка' : value === 'block' ? 'препятствие' : value ? palette[value]?.ru : report.sprouts[index] ? 'место для нового куста' : 'земля'
  const move = event => {
    const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -cols, ArrowDown: cols }[event.key]
    if (!step) return
    event.preventDefault()
    const next = active + step
    if (next < 0 || next >= rows * cols || (Math.abs(step) === 1 && Math.floor(next / cols) !== Math.floor(active / cols))) return
    activate(next)
    box.current.children[next].focus()
  }
  return html`<div class=${cls('flowers-grid', cols > 13 && 'dense')} ref=${box} style=${{ '--cols': cols }} role="group" aria-label=${label} onKeyDown=${move}>
    ${cells.map((value, index) => html`<button type="button" key=${index} tabindex=${index === Math.min(active, cells.length - 1) ? 0 : -1}
      class=${cls('flowers-cell', !value && (report.sprouts[index] ? 'sprout' : 'bare'), report.grown.includes(index) && 'grown', GROUND.includes(value) ? value : 'plant q' + (palette[value]?.rarity || 1), (report.lonely.includes(index) || report.unreachable.includes(index)) && 'bad')}
      aria-label=${`Ряд ${Math.floor(index / cols) + 1}, место ${index % cols + 1}: ${name(value, index)}`} title=${name(value, index)}
      onFocus=${() => activate(index)} onPointerDown=${event => { if (drag && event.button === 0) onPaint(index) }}
      onPointerEnter=${event => { if (drag && event.buttons === 1) onPaint(index) }}
      onClick=${event => { if (!drag || event.detail === 0) onPaint(index) }}>
      ${value === 'block' ? html`<${Icon} name="x" />` : value === 'path' ? html`<${Icon} name="footprints" />` : value ? html`<${Art} item=${palette[value]} />` : report.sprouts[index] && html`<i></i>`}</button>`)}</div>`
}

const Legend = () => html`<div class="flowers-legend small muted"><span><i class="flowers-cell sprout"><i></i></i>место для нового куста</span><span><i class="flowers-cell bare"></i>земля без пары рядом</span>
  <span><i class="flowers-cell path"></i>дорожка</span><span><i class="flowers-cell block"></i>препятствие</span></div>`

const Totals = ({ report }) => html`<div class="row wrap">${report.counts.map(item => html`<span class="flowers-total" title=${item.ru}><${Art} item=${item} size=${26} /><b>${item.count}</b></span>`)}
  ${report.counts.length > 0 && html`<${Badge} tone="leaf" icon="arrows-left-right">${count(report.active, 'пара', 'пары', 'пар')}<//><${Badge} tone="sun" icon="plant">${count(Object.keys(report.sprouts).length, 'место', 'места', 'мест')} для новых<//>`}
  ${report.lonely.length > 0 && html`<${Badge} tone="berry" icon="warning">без пары: ${report.lonely.length}<//>`}
  ${report.grown.length > 0 && html`<${Badge} tone="plum" icon="sparkle">новый цвет: ${report.grown.length}<//>`}
  ${report.unreachable.length > 0 && html`<${Badge} tone="berry" icon="warning">не подойти с лейкой: ${report.unreachable.length}<//>`}</div>`

const Rules = () => html`<${Card} title="Почему так" icon="lightbulb"><ul class="flowers-rules">
  <li>Родители стоят бок о бок, рядом голая земля. <${Fact} id="flowers.pair" /></li>
  <li>Новый куст растёт только вплотную к паре. <${Fact} id="flowers.distance" /></li>
  <li>Группы в два ряда с пустым рядом между ними: так сажают игроки, и к каждому кусту есть проход.</li>
  <li>Пары по диагонали не считаю: источники спорят. <${Fact} id="flowers.diagonal" /></li>
  <li>Дорожка и препятствие пару разрывают, новый куст там не жду. Как на самом деле, никто не проверил. <${Fact} id="flowers.obstacles" /></li>
  <li>За краем участка считаю проход. Если там стена, нарисуйте её препятствием.</li></ul><//>`

function Care({ data, edit }) {
  const tap = cell => {
    const value = data.cells[cell]
    if (!value) return openSheet('Что здесь выросло', close => html`<${Sprout} data=${data} cell=${cell} close=${close} />`)
    if (!GROUND.includes(value)) openSheet(data.palette[value].ru, close => html`<div class="stack">
      <${Button} wide icon="flower-tulip" onClick=${() => { close(); go('/flowers/' + value) }}>Открыть цвет<//>
      <${Button} wide icon="shovel" onClick=${() => { close(); act('/flowers/plot/dig', { id: data.id, cell }, 'Место свободно') }}>Куст выкопан отсюда<//></div>`, { center: true })
  }
  return html`<${Page} title=${data.name} note=${`Посажена ${date(data.planted)}. ${data.days ? `Прошло ${days(data.days)}.` : 'Первые бутоны возможны завтра.'}`}
    aside=${html`<${Button} kind="ghost" icon="arrow-left" href="#/flowers/plots">Все клумбы<//><${Button} icon="pencil-simple" onClick=${edit}>Изменить<//>
      ${data.watered ? html`<${Badge} tone="water" icon="check">Сегодня полито<//>` : html`<${Water} id=${data.id} kind="main" />`}`}>
    <div class="split" style="--side:310px"><div class="stack loose"><${Card}><p class="muted">Вырос новый куст? Нажмите на его клетку и выберите цвет.</p>
        <${Grid} plot=${data} onPaint=${tap} label="Клумба" /><${Totals} report=${data.report} /><${Legend} /><//><${Rules} /></div>
      <div class="stack loose"><${Card} title="Может вырасти" icon="sparkle">${data.report.results.length ? data.report.results.map(item => html`<${ItemRow} key=${item.id} item=${item} onClick=${() => go('/flowers/' + item.id)} />`)
          : html`<p class="muted">${data.report.pairs ? 'Свободных мест рядом с парами нет. Выкопайте лишние кусты.' : 'Пары, из которой выходит новый цвет, на клумбе нет.'}</p>`}
          <p class="small muted">Каждый день это случайность. Часто вырастает копия родителя: выкопайте её, чтобы освободить место. <${Fact} id="flowers.copies" short /></p><//></div></div><//>`
}

function Sprout({ data, cell, close }) {
  const likely = data.report.sprouts[cell] || []
  const parents = data.report.counts.filter(item => !likely.includes(item.id))
  const pick = async item => {
    close()
    const answer = await act('/flowers/plot/sprout', { id: data.id, cell, colour: item.id }, null)
    if (answer) toast(answer.goal_closed ? `Цель достигнута: ${low(item.ru)}` : `Новый куст: ${low(item.ru)}`, { undo: answer.change_id })
  }
  const Choice = ({ title, items }) => items.length > 0 && html`<div class="stack"><h3>${title}</h3><div class="tiles">${items.map(item => html`<${Item} key=${item.id} item=${item} onClick=${() => pick(item)} />`)}</div></div>`
  return html`<${Choice} title="Новый цвет" items=${data.report.results.filter(item => likely.includes(item.id))} /><${Choice} title="Копия с этой клумбы" items=${parents} />
    <${Button} icon="magnifying-glass" onClick=${() => openPicker({ title: 'Какой цвет вырос', allow: data.colours, onPick: item => { closeSheet(); pick(item) } })}>Другой цвет<//>`
}

const TOOLS = [['', 'Земля', 'eraser'], ['path', 'Дорожка', 'footprints'], ['block', 'Препятствие', 'x']]

function Editor({ data, done }) {
  const [plot, set] = useState(data), [tool, take] = useState('path'), [limit, setLimit] = useState({ own: false, whole: false })
  const latest = useRef(plot), timer = useRef(), outside = useRef({}) // клетки за краем уменьшенного участка
  const change = next => { latest.current = { ...latest.current, ...next }; set(latest.current) }
  const check = () => {
    clearTimeout(timer.current)
    timer.current = setTimeout(async () => {
      const { rows, cols, cells } = latest.current
      const answer = await act('/flowers/plot/check', { rows, cols, cells }, null)
      if (answer) change({ report: answer.report, palette: { ...latest.current.palette, ...answer.palette } })
    }, 120)
  }
  useEffect(() => () => clearTimeout(timer.current), [])
  const paint = cell => {
    if (latest.current.cells[cell] === tool) return
    change({ cells: latest.current.cells.map((value, index) => index === cell ? tool : value) })
    check()
  }
  const resize = (rows, cols) => {
    const old = latest.current, spot = (index, width) => `${Math.floor(index / width)}:${index % width}`
    old.cells.forEach((value, index) => { outside.current[spot(index, old.cols)] = value })
    const cells = Array.from({ length: rows * cols }, (_, index) => outside.current[spot(index, cols)] || '')
    change({ rows, cols, cells, report: { ...old.report, sprouts: {}, grown: [], lonely: [], unreachable: [] } })
    check()
  }
  const place = async (pairs = latest.current.pairs, limits = limit) => {
    const { rows, cols, cells } = latest.current
    const answer = await act('/flowers/plot/arrange', { id: data.id, rows, cols, cells, pairs, group: data.group, ...limits }, null)
    if (!answer) return
    clearTimeout(timer.current)
    outside.current = {}
    change({ cells: answer.cells, report: answer.report, palette: { ...latest.current.palette, ...answer.palette } })
    if (answer.left_out.length) toast(`Не поместились: ${answer.left_out.join('; ')}`)
  }
  const switchLimit = next => { setLimit({ ...limit, ...next }); place(plot.pairs, { ...limit, ...next }) }
  const setPairs = (pairs, species) => {
    change({ pairs, name: species && /^Клумба( \d+)?$/.test(latest.current.name) ? species : latest.current.name })
    if (pairs.length) place(pairs)
  }
  const save = async plant => {
    const { rows, cols, cells, name, pairs } = latest.current
    const answer = await act('/flowers/plot/save', { id: data.id, name, rows, cols, cells, pairs, plant }, plant ? 'Клумба посажена' : 'Клумба сохранена')
    if (!answer) return
    if (data.id) done()
    else go('/flowers/plots/' + answer.id)
  }
  const options = Object.fromEntries(data.options.map(row => [row.pair.join('+'), row]))
  const chosen = plot.pairs.map(pair => options[pair.join('+')]).filter(Boolean)
  const colours = [...new Map([...chosen.flatMap(row => [row.a, row.b]), ...plot.report.counts, ...(plot.palette[tool] ? [plot.palette[tool]] : [])].map(item => [item.id, item])).values()]
  const pickPair = () => openSheet('Какой цвет вывести', close => html`<${PairList} options=${data.options} chosen=${plot.pairs} pick=${row => { close(); setPairs([...latest.current.pairs, row.pair], row.species) }} />`)
  return html`<${Page} title=${data.id ? data.name : 'Новая клумба'} note="Отметьте на участке дорожки и препятствия, потом расставьте кусты. Любую клетку можно поправить вручную."
    aside=${html`<${Button} kind="ghost" icon="arrow-left" onClick=${() => data.planted ? done() : go('/flowers/plots')}>${data.planted ? 'Не менять' : 'Все клумбы'}<//>
      ${data.planted ? html`<${Button} kind="main" icon="check" onClick=${() => save(false)}>Сохранить<//>`
        : html`<${Button} icon="floppy-disk" onClick=${() => save(false)}>Сохранить план<//><${Button} kind="main" icon="shovel" disabled=${!plot.report.counts.length} onClick=${() => save(true)}>Уже посажено<//>`}`}>
    <div class="split" style="--side:310px"><div class="stack loose"><${Card}>
        <div class="flowers-tools" role="group" aria-label="Чем рисовать">${TOOLS.map(([key, text, icon]) => html`<${Chip} key=${key} on=${tool === key} icon=${icon} onClick=${() => take(key)}>${text}<//>`)}
          ${colours.map(item => html`<button type="button" key=${item.id} class=${cls('flowers-swatch', tool === item.id && 'on')} aria-pressed=${tool === item.id} title=${item.ru} aria-label=${item.ru} onClick=${() => take(item.id)}><${Art} item=${item} size=${30} /></button>`)}
          <${Button} small kind="ghost" icon="plus" onClick=${() => openPicker({ title: 'Какой цветок посадить', allow: data.colours, onPick: item => { change({ palette: { ...latest.current.palette, [item.id]: item } }); take(item.id) } })}>Цветок<//></div>
        <${Grid} plot=${plot} onPaint=${paint} drag label="План клумбы" /><${Totals} report=${plot.report} /><${Legend} /><//><${Rules} /></div>
      <div class="stack loose"><${Card} title="Участок" icon="selection">
          <label class="field"><span>Название</span><input class="input" maxlength="40" value=${plot.name} onInput=${event => change({ name: event.target.value })} /></label>
          <div class="row between"><span>Рядов</span><${Stepper} value=${plot.rows} min=${1} max=${20} label="Рядов" onChange=${rows => resize(rows, plot.cols)} /></div>
          <div class="row between"><span>Клеток в ряду</span><${Stepper} value=${plot.cols} min=${1} max=${20} label="Клеток в ряду" onChange=${cols => resize(plot.rows, cols)} /></div><//>
        <${Card} title="Что выводим" icon="sparkle">${chosen.map(row => html`<div class="row" key=${row.pair.join()}><${Mix} ...${row} /><span class="small strong grow">${row.result.ru}</span>
            <${Button} small kind="ghost" icon="x" title=${`Убрать: ${row.result.ru}`} onClick=${() => setPairs(plot.pairs.filter(pair => pair.join() !== row.pair.join()))} /></div>`)}
          <${Button} icon="plus" onClick=${pickPair}>${chosen.length ? 'Ещё пара' : 'Выбрать цвет'}<//>
          ${chosen.length > 0 && html`<hr class="divider" /><${Switch} on=${limit.own} onChange=${own => switchLimit({ own })}>Только мои кусты и семена<//>
            <${Switch} on=${limit.whole} onChange=${whole => switchLimit({ whole })}>Занять весь участок<//>
            <${Button} kind="leaf" icon="magic-wand" onClick=${() => place()}>Расставить заново<//>`}<//>
        ${data.id && html`<${Button} kind="ghost" icon="trash" onClick=${() => confirm('Убрать клумбу?', 'Кусты останутся в счёте сада, пропадёт только план.', 'Убрать', () => { act('/flowers/plot/delete', { id: data.id }, 'Клумба убрана'); go('/flowers/plots') })}>Убрать клумбу<//>`}</div></div><//>`
}

function PairList({ options, chosen, pick }) {
  const taken = new Set(chosen.map(pair => pair.join('+')))
  const free = options.filter(row => !taken.has(row.pair.join('+')))
  const group = (title, rows) => rows.length > 0 && html`<div class="stack tight"><h3>${title}</h3>${rows.map(row => html`<button type="button" class="flowers-mix" key=${row.pair.join()} onClick=${() => pick(row)}>
    <${Mix} ...${row} /><span class="small grow"><b>${row.result.ru}</b><br /><span class="muted">${row.a.id === row.b.id ? `${row.a.ru}, два куста` : `${row.a.ru} и ${low(row.b.ru)}`}</span></span></button>`)}</div>`
  return html`${group('Кусты уже есть', free.filter(row => row.ready))}${group('Остальные пары', free.filter(row => !row.ready))}`
}
