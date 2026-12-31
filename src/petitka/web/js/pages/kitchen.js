// Кухня: каталог блюд, страница рецепта, список готовки и продажа лишнего.
import { html, useState, useEffect, useApi, Load, Page, Section, Card, Segments, Search, Chip, Badge, Button, Icon, Item, ItemRow, Art, Person, Stepper,
  Switch, Empty, Fact, Out, act, go, openItem, openSheet, toast, num, count, left, ago, time, cls } from '../kit.js'

const FILTERS = [
  ['ready', 'Могу приготовить сейчас', 'cooking-pot', row => row.portions > 0 && row.known !== false],
  ['lacking', 'Не хватает', 'basket', (row, stocked) => stocked && !row.covered && !row.random && row.known !== false],
  ['friends', 'Для друзей', 'heart', row => row.fans.length > 0],
  ['self', 'Для себя', 'lightning', row => !!row.effect],
  ['sale', 'Для продажи', 'coins', row => row.profit?.[1] > 0 && (row.covered || row.skill > 1)],
  ['complex', 'Для сложного блюда', 'tree-structure', row => row.complex],
]
const EXCLUDES = { ready: 'lacking', lacking: 'ready' }
const NOTES = {
  lacking: 'Сюда входят и блюда, про продукты которых в сумке ничего не записано.',
  friends: 'Блюда, которые обожают или любят соседи с вашей планеты.',
  self: 'Блюда с полезным эффектом для того, кто их съест. Эффект срабатывает не всегда.',
  sale: 'Блюда, которые могут выйти дороже своих продуктов. Прибавку даёт мастерство.',
  complex: 'Рецептов, где блюдо само идёт в другое блюдо, в справочнике нет. Здесь те, для которых сначала нужно вырастить или поймать продукт особого сорта.',
}
const known = row => row.known === true ? 0 : row.known === null ? 1 : 2
const SORTS = {
  fit: ['Доступные', (a, b) => known(a) - known(b) || (b.portions > 0) - (a.portions > 0) || b.wanted - a.wanted || a.random - b.random || a.missing - b.missing],
  profit: ['Выгодные', (a, b) => (b.profit?.[0] ?? -999) - (a.profit?.[0] ?? -999) || (b.profit?.[1] ?? -999) - (a.profit?.[1] ?? -999)],
  missing: ['Почти собранные', (a, b) => a.random - b.random || (a.missing || 99) - (b.missing || 99) || known(a) - known(b)],
  level: ['По уровню', (a, b) => (a.chef ?? 99) - (b.chef ?? 99)],
}
const memory = { text: '', on: [], sort: 'fit', top: 0 }  // вид каталога сохраняется, пока игрок смотрит рецепт
const scroller = () => document.querySelector('main')
const plain = text => text.toLowerCase().replaceAll('ё', 'е')

const span = ([low, high]) => low === high ? num(low) : `${num(low)}–${num(high)}`
const signed = value => (value > 0 ? '+' : value < 0 ? '−' : '') + num(Math.abs(value))
/** Выгода словами. Когда мастерство неизвестно, честно показывает границы. */
const gain = ([low, high]) => low === high ? signed(low) : low === 0 ? `до ${signed(high)}` : high === 0 ? `от ${signed(low)}` : `${signed(low)}…${signed(high)}`
const lower = text => text.charAt(0).toLowerCase() + text.slice(1)
const portions = n => count(n, 'порция', 'порции', 'порций')
const want = (id, qty = 1) => act('/today/goal', { type: 'dish', id, qty }, 'Добавлено в список готовки')

export default function Kitchen({ args }) {
  const [view = ''] = args
  useEffect(() => { if (view) scroller()?.scrollTo({ top: 0, behavior: 'instant' }) }, [view])
  if (view.startsWith('recipe.')) return html`<${Recipe} id=${view} key=${view} />`
  const tabs = html`<${Segments} label="Раздел кухни" value=${view} onChange=${key => go('/kitchen' + (key && '/' + key))}
    options=${[['', 'Рецепты', 'book-open'], ['list', 'Список готовки', 'list-checks'], ['market', 'Продать', 'coins']]} />`
  if (view === 'list') return html`<${Page} title="Список готовки" note="Все блюда из списка делят один запас: один помидор не попадёт в две кастрюли." aside=${tabs}><${Session} /><//>`
  if (view === 'market') return html`<${Page} title="Продать лишнее" note="Только то, что никому не обещано и лежит с запасом." aside=${tabs}><${Market} /><//>`
  return html`<${Page} title="Кухня" aside=${tabs}><${Dishes} /><//>`
}

// Каталог ---------------------------------------------------------------------------------------------

function Dishes() {
  const state = useApi('/kitchen/dishes')
  const [text, type] = useState(memory.text), [on, setOn] = useState(memory.on), [sort, setSort] = useState(memory.sort), [marking, setMarking] = useState(false)
  Object.assign(memory, { text, on, sort })
  useEffect(() => { if (state.data) scroller()?.scrollTo({ top: memory.top, behavior: 'instant' }) }, [!!state.data])
  const toggle = key => setOn(on.includes(key) ? on.filter(other => other !== key) : [...on.filter(other => other !== EXCLUDES[key]), key])
  return html`<${Load} from=${state}>${data => {
    const words = plain(text).split(/\s+/).filter(Boolean)
    const fits = row => FILTERS.every(([key, , , test]) => !on.includes(key) || test(row, data.stocked)) && words.every(word => plain(`${row.ru} ${row.en} ${row.type}`).includes(word))
    const rows = data.rows.filter(fits).sort(SORTS[sort][1])
    const note = NOTES[on.at(-1)]
    return html`${(data.marked === 0 || marking) && html`<${Marker} data=${data} first=${data.marked === 0} start=${() => setMarking(true)} close=${() => setMarking(false)} />`}
      <div class="stack"><div class="row wrap"><div class="kitchen-search"><${Search} value=${text} onChange=${type} placeholder="Блюдо по-русски или по-английски" /></div>
          <${Segments} label="Порядок" value=${sort} onChange=${setSort} options=${Object.entries(SORTS).map(([key, [title]]) => [key, title])} /></div>
        <div class="row wrap kitchen-chips">${FILTERS.map(([key, title, icon, test]) => html`<${Chip} key=${key} on=${on.includes(key)} icon=${icon} onClick=${() => toggle(key)}>${title} <b>${data.rows.filter(row => test(row, data.stocked)).length}</b><//>`)}
          ${data.marked > 0 && !marking && html`<${Button} small kind="ghost" icon="checks" onClick=${() => setMarking(true)}>Отметить рецепты<//>`}</div>
        ${note && html`<p class="muted small">${note}</p>`}</div>
      ${rows.length ? html`<div class="kitchen-grid">${rows.map(row => html`<${Dish} key=${row.id} row=${row} marking=${marking} stocked=${data.stocked} />`)}</div>`
        : html`<${Nothing} on=${on} data=${data} clear=${() => { setOn([]); type('') }} />`}`
  }}<//>`
}

function Nothing({ on, data, clear }) {
  const [title, text, action] = on.includes('friends') && !data.residents ? ['Пока неизвестно, кто живёт на планете', 'Отметьте своих соседей, и здесь появятся их любимые блюда.', html`<${Button} icon="users-three" href="#/neighbors">К соседям<//>`]
    : !data.stocked && ['ready', 'lacking', 'sale'].some(key => on.includes(key)) ? ['Пока неизвестно, что лежит в сумке', 'Сделайте снимок сумки, и Петитка сравнит её с рецептами.', html`<${Button} icon="scan" href="#/import">Снимок сумки<//>`]
      : ['Таких блюд не нашлось', 'Уберите один из фильтров или измените поиск.', html`<${Button} icon="x" onClick=${clear}>Показать все блюда<//>`]
  return html`<${Empty} icon="cooking-pot" title=${title} action=${action}>${text}<//>`
}

function Marker({ data, first, start, close }) {
  const [level, set] = useState(data.chef_level || 1)
  const mark = async () => { if (await act('/kitchen/known-level', { level }, `Отмечены блюда до уровня ${level}`)) start() }
  return html`<section class="card tone-sun kitchen-marker"><div class="stack tight grow"><h2>${first ? 'Какие блюда вы уже готовите?' : 'Отметьте знакомые рецепты'}</h2>
      <p class="muted">${first ? data.chef_level ? 'Кнопка отметит все блюда до вашего уровня повара. Остальные отметите нажатием.' : 'Укажите свой уровень повара, и Петитка отметит блюда до него. Остальные отметите нажатием.' : 'Нажимайте на блюда ниже. Или отметьте сразу все до своего уровня повара.'}</p></div>
    <div class="row wrap">${!(first && data.chef_level) && html`<span class="strong">Уровень повара</span><${Stepper} value=${level} min=${1} max=${10} label="Уровень повара" onChange=${set} />`}
      <${Button} kind=${first ? 'main' : 'leaf'} icon="checks" onClick=${mark}>Отметить все до уровня ${level}<//>
      ${!first && html`<${Button} kind="ghost" onClick=${close}>Готово<//>`}</div></section>`
}

function status(row, stocked) {
  if (row.random) return ['plum', 'sparkle', 'Выпадает случайно']
  if (row.portions > 0) return [row.known === false ? null : 'leaf', 'check', portions(row.portions)]
  if (!stocked) return [null, 'cooking-pot', row.type]
  if (row.slots.some(slot => slot.state === 'open')) return [null, 'hand-tap', 'Продукты на выбор']
  return row.slots.some(slot => slot.state === 'short') ? ['berry', 'basket', `Не хватает ${row.missing}`] : [null, 'question', row.missing > 1 ? `Не записано продуктов: ${row.missing}` : `Есть ли ${lower(row.slots.find(slot => slot.state === 'unknown').label)}?`]
}

function Dish({ row, marking, stocked }) {
  const [tone, icon, text] = status(row, stocked)
  const open = () => { memory.top = scroller()?.scrollTop || 0; go('/kitchen/' + row.id) }
  const press = () => marking ? act('/kitchen/known', { id: row.id, on: row.known !== true }, null) : open()
  const locked = row.known === false && (row.chef ? `с ${row.chef} уровня` : row.random ? null : 'Рецепт не отмечен')
  return html`<article class=${cls('kitchen-dish', row.known === false && !row.random && 'dim', marking && row.known && 'marked')}>
    <button type="button" class="kitchen-open" onClick=${press} aria-pressed=${marking ? row.known === true : null} aria-label=${row.ru}></button>
    <span class=${'item-dot q' + (row.rarity || 1)}><${Art} item=${row} /></span>
    <h3>${row.ru}</h3><div class="kitchen-line"><${Badge} tone=${tone} icon=${icon}>${text}<//>${locked ? html`<span class="muted small nowrap">${locked}</span>` : row.profit?.[1] > 0 && row.covered && html`<span class="kitchen-gain" title="Выгода против продажи продуктов"><${Icon} name="coins" />${gain(row.profit)}</span>`}</div>
    ${!row.random && !marking && html`<button type="button" class=${cls('kitchen-want', row.wanted && 'on')} aria-label=${row.wanted ? 'Открыть список готовки' : `Хочу приготовить: ${row.ru}`} title=${row.wanted ? 'В списке готовки' : 'Хочу приготовить'}
      onClick=${() => row.wanted ? go('/kitchen/list') : want(row.id)}>${row.wanted ? html`<${Icon} name="list-checks" />` : html`<${Icon} name="plus" />`}</button>`}
    ${marking && html`<span class="kitchen-want mark" aria-hidden="true">${row.known === true && html`<${Icon} name="check-fat" />`}</span>`}
    <div class="kitchen-foot"><span class="kitchen-slots">${row.slots.map((slot, index) => html`<span key=${index} class=${cls('kitchen-slot', slot.state !== 'ok' && 'off')} title=${slot.label + (slot.state === 'ok' ? '' : ': пока нет')}>
        ${slot.item ? html`<${Art} item=${slot.item} size=${26} />` : html`<${Icon} name="question" />`}</span>`)}${row.effect && html`<span class="muted small clip"><${Icon} name="lightning" />${row.effect}</span>`}</span>
      <span class="kitchen-fans">${row.fans.slice(0, 4).map(person => html`<span key=${person.id} class=${person.mood}><${Person} person=${{ ...person, ru: `${person.ru}: ${person.mood === 'loved' ? 'обожает' : 'нравится'}` }} size=${28} /></span>`)}</span></div>
  </article>`
}

// Рецепт ------------------------------------------------------------------------------------------------

function Recipe({ id }) {
  const [qty, setQty] = useState(null)
  const state = useApi(`/kitchen/dish?id=${id}` + (qty ? `&portions=${qty}` : ''))
  const [shown, keep] = useState(null)
  useEffect(() => { if (state.data) keep(state.data) }, [state.data])
  const data = state.data || shown
  return html`<div class="page"><div><${Button} kind="ghost" small icon="arrow-left" onClick=${() => go('/kitchen')}>Все рецепты<//></div>
    <${Load} from=${data ? { data, path: id } : state}>${() => html`<${RecipeHead} data=${data} qty=${data.portions} setQty=${setQty} />
      ${data.random ? html`<${Card} title="Как получить" icon="sparkle"><p>Чудесный пир иногда получается вместо обычного блюда того же вида. Точный шанс игра не показывает.</p><div><${Fact} id="cooking.miracle-feast" /></div><//>`
        : html`<div class="split"><div class="stack loose"><${Slots} data=${data} /></div><div class="stack loose"><${Money} data=${data} /><${Uses} data=${data} /></div></div>`}`}<//></div>`
}

function RecipeHead({ data, qty, setQty }) {
  const { item, wanted } = data
  const cook = () => act('/kitchen/cook', { id: item.id, portions: qty, seen: data.seen }, `Готово: ${portions(qty)}`)
  const locked = data.known === false && data.chef > (data.chef_level || 0)
  return html`<section class="card kitchen-head"><span class=${'item-dot q' + (item.rarity || 1)}><${Art} item=${item} /></span>
    <div class="stack grow"><div class="stack tight"><h1>${item.ru}</h1><span class="muted small">${item.en}</span></div>
      <div class="row wrap kitchen-badges"><${Badge}>${data.type}<//>${data.cookware && html`<${Badge} icon="cooking-pot">${data.cookware}<//>`}
        <${Badge} tone=${locked ? 'sun' : null} icon="chef-hat">${data.chef ? `С ${data.chef} уровня готовки` : data.group}<//><${Badge} tone="leaf" icon="lightning">Сила +${data.strength}<//>
        ${data.have != null && html`<${Badge} tone="water" icon="backpack">В сумке ${num(data.have)}<//>`}</div>
      ${data.desc && html`<p class="muted">${data.desc}</p>`}
      ${data.teacher && html`<button type="button" class="item-row kitchen-teacher" onClick=${() => go('/neighbors/' + data.teacher.id)}><${Person} person=${data.teacher} size=${34} /><span class="small">Секретный рецепт, его знает ${data.teacher.ru}${data.teacher_bond ? `. Сейчас доверие ${data.teacher_bond} уровня` : ''}</span></button>`}
      ${!data.random && html`<div class="row wrap kitchen-do"><${Stepper} value=${qty} min=${1} max=${30} label="Порций" onChange=${setQty} />
        ${data.can_cook && html`<${Button} kind="main" icon="cooking-pot" onClick=${cook}>Приготовить<//>`}
        ${wanted ? html`<${Button} icon="list-checks" href="#/kitchen/list">В списке: ${num(wanted.qty)}<//>` : html`<${Button} kind=${data.can_cook ? 'soft' : 'main'} icon="plus" onClick=${() => want(item.id, qty)}>Хочу приготовить<//>`}
        ${data.have > 0 && html`<${Button} icon="coins" onClick=${() => openSheet('Продать блюдо', close => html`<${Sell} data=${data} close=${close} />`, { center: true })}>Продать<//>`}
        <${Switch} on=${data.known === true} onChange=${on => act('/kitchen/known', { id: item.id, on }, null)}>Рецепт знаю<//></div>
      <p class="muted small">${data.most > 0 ? `Продуктов хватит на ${count(data.most, 'порцию', 'порции', 'порций')}.` : 'По записям в сумке, продуктов на порцию пока нет.'}
        ${data.unknown_picks.length > 0 && html` Сколько у вас «${data.unknown_picks.join('», «')}», неизвестно, поэтому из сумки это не спишется.`}</p>`}</div></section>`
}

function Sell({ data, close }) {
  const [qty, set] = useState(1)
  const price = data.price && data.price.map(value => value * qty)
  return html`<div class="row"><span class="item-dot"><${Art} item=${data.item} /></span><div class="stack tight grow"><span class="strong">${data.item.ru}</span><span class="muted small">В сумке ${num(data.have)}</span></div>
      <${Stepper} value=${qty} min=${1} max=${data.have} label="Сколько продать" onChange=${set} /></div>
    <p class="muted">${price ? `Гленн даст от ${num(price[0])} до ${count(price[1], 'монетки', 'монеток', 'монеток')}: зависит от того, из чего блюдо готовили.` : 'Сколько стоит это блюдо, неизвестно: цена складывается из продуктов.'}</p>
    ${data.promised && html`<p class="kitchen-hint"><${Icon} name="shield-check" /><span>${data.promised}</span></p>`}
    <${Button} kind="leaf" icon="coins" onClick=${async () => { if (await act('/kitchen/sell', { id: data.item.id, qty }, 'Продано')) close() }}>Продано: ${num(qty)}<//>`
}

const pick = (id, slot, item) => act('/kitchen/pick', { id, slot, item }, null)

function Slots({ data }) {
  return html`<${Section} title="Продукты" note=${data.picked ? null : 'Петитка берёт самые простые из вашей сумки'}
      aside=${data.picked && html`<${Button} small kind="ghost" icon="magic-wand" onClick=${() => act('/kitchen/pick', { id: data.item.id }, null)}>Подобрать за меня<//>`}>
    ${data.slots.map(slot => html`<${Slot} key=${slot.index} recipe=${data.item.id} slot=${slot} />`)}<//>`
}

function Slot({ recipe, slot }) {
  const mine = slot.options.filter(row => row.have > 0), using = slot.use.map(row => row.item.id)
  const choose = row => row.state === 'busy' ? openItem(row.id) : pick(recipe, slot.index, row.id)
  const all = () => openSheet(slot.label, close => html`<${Options} slot=${slot} choose=${row => { choose(row); row.state === 'busy' || close() }} />`, { wide: true })
  const special = slot.options.find(row => row.state === 'special' && using.includes(row.id))
  return html`<article class="card kitchen-need"><div class="row between top"><div class="stack tight"><h3>${slot.label}</h3>
        <span class="muted small">${slot.use.length ? slot.use.map(row => `${row.item.ru}${row.qty > 1 ? ` × ${row.qty}` : ''}`).join(', ') : WORDS[slot.state]}</span></div>
      ${slot.missing > 0 ? html`<${Badge} tone=${slot.state === 'short' ? 'berry' : 'sun'} icon=${slot.state === 'open' ? 'hand-tap' : 'basket'}>${slot.state === 'open' ? 'Выберите сами' : `Нужно ещё ${num(slot.missing)}`}<//>` : html`<${Badge} tone="leaf" icon="check">Есть<//>`}</div>
    ${mine.length > 0 && html`<div class="kitchen-options">${mine.slice(0, 7).map(row => html`<${Item} key=${row.id} item=${row} qty=${row.state === 'busy' ? row.have : row.free} name=${false} off=${row.state === 'busy'} picked=${using.includes(row.id) || slot.pick === row.id}
        mark=${row.state === 'busy' ? 'lock-simple' : row.state === 'special' ? 'crown-simple' : null} onClick=${() => choose(row)} />`)}
      ${slot.options.length > mine.length || mine.length > 7 ? html`<button type="button" class="kitchen-more" onClick=${all}><${Icon} name="squares-four" /><span>Все ${num(slot.options.length)}</span></button>` : null}</div>`}
    ${mine.length === 0 && html`<div><${Button} small icon="squares-four" onClick=${all}>${slot.open ? 'Возможно, подойдёт' : 'Что подходит'}: ${num(slot.options.length)}<//></div>`}
    ${slot.open && html`<p class="muted small">Точного списка продуктов для этого места нет. По наблюдениям игроков, подходят ${slot.label.startsWith('Веган') ? 'овощи, ' : 'мясо, '}рыба и морепродукты${slot.grade ? ` с качеством «${slot.grade.toLowerCase()}»` : ''}.</p>`}
    ${special && html`<p class="kitchen-hint"><${Icon} name="crown-simple" /><span>${special.note}. Этому блюду хватит и обычного, но выбор за вами.</span></p>`}
    ${slot.missing > 0 && slot.saved.length > 0 && html`<p class="kitchen-hint"><${Icon} name="shield-check" /><span>${slot.saved.map(row => `${row.ru}: ${lower(row.note)}`).join('. ')}. Чтобы всё-таки взять, нажмите на картинку.</span></p>`}
    ${slot.sources.length > 0 && html`<div class="stack tight kitchen-sources"><span class="strong small">Где взять</span>${slot.sources.map(row => html`<${Source} key=${row.item.id} row=${row} />`)}</div>`}
    ${!slot.exact && html`<p class="muted small">Игра показывает ${num(slot.count)} подходящих продуктов, справочник знает ${num(slot.options.length)}.</p>`}</article>`
}

const WORDS = { short: 'По вашим записям, свободных нет', unknown: 'Есть ли это у вас, неизвестно', open: 'Продукт ещё не выбран' }

const Source = ({ row }) => html`<${ItemRow} item=${row.item} note=${html`${[row.where, row.zone].filter(Boolean).join(', ') || 'Место неизвестно'}${row.seeds?.have != null && ` (у вас ${num(row.seeds.have)})`}${row.how && html`<br />${row.how}`}`} />`

function Options({ slot, choose }) {
  const [more, show] = useState(false)
  const mine = slot.options.filter(row => row.have > 0), rest = slot.options.filter(row => !(row.have > 0))
  return html`${mine.length > 0 && html`<div class="stack"><h3>У вас есть</h3>${mine.map(row => html`<${ItemRow} key=${row.id} item=${row} onClick=${() => choose(row)}
        note=${row.note || (row.free < row.have ? `Свободно ${num(row.free)} из ${num(row.have)}` : `В сумке ${num(row.have)}`)}>${row.state === 'busy' ? html`<${Icon} name="lock-simple" label="Занято" />` : html`<${Icon} name="caret-right" />`}<//>`)}</div>`}
    ${rest.length > 0 && html`<div class="stack"><h3>Тоже подходит</h3><div class="tiles">${rest.slice(0, more ? 999 : 24).map(row => html`<${Item} key=${row.id} item=${row} qty=${row.have} onClick=${() => choose(row)} />`)}</div>
      ${!more && rest.length > 24 && html`<${Button} onClick=${() => show(true)}>Показать все ${num(rest.length)}<//>`}</div>`}`
}

function Money({ data }) {
  const { deal, tiers, skill, price } = data
  const tier = tiers.find(row => row.level === skill)
  return html`<${Card} title="Выгода" icon="coins">
    ${deal ? html`<dl class="kitchen-sums"><dt>Продукты по отдельности</dt><dd>${span(deal.raw)}</dd><dt>Блюдо примерно</dt><dd>${span(deal.price)}</dd>
        <dt class="strong">${deal.profit[1] < 0 ? 'Готовить на продажу невыгодно' : 'Готовить выгоднее на'}</dt><dd class=${cls('strong', deal.profit[0] > 0 && 'good', deal.profit[1] < 0 && 'bad')}>${gain(deal.profit)}</dd></dl>`
      : html`<dl class="kitchen-sums"><dt>Блюдо стоит</dt><dd>${price ? span(price) : 'неизвестно'}</dd></dl><p class="muted small">Точнее скажу, когда найдутся все продукты: цена складывается из них.</p>`}
    ${data.markets.length > 0 && html`<p class="muted small">${data.markets.join(', ')}: сегодня это покупает Дневной рынок, цена меняется. <a href="#/kitchen/market">Указать цену</a></p>`}
    <div class="stack tight"><span class="strong small">Мастерство блюда</span><div class="kitchen-tiers">${tiers.map(row => html`<button type="button" key=${row.level} class=${cls(row.level === skill && 'on')} aria-pressed=${row.level === skill}
        onClick=${() => act('/kitchen/skill', { id: data.item.id, level: row.level === skill ? null : row.level }, null)}><span>${row.name}</span><small>${row.bonus ? `+${row.bonus}%` : 'без прибавки'}</small></button>`)}</div>
      <span class="muted small">${tier ? tier.fail ? `Шанс неудачного блюда ${num(tier.fail)}%.` : 'Неудач больше не бывает.' : 'Выберите ступень из игры, и выгода станет точной.'}</span></div>
    <div class="row wrap"><${Fact} id="cooking.ingredient-price" /><${Fact} id="cooking.proficiency" /></div><//>`
}

function Uses({ data }) {
  const loved = data.fans.filter(person => person.mood === 'loved'), liked = data.fans.filter(person => person.mood === 'liked')
  const people = (title, icon, tone, list) => list.length > 0 && html`<div class="stack tight"><div><${Badge} tone=${tone} icon=${icon}>${title}<//></div><div class="row wrap kitchen-people">${list.map(person => html`<button type="button" key=${person.id} class=${cls('item-row', !person.home && 'away')} title=${person.home ? 'Живёт у вас' : 'Пока не живёт у вас'}
      onClick=${() => go('/neighbors/' + person.id)}><${Person} person=${person} size=${32} /><span class="small">${person.ru}</span></button>`)}</div></div>`
  return html`${data.effects.length > 0 && html`<${Card} title="Эффект" icon="lightning">${data.effects.map(row => html`<div class="stack tight" key=${row.eat || row.gift}><span class="strong">${row.eat || row.gift}</span>
        <span class="muted small">${row.what} ${row.length && `${row.length}.`}</span><span class="small">${row.eat ? `Шанс ${num(row.eat_chance)}%, если съесть` : `Шанс ${num(row.gift_chance)}%, если подарить`}</span></div>`)}<div><${Fact} id="cooking.effects" /></div><//>`}
    <${Card} title="Кому подарить" icon="gift">${data.fans.length ? html`${people('Обожают', 'heart', 'berry', loved)}${people('Нравится', 'thumbs-up', 'leaf', liked)}` : html`<p class="muted small">Никто из соседей не отмечает это блюдо среди любимых.</p>`}
      ${data.link && html`<span class="small"><${Out} href=${data.link}>Рецепт на Miracle Parade<//></span>`}<//>`
}

// Список готовки --------------------------------------------------------------------------------------------

function Session() {
  const state = useApi('/kitchen/session')
  return html`<${Load} from=${state}>${data => {
    if (!data.orders.length) return html`<${Empty} icon="cooking-pot" title="Что хочется приготовить?" action=${html`<${Button} kind="main" icon="book-open" href="#/kitchen">Выбрать блюда<//>`}>Нажмите плюс на любом рецепте. Здесь появится, на что хватает продуктов и что нужно докупить или собрать.<//>`
    return html`<div class="split"><div class="stack">${data.orders.map(row => html`<${Order} key=${row.goal} row=${row} />`)}</div>
      <div class="stack loose">${data.spend.length > 0 && html`<${Card} title="Уйдёт из сумки" icon="backpack"><div class="kitchen-spend">${data.spend.map(row => html`<${ItemRow} key=${row.item.id} item=${row.item} note=${`Останется ${num(row.left)}`}><span class="strong">${num(row.qty)}</span><//>`)}</div>
          ${data.deal && html`<dl class="kitchen-sums"><dt>Блюда стоят примерно</dt><dd>${span(data.deal.price)}</dd><dt>Продукты по отдельности</dt><dd>${span(data.deal.raw)}</dd></dl>`}
          <${Button} kind="main" icon="check-circle" wide onClick=${() => act('/kitchen/cook-all', { seen: data.seen }, 'Приготовлено')}>Приготовлено: ${portions(data.ready)}<//><//>`}
        ${data.buy.length > 0 && html`<${Card} title="Докупить и собрать" icon="basket">${data.buy.map((row, index) => html`<div class="stack tight kitchen-buy" key=${index}><div class="row between"><span class="strong">${row.label}</span><span class="strong">${num(row.qty)}</span></div>
            <span class="muted small">${row.state === 'open' ? 'Откройте рецепт и выберите продукт сами' : row.state === 'unknown' ? 'Есть ли это у вас, неизвестно' : 'По вашим записям, свободных нет'}</span>
            ${row.sources.map(source => html`<${Source} key=${source.item.id} row=${source} />`)}</div>`)}<//>`}</div></div>`
  }}<//>`
}

function Order({ row }) {
  const done = () => row.card ? act('/today/done', row.card, 'Приготовлено') : toast('План обновляется, попробуйте ещё раз.')
  return html`<article class="card kitchen-order"><${ItemRow} item=${row.item} note=${row.cookware} onClick=${() => go('/kitchen/' + row.item.id)}>
      <${Stepper} value=${row.qty} min=${1} max=${30} label=${'Порций: ' + row.item.ru} onChange=${qty => act('/today/goal', { type: 'dish', id: row.item.id, qty }, null)} />
      <${Button} kind="ghost" icon="x" title=${'Убрать из списка: ' + row.item.ru} onClick=${() => act('/today/goal/remove', { goal: row.goal }, 'Убрано из списка')} /><//>
    <div class="kitchen-order-foot"><${Badge} tone=${row.ready === row.qty ? 'leaf' : row.ready ? 'sun' : 'berry'} icon=${row.ready ? 'check' : 'basket'}>${row.ready === row.qty ? 'Всё есть' : row.ready ? `Хватит на ${row.ready} из ${row.qty}` : 'Пока не хватает'}<//>
      <span class="kitchen-slots">${row.use.map(part => html`<span class="kitchen-slot" key=${part.item.id} title=${`${part.item.ru}: ${part.qty}`}><${Art} item=${part.item} size=${26} /></span>`)}</span>
      <span class="muted small grow">${row.lack.length > 0 && (row.blocked || 'Не хватает: ' + row.lack.map(slot => slot.label.toLowerCase()).join(', '))}</span>
      ${row.ready > 0 && html`<${Button} small icon="check" onClick=${done}>Приготовлено<//>`}</div></article>`
}

// Рынок ---------------------------------------------------------------------------------------------------------

function Market() {
  const state = useApi('/kitchen/market')
  return html`<${Load} from=${state}>${data => {
    const place = key => data.sell.filter(row => row.place === key)
    return html`<${Section} title="Дневной рынок сегодня" note=${`Цены сменятся через ${left(data.next)}, в ${time(data.next)}`}
        aside=${html`<${Button} small icon="rocket-launch" href="#/market/crops">Куда лететь<//><${Button} small icon="cloud-arrow-down" onClick=${() => act('/kitchen/reports', {}, 'Цены других игроков загружены')}>Цены у других<//>`}>
      ${data.crops.length ? html`<div class="cols kitchen-crops" style="--min:270px">${data.crops.map(row => html`<${Crop} key=${row.item.id} row=${row} />`)}</div>` : html`<p class="muted">Какие культуры рынок покупает на этой неделе, неизвестно.</p>`}
      <div class="row wrap small muted">${data.reports ? `Чужие цены: сообщения игроков с Miracle Parade, ${ago(data.reports.at)}. Продать по ним можно только на той планете.` : 'Пока цена не введена, Петитка знает только границы: от половины до двойной обычной. Полную цену дают за урожай этой недели.'}<${Fact} id="farm.market-range" /><${Fact} id="farm.market-limit" /><${Fact} id="farm.fresh-harvest" /></div><//>
      <${Pile} title="Сдать на рынок" rows=${place('market')} card=${data.cards.market} />
      <${Pile} title="Продать Гленну" rows=${place('glenn')} card=${data.cards.glenn} />
      ${data.hold.length > 0 && html`<${Section} title="Лучше придержать"><div class="card">${data.hold.map(row => html`<${ItemRow} key=${row.id} item=${row.item} note=${row.why} />`)}</div><//>`}
      ${!data.sell.length && html`<${Empty} icon="hand-coins" title=${data.stocked ? 'Лишнего пока нет' : 'Пока неизвестно, что лежит в сумке'} action=${html`<${Button} icon="scan" href="#/import">Обновить сумку<//>`}>${data.stocked ? 'С запасом ничего не лежит. Когда запасы вырастут, здесь появится список на продажу.' : 'Сделайте снимок сумки, и здесь появится то, что можно продать.'}<//>`}`
  }}<//>`
}

function Crop({ row }) {
  const { item, price, report } = row
  const mood = price == null ? null : price > row.base ? ['leaf', 'trend-up', 'выше обычной'] : price < row.base ? ['berry', 'trend-down', 'ниже обычной'] : [null, 'equals', 'как обычно']
  return html`<article class="card kitchen-crop"><${ItemRow} item=${item} note=${row.have == null ? 'Сколько у вас, неизвестно' : `В сумке ${num(row.have)}, свободно ${num(row.free)}`} />
    <div class="row between"><span class="stack tight"><span class="strong">Цена у вас</span><span class="muted small">Обычно ${num(row.base)}</span></span>
      <${Stepper} value=${price} min=${row.min} max=${row.max} label=${'Цена сегодня: ' + item.ru} onChange=${value => act('/kitchen/price', { id: item.id, price: value }, null)} /></div>
    <div class="row between wrap kitchen-mood">${mood ? html`<${Badge} tone=${mood[0]} icon=${mood[1]}>${mood[2]}<//><${Button} small kind="ghost" onClick=${() => act('/kitchen/price', { id: item.id, price: null }, null)}>Не знаю цену<//>`
      : html`<span class="muted small">Бывает от ${num(row.min)} до ${num(row.max)}. Введите цену с прилавка.</span>`}</div>
    ${!row.sure && html`<span class="muted small">Эту культуру покупают не на всех планетах</span>`}
    ${report && html`<div class="kitchen-report"><span class="small">У других до <b>${num(report.price)}</b></span><button type="button" class="chip" title="Скопировать код планеты" onClick=${() => navigator.clipboard.writeText(report.code).then(() => toast('Код планеты скопирован'), () => toast('Не получилось скопировать: ' + report.code, { bad: true }))}>${report.code}<${Icon} name="copy" /></button></div>`}</article>`
}

function Pile({ title, rows, card }) {
  if (!rows.length) return null
  const total = rows.reduce((sum, row) => sum + row.sum, 0)
  return html`<${Section} title=${title} note=${`примерно ${count(total, 'монетка', 'монетки', 'монеток')}`} aside=${card && html`<${Button} kind="leaf" small icon="check-circle" onClick=${() => act('/today/done', card, 'Продано')}>Продано всё<//>`}>
    <div class="card kitchen-pile">${rows.map(row => html`<${SaleRow} key=${row.id + row.qty} row=${row} />`)}</div><//>`
}

function SaleRow({ row }) {
  const [qty, set] = useState(row.qty)
  return html`<${ItemRow} item=${row.item} note=${row.why}><span class="muted small nowrap">по ${num(row.each)}</span>
    <${Stepper} value=${qty} min=${1} max=${row.qty} label=${'Сколько продать: ' + row.item.ru} onChange=${set} /><span class="kitchen-sum strong">${num(row.each * qty)}</span>
    <${Button} small icon="coins" onClick=${() => act('/kitchen/sell', { id: row.id, qty }, 'Продано')}>Продано<//><//>`
}
