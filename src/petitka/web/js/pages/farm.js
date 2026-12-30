// Огород: грядки по дням, генератор схем и коллекция редких сортов.
import { html, useState, useApi, Load, act, go, cls, count, num, Icon, Button, Chip, Segments, Switch, Stepper, Badge, Why, Card, Section, Page,
  Empty, Art, Item, ItemRow, Fact, openSheet, closeSheet, confirm, Field as Labeled } from '../kit.js'

const TABS = [['beds', 'Грядки', 'grid-four'], ['plan', 'Схема посадки', 'magic-wand'], ['rare', 'Редкие сорта', 'crown-simple']]
const GOALS = [['plump', 'Наливной'], ['strange', 'Удивительный'], ['dreamcrown', 'Сказочный'], ['radiant', 'Сияющий'], ['regular', 'Обычный урожай']]
const MODES = [['collection', 'Коллекция'], ['profit', 'Прибыль'], ['recipes', 'Для рецептов'], ['easy', 'Меньше действий']]
const AGES = [['today', 'Сегодня'], ['yesterday', 'Вчера'], ['ripe', 'Уже спелое']]
const TOOLS = [['look', 'Подробнее', 'cursor-click'], ['water', 'Полить', 'drop'], ['plant', 'Посадить', 'plant'], ['feed', 'Удобрить', 'flask'], ['dig', 'Выкопать', 'shovel'], ['block', 'Занятая клетка', 'prohibit']]
const CROWNS = ['dreamcrown', 'radiant']
const QUALITY = 'item.20081'
const FEEDS = { 'item.20080': 'Больше штук с грядки. Для наливного и сказочного бесполезно', 'item.20081': 'Выше шанс лучшего сорта', 'item.20082': 'Растёт быстрее. Не для культур на один день' }
const plants = n => count(n, 'растение', 'растения', 'растений')
const days = n => count(n, 'день', 'дня', 'дней')

export default function Farm({ args }) {
  const [tab, ...rest] = TABS.some(([key]) => key === args[0]) ? args : ['beds']
  const View = { beds: Beds, plan: Lab, rare: Rare }[tab]
  return html`<${Page} title="Огород" note="Отметьте посадку и полив, рост посчитает Петитка."
    aside=${html`<${Segments} label="Раздел огорода" value=${tab} options=${TABS} onChange=${key => go('/farm/' + key)} />`}>
    <${View} key=${tab} args=${rest} /><//>`
}

// Поле --------------------------------------------------------------------------------------------------------

/** Сетка клеток. Мышью можно вести по нескольким клеткам, с клавиатуры ходить стрелками. onStroke получает номера клеток. */
function Plot({ rows, cols, size = 72, label, cell, onStroke, single }) {
  const [stroke, set] = useState(null), [focus, move] = useState(0)
  const at = event => {
    const node = document.elementFromPoint(event.clientX, event.clientY)?.closest('[data-cell]')
    return node && event.currentTarget.contains(node) ? Number(node.dataset.cell) : null
  }
  const start = event => {
    const index = at(event)
    if (index === null || event.button) return
    if (!single) event.currentTarget.setPointerCapture(event.pointerId)
    set([index])
  }
  const drag = event => {
    if (!stroke || single) return
    const index = at(event)
    if (index !== null && !stroke.includes(index)) set([...stroke, index])
  }
  const finish = () => { if (stroke) { onStroke(stroke); set(null) } }
  const keys = event => {
    const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -cols, ArrowDown: cols }[event.key]
    if (!step) return
    event.preventDefault()
    const next = focus + step
    if (next < 0 || next >= rows * cols || (Math.abs(step) === 1 && Math.floor(next / cols) !== Math.floor(focus / cols))) return
    move(next)
    event.currentTarget.querySelector(`[data-cell="${next}"]`)?.focus()
  }
  return html`<div class="farm-plot" role="group" aria-label=${label} style=${{ '--cols': cols, '--cell': size + 'px' }}
    onPointerDown=${start} onPointerMove=${drag} onPointerUp=${finish} onPointerCancel=${() => set(null)} onKeyDown=${keys}>
    ${Array.from({ length: rows * cols }, (_, index) => {
      const view = cell(index)
      return html`<button type="button" key=${index} data-cell=${index} tabindex=${index === focus ? 0 : -1} onFocus=${() => move(index)} aria-label=${view.label} title=${view.label}
        class=${cls('farm-cell', view.look, stroke?.includes(index) && 'touched')} onClick=${event => event.detail === 0 && onStroke([index])}>${view.body}</button>`
    })}</div>`
}

function bedCell(cell, scheme, index, cols) {
  const place = `Ряд ${Math.floor(index / cols) + 1}, место ${index % cols + 1}`, ghost = scheme?.ghosts[index], leaves = scheme?.leave.includes(index)
  if (!cell) return { look: ghost && 'ghost', label: `${place}: ${ghost ? 'по схеме ' + ghost.ru.toLowerCase() : 'пусто'}`, body: ghost && html`<${Art} item=${ghost} />` }
  if (!cell.crop) return { look: cell.part == null ? 'block' : 'part', label: `${place}: ${cell.lost ? 'растение, которого нет в справочнике' : cell.part == null ? 'занято' : 'занято сказочным растением'}`, body: cell.part != null && html`<${Icon} name="crown-simple" />` }
  const state = cell.ripe ? (cell.keep ? 'спелое, оставлено' : 'созрело') : `ещё ${days(cell.left)}, ${cell.dry ? 'не полито' : 'полито'}`
  return {
    look: [cell.ripe ? 'ripe' : 'young', !cell.ripe && cell.wet && 'wet', cell.keep && 'keep', cell.missed.length > 0 && 'weak'],
    label: `${place}: ${(cell.grade ? cell.item.ru : cell.name).toLowerCase()}, ${state}${leaves ? ', по схеме выкопать отсюда' : ''}`,
    body: html`<${Art} item=${cell.item} />
      ${!cell.ripe && html`<span class="farm-pips">${Array.from({ length: cell.need }, (_, step) => html`<i class=${step < cell.stage && 'on'}></i>`)}</span>`}
      ${(leaves || cell.keep) && html`<span class="farm-mark"><${Icon} name=${leaves ? 'shovel' : 'push-pin'} /></span>`}
      ${cell.dry && !leaves && html`<span class="farm-mark dry"><${Icon} name="drop-half" /></span>`}`,
  }
}

// Грядки --------------------------------------------------------------------------------------------------------

function Beds() {
  const state = useApi('/farm/state')
  const [edit, setEdit] = useState(null)
  return html`<${Load} from=${state}>${data => {
    if (!data.beds.length) return html`<${Card}><${Empty} icon="farm" title="Грядок пока нет" action=${html`<div class="row wrap">
      <${Button} kind="main" icon="plus" onClick=${() => bedSheet()}>Добавить грядку<//><${Button} icon="magic-wand" onClick=${() => go('/farm/plan')}>Подобрать схему<//></div>`}>
      Задайте размер, как в игре, и отметьте, что где растёт. Дальше Петитка сама напомнит про полив и сбор.<//><//>`
    const urgent = bed => bed.ripe ? 'harvest' : bed.dry ? 'water' : bed.scheme?.ready ? 'sow' : null
    const first = data.beds.find(urgent)
    return html`<div class="farm-summary row wrap">
        <${Badge} icon="plant">${plants(data.plots)}<//><${Fact} id="farm.plot-limit" short />
        <button type="button" class="farm-level" onClick=${() => levelSheet(data)}><${Icon} name="star" />${data.level == null ? 'Уровень фермерства не указан' : `Фермерство: ${data.level} уровень`}<${Icon} name="pencil-simple" /></button>
        ${data.next_level && html`<span class="small muted grow">До ${data.next_level.level} уровня: ${data.next_level.goal.toLowerCase()}</span>`}
        <div class="farm-add"><${Button} small icon="plus" onClick=${() => bedSheet()}>Грядка<//></div></div>
      <div class="farm-beds">${data.beds.map(bed => html`<${Bed} key=${bed.id} bed=${bed} data=${data} main=${bed === first ? urgent(bed) : null}
        edit=${edit?.bed === bed.id ? edit : null} setEdit=${next => setEdit(next && { bed: bed.id, ...next })} />`)}</div>
      <div class="row wrap small muted farm-help"><${Icon} name="info" /><span>Нажмите на клетку, чтобы увидеть подробности. Крупные и необычные растения отмечаются при сборе.</span></div>`
  }}<//>`
}

function status(bed) {
  const parts = []
  if (bed.ripe) parts.push(`созрело ${bed.ripe}`)
  if (bed.dry) parts.push(`не полито ${bed.dry}`)
  if (!bed.ripe && !bed.dry && bed.next) parts.push(`полито, урожай через ${days(bed.next)}`)
  if (bed.kept && !parts.length) parts.push(`оставлено ${bed.kept}`)
  return parts.join(', ') || (bed.scheme?.ready ? 'ждёт посадки по схеме' : bed.plants ? 'всё в порядке' : 'пустая грядка')
}

function Bed({ bed, data, main, edit, setEdit }) {
  const [past, setPast] = useState([]) // правки кистью, отменяются по одной с последней
  const tool = edit?.tool || 'look'
  const stroke = cells => {
    if (tool === 'look') return openSheet(`${bed.name}: клетка`, () => html`<${CellCard} bed=${bed.id} index=${cells[0]} />`)
    if (tool === 'plant' && !edit.crop) return
    act('/farm/paint', { bed: bed.id, tool, cells, crop: edit.crop, age: edit.age || 'today', item: edit.item || QUALITY }, null)
      .then(answer => answer && setPast(old => [...old, answer.change_id]))
  }
  const undo = () => { act('/today/undo', { change_id: past.at(-1) }, null); setPast(past.slice(0, -1)) }
  const kind = name => main === name ? 'main' : 'soft'
  return html`<article class=${cls('card', bed.cols > 7 && 'farm-wide')}>
    <div class="card-head"><div class="grow"><h2>${bed.name}</h2><span class="small muted">${status(bed)}</span></div>
      <div class="farm-bed-tools">${!bed.scheme && html`<${Button} kind="ghost" small icon="magic-wand" onClick=${() => go(`/farm/plan/plump/auto/${bed.id}`)}>Схема<//>`}
      <${Button} kind=${edit ? 'soft' : 'ghost'} small icon=${edit ? 'check' : 'paint-brush'} onClick=${() => { setPast([]); setEdit(edit ? null : { tool: bed.plants ? 'water' : 'plant' }) }}>${edit ? 'Готово' : 'По клеткам'}<//>
      <${Button} kind="ghost" small icon="pencil-simple" title=${'Изменить грядку: ' + bed.name} onClick=${() => bedSheet(bed)} /></div></div>
    <${Plot} rows=${bed.rows} cols=${bed.cols} label=${bed.name} single=${tool === 'look'} onStroke=${stroke}
      cell=${index => bedCell(bed.cells[index], bed.scheme, index, bed.cols)} />
    ${(bed.ripe > 0 || bed.dry > 0 || bed.scheme?.ready) && html`<div class="row wrap">
      ${bed.ripe > 0 && html`<${Button} kind=${kind('harvest')} icon="basket" onClick=${() => harvestSheet(bed.id)}>Собрать готовое<//>`}
      ${bed.dry > 0 && html`<${Button} kind=${kind('water')} icon="drop" onClick=${() => act('/farm/water', { bed: bed.id }, 'Полито')}>Полить всё<//>`}
      ${bed.scheme?.ready && html`<${Button} kind=${kind('sow')} icon=${bed.scheme.sows ? 'plant' : 'shovel'} onClick=${() => act('/farm/sow', { bed: bed.id }, 'Отмечено по схеме')}>${bed.scheme.sows ? 'Посадить по схеме' : 'Пересадить по схеме'}<//>`}
    </div>`}
    ${edit && html`<${Brushes} edit=${edit} setEdit=${setEdit} crops=${data.crops} fertilizers=${data.fertilizers} undo=${past.length > 0 && undo} />`}
    ${bed.pair && !CROWNS.includes(bed.scheme?.goal) && html`<div class="farm-tip"><${Icon} name="crown-simple" size="22px" /><span class="grow">${pairText(bed.pair)}</span>
      ${bed.pair.open && html`<${Button} small onClick=${() => go(`/farm/plan/dreamcrown/${bed.pair.crop}/${bed.id}`)}>Схема<//>`}</div>`}
    ${bed.scheme && html`<div class="row small"><${Icon} name="magic-wand" /><span class="grow muted">${[bed.scheme.title, bed.scheme.wait || bed.scheme.todo].filter(Boolean).join('. ')}</span>
      <${Button} kind="ghost" small icon="x" title="Убрать схему" onClick=${() => act('/farm/scheme/remove', { bed: bed.id }, 'Схема убрана')} /></div>`}</article>`
}

const pairText = ({ name, state, lacks, open }) => state === 'half' ? `Один родитель сказочного сорта (${name}) уже вырос. Нужен ещё ${lacks}.`
  : `Наливной и удивительный (${name}) ${state === 'here' ? 'стоят спелыми' : 'созрели на разных грядках'}. ${open ? 'Можно растить сказочный.' : 'Пара пригодится на 6 уровне фермерства.'}`

const CropStrip = ({ crops, value, onPick, auto }) => html`<div class="farm-strip" role="group" aria-label="Культура">
  ${auto && html`<button type="button" class=${cls('farm-crop', !value && 'on')} aria-pressed=${!value} title="Подобрать культуру" onClick=${() => onPick(null)}><${Icon} name="magic-wand" size="24px" /><span>Любая</span></button>`}
  ${crops.map(crop => html`<button type="button" key=${crop.key} class=${cls('farm-crop', value === crop.key && 'on')} aria-pressed=${value === crop.key}
    title=${`${crop.item.ru}. Семян: ${crop.seeds ?? 'неизвестно'}`} onClick=${() => onPick(crop.key)}><${Art} item=${crop.item} size=${34} /><span>${crop.item.ru}</span>
    ${crop.seeds > 0 && html`<b>${crop.seeds}</b>`}</button>`)}</div>`

function Brushes({ edit, setEdit, crops, fertilizers, undo }) {
  return html`<div class="farm-brushes"><div class="row wrap" role="group" aria-label="Что сделать с клеткой">${TOOLS.map(([key, text, icon]) => html`<${Chip} key=${key} on=${edit.tool === key} icon=${icon} onClick=${() => setEdit({ ...edit, tool: key })}>${text}<//>`)}
      <${Button} kind="ghost" small icon="arrow-counter-clockwise" disabled=${!undo} onClick=${undo}>Отменить<//></div>
    ${edit.tool === 'plant' && html`<${CropStrip} crops=${crops} value=${edit.crop} onPick=${crop => setEdit({ ...edit, crop })} />
      <div class="row wrap small"><span>Когда посажено:</span><${Segments} label="Когда посажено" value=${edit.age || 'today'} options=${AGES} onChange=${age => setEdit({ ...edit, age })} /></div>`}
    ${edit.tool === 'feed' && html`<div class="row wrap" role="group" aria-label="Удобрение">${fertilizers.map(item => html`<${Chip} key=${item.id} on=${(edit.item || QUALITY) === item.id} title=${FEEDS[item.id]} onClick=${() => setEdit({ ...edit, item: item.id })}>
        ${item.ru.replace(/^Удобрение /, '')}${item.have != null && ` × ${item.have}`}<//>`)}</div>`}
    <span class="small muted">${edit.tool === 'feed' ? `${FEEDS[edit.item || QUALITY]}. ` : ''}${edit.tool === 'plant' && !edit.crop ? 'Выберите культуру, затем нажмите на клетки.' : edit.tool === 'look' ? 'Нажмите на клетку, чтобы узнать о растении.' : 'Нажимайте на клетки или ведите по ним мышью.'}</span></div>`
}

function CellCard({ bed: id, index }) {
  const state = useApi('/farm/state')
  const [crop, setCrop] = useState(null), [when, setWhen] = useState('today')
  return html`<${Load} from=${state}>${data => {
    const bed = data.beds.find(row => row.id === id), cell = bed?.cells[index]
    const paint = (tool, more, text = 'Готово') => act('/farm/paint', { bed: id, tool, cells: [index], ...more }, text)
    if (!bed) return html`<${Empty} title="Этой грядки уже нет" />`
    if (cell && !cell.crop) return html`<${Empty} icon=${cell.part == null ? 'prohibit' : 'crown-simple'} title=${cell.part == null ? 'Клетка занята' : 'Здесь сказочное растение'}
      action=${cell.part == null && html`<${Button} onClick=${() => paint('block')}>Освободить<//>`}>${cell.lost ? 'Этой культуры нет в новом справочнике. Отметка сохранится и вернётся вместе с ней.' : cell.part == null ? 'Схемы её обходят.' : 'Оно занимает четыре клетки.'}<//>`
    if (!cell) return html`<h3>Что здесь растёт</h3><${CropStrip} crops=${data.crops} value=${crop} onPick=${setCrop} />
      <${Labeled} label="Когда посажено"><${Segments} label="Когда посажено" value=${when} options=${AGES} onChange=${setWhen} /><//>
      <div class="row wrap"><${Button} kind="main" icon="plant" disabled=${!crop} onClick=${() => paint('plant', { crop, age: when }, 'Посажено')}>Посадить<//>
        <${Button} kind="ghost" icon="prohibit" onClick=${() => paint('block')}>Клетка занята<//></div>`
    const grades = data.crops.find(row => row.key === cell.crop).grades.filter(row => row.grade !== 'radiant')
    return html`<div class="row top" style="gap:16px"><span class=${'item-dot q' + (cell.item.rarity || 1)} style="width:84px;height:84px;--s:62px;border-radius:18px"><${Art} item=${cell.item} /></span>
        <div class="stack tight grow"><h2 style="font-size:19px">${cell.grade ? cell.item.ru : cell.name}</h2>
          <span>${cell.ripe ? 'Созрело, можно собирать' : `Созреет через ${days(cell.left)}`}</span>
          <span class="small muted">Сбор ${cell.cut + 1} из ${cell.harvests}${cell.feed ? `. ${cell.feed.ru}` : ''}</span></div></div>
      ${cell.missed.length > 0 && html`<div class="farm-tip"><${Icon} name="drop-half" size="22px" /><span>Полив не отмечен: ${count(cell.missed.length, 'день', 'дня', 'дней')}. Если дождя и снега не было, урожай может выйти невзрачным.</span></div>`}
      ${cell.ripe ? html`<div class="stack"><h3>Каким выросло</h3><div class="tiles" style="--tile:86px">${grades.map(({ grade, item }) => html`<${Item} key=${grade} item=${item} picked=${cell.grade === grade}
          onClick=${() => paint('keep', { grade, keep: cell.keep || grade !== 'regular' && grade !== 'stunted' }, 'Отмечено')} />`)}</div></div>
        <${Switch} on=${cell.keep} onChange=${keep => paint('keep', { keep }, null)}>Оставить на грядке<//>
        <p class="small muted">Спелое не портится. Наливной и удивительный одной культуры нужны для сказочного. <${Fact} id="farm.ripe-stays" /></p>
        <div class="row wrap"><${Button} kind="main" icon="basket" onClick=${() => { closeSheet(); harvestSheet(id, [index]) }}>Собрать<//><${Button} kind="ghost" icon="hourglass-medium" onClick=${() => paint('wait')}>Ещё не созрело<//>
          <${Button} kind="ghost" icon="shovel" onClick=${() => { closeSheet(); paint('dig', {}, 'Убрано') }}>Выкопать<//></div>`
      : html`<div class="row wrap">${cell.dry ? html`<${Button} kind="main" icon="drop" onClick=${() => paint('water', {}, 'Полито')}>Полить<//>` : html`<${Badge} tone="water" icon="drop">Сегодня полито<//>`}
          <${Button} kind="ghost" icon="check" onClick=${() => paint('ripe')}>Уже созрело<//><${Button} kind="ghost" icon="shovel" onClick=${() => { closeSheet(); paint('dig', {}, 'Убрано') }}>Выкопать<//></div>
        <div class="stack"><h3>Удобрить</h3>${data.fertilizers.map(item => html`<${ItemRow} key=${item.id} item=${item} note=${FEEDS[item.id]}>
          <${Button} small disabled=${cell.feed?.id === item.id} onClick=${() => paint('feed', { item: item.id }, 'Удобрено и полито')}>${cell.feed?.id === item.id ? 'Уже в земле' : 'Внести'}<//><//>`)}
          <p class="small muted">Удобрение вносят вместе с водой, на грядке действует одно. <${Fact} id="farm.fertilizers" /></p></div>
        <${Odds} odds=${cell.odds} />${cell.regrown && html`<p class="small muted">Через сколько дней растение даёт следующий урожай, в источниках не сказано. Если созреет раньше, нажмите «Уже созрело», и Петитка запомнит срок.</p>`}`}`
  }}<//>`
}

const Odds = ({ odds }) => html`<div class="stack tight small"><h3>Чего ждать, если поливать дальше</h3><span>Обычный ${odds.regular}%, невзрачный ${odds.stunted}%${odds.rare ? `, наливной или удивительный ${odds.rare}%` : ''}</span>${odds.top > 0 && html`<span class="muted">Ещё ${odds.top}% достаются сказочному, если рядом стоит нужная пара.</span>`}<${Fact} id="farm.odds" /></div>`

// Сбор урожая ------------------------------------------------------------------------------------------------------

const harvestSheet = (bed, cells) => openSheet('Сбор урожая', close => html`<${Harvest} id=${bed} only=${cells} close=${close} />`, { wide: true })

function Harvest({ id, only, close }) {
  const state = useApi('/farm/state')
  const [marks, setMarks] = useState({}), [brush, setBrush] = useState('plump'), [stay, setStay] = useState(null), [counts, setCounts] = useState({})
  return html`<${Load} from=${state}>${data => {
    const bed = data.beds.find(row => row.id === id)
    const ripe = bed ? bed.cells.map((cell, index) => index).filter(index => bed.cells[index]?.ripe && (only ? only.includes(index) : !bed.cells[index].keep)) : []
    if (!ripe.length) return html`<${Empty} icon="basket" title="Спелого сейчас нет">Созревшее появится здесь само.<//>`
    const level = data.level ?? 12
    const gradesOf = index => data.crops.find(row => row.key === bed.cells[index].crop).grades
    const itemOf = index => {
      const value = marks[index] || bed.cells[index].grade || bed.cells[index].likely
      return gradesOf(index).find(row => row.item.id === value || row.grade === value)
    }
    const keeping = stay ?? level >= 5
    const kept = ripe.filter(index => keeping && ['plump', 'strange'].includes(itemOf(index).grade))
    const taken = {}
    ripe.filter(index => !kept.includes(index)).forEach(index => { const { item } = itemOf(index); (taken[item.id] ||= { item, least: 0 }).least++ })
    const choices = Object.entries(data.grades).filter(([key]) => key !== 'regular' && (key !== 'dreamcrown' || level >= 6) && (key !== 'radiant' || level >= 12))
    const tap = ([index]) => ripe.includes(index) && setMarks(old => ({ ...old, [index]: itemOf(index).grade === brush ? 'regular' : brush }))
    const radiant = ripe.filter(index => itemOf(index).grade === 'radiant')
    const anyRare = ripe.some(index => ['plump', 'strange'].includes(itemOf(index).grade))
    const save = () => act('/farm/harvest', { bed: id, marks: Object.fromEntries(ripe.map(index => [index, itemOf(index).item.id])), keep: kept, cells: ripe,
      counts: Object.fromEntries(Object.entries(taken).map(([item, row]) => [item, counts[item] ?? row.least])) }, 'Урожай в сумке').then(answer => answer && close())
    return html`<p>Всё обычное? Сразу нажмите «Собрать». Если есть необычные растения, выберите сорт и нажмите на их клетки.</p>
      <div class="row wrap" role="group" aria-label="Каким сортом отмечать">${choices.map(([key, text]) => html`<${Chip} key=${key} on=${brush === key} onClick=${() => setBrush(key)}>${text}<//>`)}</div>
      <${Plot} rows=${bed.rows} cols=${bed.cols} size=${66} label="Спелые растения" single onStroke=${tap} cell=${index => {
        if (!ripe.includes(index)) return { look: 'faint', label: 'Не собираем' }
        const { item, grade } = itemOf(index)
        return { look: ['ripe', grade !== 'regular' && 'rare-' + grade, kept.includes(index) && 'keep'], label: `${item.ru}: ${data.grades[grade].toLowerCase()}`,
          body: html`<${Art} item=${item} />${kept.includes(index) && html`<span class="farm-mark"><${Icon} name="push-pin" /></span>`}` }
      }} />
      ${radiant.map(index => html`<div class="stack" key=${index}><h3>Какая раскраска</h3><div class="tiles" style="--tile:92px">${gradesOf(index).filter(row => row.grade === 'radiant').map(({ item }) =>
        html`<${Item} key=${item.id} item=${item} picked=${itemOf(index).item.id === item.id} onClick=${() => setMarks({ ...marks, [index]: item.id })} />`)}</div></div>`)}
      ${anyRare && html`<div class="stack tight"><${Switch} on=${keeping} onChange=${setStay}>Наливные и удивительные оставить на грядке<//><span class="small muted">Спелая пара одной культуры нужна для сказочного урожая. Сорванный плод родителем не станет.</span>
        ${/удивит|налив/.test(data.next_level?.goal || '') && html`<span class="small">Но для ${data.next_level.level} уровня их нужно именно собрать: ${data.next_level.goal.toLowerCase()}.</span>`}</div>`}
      ${Object.keys(taken).length > 0 && html`<div class="stack"><h3>В сумку</h3>${Object.values(taken).map(({ item, least }) => html`<${ItemRow} key=${item.id} item=${item} note="С грядки бывает от 1 до 3 штук. Поправьте, если вышло больше">
        <${Stepper} value=${counts[item.id] ?? least} onChange=${qty => setCounts({ ...counts, [item.id]: qty })} label=${'Собрано: ' + item.ru} /><//>`)}</div>`}
      <div><${Button} kind="main" icon="basket" onClick=${save}>${Object.keys(taken).length ? 'Собрать' : 'Отметить и оставить'}<//></div>`
  }}<//>`
}

// Окна грядки и уровня ------------------------------------------------------------------------------------------------

function bedSheet(bed) {
  openSheet(bed ? 'Изменить грядку' : 'Новая грядка', close => html`<${BedForm} bed=${bed} close=${close} />`)
}

function BedForm({ bed, close }) {
  const [name, setName] = useState(bed?.name || ''), [rows, setRows] = useState(bed?.rows || 4), [cols, setCols] = useState(bed?.cols || 6)
  const save = () => act('/farm/bed', { bed: bed?.id, name, rows, cols }, bed ? 'Сохранено' : 'Грядка добавлена').then(answer => answer && close())
  return html`<${Labeled} label="Название"><input class="input" value=${name} maxlength="40" placeholder="Например, у дома" onInput=${event => setName(event.target.value)} /><//>
    <div class="row wrap" style="gap:24px"><${Labeled} label="Рядов"><${Stepper} value=${rows} min=${1} max=${16} onChange=${setRows} label="Рядов" /><//>
      <${Labeled} label="Мест в ряду"><${Stepper} value=${cols} min=${1} max=${16} onChange=${setCols} label="Мест в ряду" /><//></div>
    <div class="farm-preview" aria-hidden="true" style=${{ '--cols': cols }}>${Array.from({ length: rows * cols }, () => html`<i></i>`)}</div>
    <p class="small muted">Камни и дорожки отметите на самой грядке инструментом «Занятая клетка».</p>
    <div class="row wrap"><${Button} kind="main" icon="check" onClick=${save}>${bed ? 'Сохранить' : 'Добавить'}<//>
      ${bed && html`<${Button} kind="danger" icon="trash" onClick=${() => confirm('Убрать грядку', 'Отметки о растениях исчезнут вместе с ней. Урожай в сумке останется.', 'Убрать',
        () => { closeSheet(); act('/farm/bed/remove', { bed: bed.id }, 'Грядка убрана') })}>Убрать<//>`}</div>`
}

const levelSheet = data => openSheet('Уровень фермерства', close => html`<p>Посмотрите уровень в игре, в GreenNote. От него зависят редкие сорта и удобрения.</p>
  <${LevelForm} level=${data.level} close=${close} /><p class="small muted">Наливной и удивительный открываются с 1 уровня, сказочный с 6, сияющий с 12. <${Fact} id="farm.levels" /></p>`, { center: true })

function LevelForm({ level, close }) {
  const [value, set] = useState(level)
  return html`<div class="row wrap"><${Stepper} value=${value} max=${12} onChange=${set} label="Уровень фермерства" />
    <${Button} kind="main" icon="check" disabled=${value == null} onClick=${() => act('/farm/level', { level: value }, 'Сохранено').then(close)}>Сохранить<//></div>`
}

// Генератор схем ----------------------------------------------------------------------------------------------------------

function Lab({ args }) {
  const state = useApi('/farm/state')
  return html`<${Load} from=${state}>${data => html`<${LabForm} key=${args.join('/')} data=${data} args=${args} />`}<//>`
}

function LabForm({ data, args: [goal, crop, bed] }) {
  const known = data.beds.find(row => row.id === bed)
  const [want, set] = useState({ goal: GOALS.some(([key]) => key === goal) ? goal : 'plump', crop: data.crops.some(row => row.key === crop) ? crop : null, bed: known?.id || null,
    mode: 'collection', rows: 4, cols: 6, seeds: null, blocked: [], stay: null, variant: null })
  const change = fields => set(old => ({ ...old, ...fields }))
  const plan = { goal: want.goal, mode: want.mode, crop: want.crop || '', seeds: want.seeds || '', variant: want.goal === 'radiant' && want.variant || '',
    ...want.bed ? { bed: want.bed, stay: want.stay == null ? '' : want.stay ? '1' : '0' } : { rows: want.rows, cols: want.cols, blocked: want.blocked.join(',') } }
  const answer = useApi('/farm/layout?' + new URLSearchParams(plan))
  const place = data.beds.find(row => row.id === want.bed)
  const art = grade => (data.crops.find(row => row.key === (want.crop || answer.data?.crop.key)) || data.crops[0]).grades.find(row => row.grade === grade).item
  const resize = fields => change({ ...fields, blocked: [] })
  const block = ([index]) => !want.bed && change({ blocked: want.blocked.includes(index) ? want.blocked.filter(cell => cell !== index) : [...want.blocked, index] })
  return html`<div class="farm-lab"><aside class="card">
      <div class="stack"><h3>Что вырастить</h3><div class="farm-goals">${GOALS.map(([key, text]) => html`<button type="button" key=${key} class=${cls('farm-goal', want.goal === key && 'on')} aria-pressed=${want.goal === key} onClick=${() => change({ goal: key })}>
        <${Art} item=${art(key)} size=${38} /><span>${text}</span></button>`)}</div></div>
      <div class="stack"><h3>Культура</h3><${CropStrip} crops=${data.crops} value=${want.crop} auto onPick=${key => change({ crop: key, variant: null })} /></div>
      <div class="stack"><h3>Что важнее</h3><div class="row wrap" style="gap:6px">${MODES.map(([key, text]) => html`<${Chip} key=${key} on=${want.mode === key} onClick=${() => change({ mode: key })}>${text}<//>`)}</div></div>
      <div class="stack"><h3>Где</h3><div class="row wrap" style="gap:6px"><${Chip} on=${!want.bed} icon="plus" onClick=${() => change({ bed: null, stay: null })}>Новая<//>${data.beds.map(row => html`<${Chip} key=${row.id} on=${want.bed === row.id} onClick=${() => change({ bed: row.id, stay: null })}>${row.name}<//>`)}</div>
        ${place ? place.plants > 0 && html`<${Switch} on=${want.stay ?? answer.data?.stay ?? true} onChange=${stay => change({ stay })}>Оставить всё, что растёт<//>`
          : html`<div class="row wrap"><${Stepper} value=${want.rows} min=${1} max=${16} onChange=${rows => resize({ rows })} label="Рядов" /><span class="muted">на</span><${Stepper} value=${want.cols} min=${1} max=${16} onChange=${cols => resize({ cols })} label="Мест в ряду" /></div>`}</div>
      <div class="stack"><h3>Сколько сажать</h3><div class="row wrap"><${Chip} on=${!want.seeds} onClick=${() => change({ seeds: null })}>Сколько нужно<//><${Stepper} value=${want.seeds} min=${1} max=${90} onChange=${seeds => change({ seeds })} label="Сколько семян" /></div></div>
      <div class="row between wrap"><h3>Уровень фермерства</h3><${Stepper} value=${data.level} max=${12} onChange=${level => act('/farm/level', { level }, null)} label="Уровень фермерства" /></div></aside>
    <div class="stack loose"><${Load} from=${answer}>${result => html`<${Result} result=${result} want=${want} plan=${plan} place=${place} onBlock=${block} onVariant=${variant => change({ variant })} />`}<//></div></div>`
}

function Result({ result, want, plan, place, onBlock, onVariant }) {
  const { steps, locked, crop } = result
  return html`<div class="row wrap farm-pick"><span class="item-dot"><${Art} item=${crop.item} /></span><div class="grow"><h2>${result.goal_name}: ${crop.item.ru.toLowerCase()}</h2><span class="small muted">${result.crop_why}</span></div></div>
    ${locked && html`<div class="card tone-sun"><div class="card-head"><${Icon} name="lock-simple" size="22px" /><h3>${result.goal_name} сорт откроется на ${locked.need} уровне, сейчас ${locked.have}</h3></div>
      <ul class="farm-path">${locked.path.map(row => html`<li key=${row.level}><b>${row.level} уровень</b><span>${row.goal}</span></li>`)}</ul><p class="small">Ниже то, что полезно сделать уже сейчас.</p></div>`}
    ${result.level == null && html`<div class="farm-tip"><${Icon} name="info" size="22px" /><span>Уровень фермерства не указан, поэтому схема показана без учёта ограничений.</span></div>`}
    ${result.variants.length > 0 && html`<div class="card"><h3>Какая раскраска нужна</h3><div class="tiles" style="--tile:104px">${result.variants.map(row => html`<${Item} key=${row.item.id} item=${row.item} picked=${want.variant === row.item.id} mark=${row.have && 'check'} onClick=${() => onVariant(row.item.id)} />`)}</div></div>`}
    ${!steps.length && html`<${Card}><${Empty} icon="farm" title="Сажать некуда">${result.full}<//><//>`}
    ${steps.map((step, index) => html`<${Step} key=${index} step=${step} index=${index} total=${steps.length} plan=${plan} place=${place} onBlock=${onBlock} />`)}`
}

const ROLE_ICON = { plump: 'arrow-up', strange: 'star-four', new: 'plant', color: 'palette', stay: 'push-pin' }

function Step({ step, index, total, plan, place, onBlock }) {
  const items = Object.fromEntries(step.legend.map(row => [row.role + row.item.id, row.item]))
  const itemOf = spot => step.legend.find(row => row.role === spot.role && (spot.flower ? row.item.id === spot.flower : row.crop === spot.crop && (spot.role !== 'stay' || row.grade === spot.grade)))?.item || Object.values(items)[0]
  const cost = step.seeds.reduce((sum, row) => sum + (row.cost || 0), 0)
  const save = () => act('/farm/scheme', { query: plan, step: index }, 'Схема сохранена').then(answer => answer && go('/farm'))
  return html`<article class="card"><div class="card-head"><div class="grow">${total > 1 && html`<span class="small muted">Шаг ${index + 1} из ${total}</span>`}<h2>${step.title}</h2></div>
      ${step.locked ? html`<${Badge} tone="sun" icon="lock-simple">Позже<//>` : step.later && html`<${Badge} icon="clock">После первого шага<//>`}</div>
    ${step.locked && html`<p>${step.locked}</p>`}
    <div class="farm-scheme"><${Plot} rows=${step.rows} cols=${step.cols} size=${step.cols > 9 ? 40 : 54} label="Схема посадки" single onStroke=${onBlock} cell=${cell => {
        const spot = step.cells[cell]
        if (!spot) return { look: 'plain', label: 'Свободно' + (place ? '' : '. Нажмите, если клетка занята') }
        if (spot.role === 'block') return { look: 'block', label: 'Занято' + (place ? '' : '. Нажмите, чтобы освободить') }
        const row = step.legend.find(entry => entry.role === spot.role), item = itemOf(spot)
        return { look: ['set', spot.role], label: `${item.ru}: ${row.text}`, body: html`<${Art} item=${item} />${ROLE_ICON[spot.role] && html`<span class="farm-mark"><${Icon} name=${ROLE_ICON[spot.role]} /></span>`}` }
      }} />
      <div class="stack farm-legend">${step.legend.map(row => html`<div class="row" key=${row.role + row.item.id}><span class=${cls('farm-swatch', row.role)}><${Art} item=${row.item} size=${26} />${ROLE_ICON[row.role] && html`<span class="farm-mark"><${Icon} name=${ROLE_ICON[row.role]} /></span>`}</span>
        <span class="grow small"><b>${row.item.ru}</b> × ${row.count}<br /><span class="muted">${row.text}</span></span></div>`)}
        ${!place && html`<span class="small muted">Нажмите на клетку, если там камень или дорожка.</span>`}</div></div>
    ${step.plants > 0 && html`<dl class="farm-numbers">
      <div><dt>Полив</dt><dd>${count(step.waterings, 'раз', 'раза', 'раз')}</dd><span>${step.waterings > 1 ? 'по разу в день до сбора' : 'в день посадки'}</span></div>
      <div><dt>До урожая</dt><dd>${days(step.days)}</dd><span>${step.harvests > 1 ? `одна посадка даёт ${count(step.harvests, 'сбор', 'сбора', 'сборов')}` : 'один сбор, потом новые семена'}</span></div>
      ${step.harvest && html`<div><dt>Урожай</dt><dd>${step.harvest[0]}–${step.harvest[1]}</dd><span>${step.harvests > 1 ? 'за все сборы' : 'за сбор'}, около ${num(step.money)} монеток</span></div>`}
      ${step.chance.map(row => html`<div key=${row.grade} class="wide"><dt>${row.name}: хотя бы один за сбор</dt><dd>${row.any[0]}–${row.any[1]}%</dd><span>${plants(row.plants)}, у каждого ${row.equal ? '' : 'в среднем '}${row.each[0]}%, а ${row.with} ${row.each[1]}%</span></div>`)}</dl>`}
    ${step.limit && html`<div class="farm-tip"><${Icon} name="info" size="22px" /><span class="grow">${step.limit}</span><${Fact} id="farm.plot-limit" short /></div>`}
    ${step.seeds.length > 0 && html`<div class="stack"><h3>Семена</h3>${step.seeds.map(row => html`<${ItemRow} key=${row.item.id} item=${row.item} qty=${row.qty} note=${seedNote(row)}>
        ${row.buy > 0 && row.cost != null ? html`<${Badge} tone="sun" icon="coins">${num(row.cost)}<//>` : row.buy === 0 && html`<${Badge} tone="leaf" icon="check">Хватает<//>`}<//>`)}
      ${cost > 0 && step.seeds.length > 1 && html`<div class="row between"><span class="muted">Докупить семян</span><b>${num(cost)} монеток</b></div>`}</div>`}
    ${step.fertilizer && html`<${ItemRow} item=${step.fertilizer} qty=${step.fertilizer.need} note=${`${step.fertilizer.have == null ? 'Сколько есть, неизвестно' : `В сумке: ${step.fertilizer.have}`}. Вносят вместе с водой, один раз за урожай`} />`}
    <div class="stack"><h3>Почему так</h3><${Why} items=${step.note ? [...step.why, step.note] : step.why} /><div class="row wrap small muted"><span>Правила и источники:</span>${step.facts.map(id => html`<${Fact} key=${id} id=${id} short />`)}</div></div>
    ${step.later && !step.locked && html`<p class="small muted">Когда закончите прошлый шаг, на грядке появится подсказка с этой схемой.</p>`}
    ${step.plants > 0 && !step.later && !step.locked && html`<div class="row wrap"><${Button} kind=${index === 0 ? 'main' : 'soft'} icon="check" onClick=${save}>${place ? `Сохранить на грядке «${place.name}»` : 'Сохранить как новую грядку'}<//></div>`}</article>`
}

function seedNote(row) {
  if (row.have != null && row.buy === 0) return `В сумке: ${row.have}`
  const have = row.have == null ? 'Сколько есть, неизвестно' : `В сумке: ${row.have}`
  if (row.price == null) return `${have}. Где взять: ${(row.where || 'неизвестно').toLowerCase()}`
  return `${have}. Докупить ${row.buy} у Гленна по ${row.price}${row.days > 1 ? `, это ${days(row.days)}: продаёт по ${row.limit} в день` : ''}`
}

// Редкие сорта --------------------------------------------------------------------------------------------------------------

const ORDER = GOALS.map(([key]) => key)

function Rare() {
  const state = useApi('/farm/rare')
  return html`<${Load} from=${state}>${data => html`
    ${data.aim ? html`<article class="card farm-aim"><span class=${'item-dot q' + (data.aim.item.rarity || 1)} style="width:76px;height:76px;--s:58px;border-radius:18px"><${Art} item=${data.aim.item} /></span>
        <div class="grow stack tight"><span class="small muted">Следующая цель</span><h2>${data.aim.item.ru}</h2><span>${data.aim.why}</span></div>
        <${Button} kind="main" icon="magic-wand" onClick=${() => go(['/farm/plan', data.aim.goal, data.aim.crop, data.aim.bed].filter(Boolean).join('/'))}>Показать схему<//></article>`
      : html`<${Card}><${Empty} icon="trophy" title="Доступные сорта собраны">Следующие откроются с новым уровнем фермерства.<//><//>`}
    <${Section} title="Коллекция" note=${`${data.known ? `Собрано ${data.found} из ${data.total}` : 'Пока ничего не отмечено'}. Слева направо: наливной, удивительный, сказочный и четыре сияющих. Название видно при наведении. Нажмите, чтобы отметить или защитить.`}>
      <div class="farm-rare">${data.rows.map(row => html`<article class="card" key=${row.key}><div class="row"><${Art} item=${row.item} size=${30} /><h3 class="grow">${row.item.ru}</h3>${row.grades.some(entry => entry.known || entry.have) && html`<span class="small muted">${row.grades.filter(entry => entry.have).length} из ${row.grades.length}</span>`}</div>
          <div class="farm-rare-row">${[...row.grades].sort((a, b) => ORDER.indexOf(a.grade) - ORDER.indexOf(b.grade)).map(entry => html`<${Item} key=${entry.item.id} item=${entry.item} name=${false} off=${!entry.have} qty=${entry.qty > 0 ? entry.qty : undefined}
            mark=${entry.locked ? 'lock-simple' : entry.have && 'check'} onClick=${() => rareSheet(entry.item.id)} />`)}</div></article>`)}</div><//>`}<//>`
}

const rareSheet = id => openSheet('Редкий сорт', () => html`<${RareCard} id=${id} />`)

function RareCard({ id }) {
  const state = useApi('/farm/rare')
  return html`<${Load} from=${state}>${data => {
    const row = data.rows.find(crop => crop.grades.some(entry => entry.item.id === id)), entry = row.grades.find(grade => grade.item.id === id)
    return html`<${ItemRow} item=${entry.item} note=${entry.qty == null ? 'Сколько в сумке, неизвестно' : `В сумке: ${entry.qty}`} />
      <${Switch} on=${entry.have} onChange=${have => act('/farm/rare', { item: id, have }, null)}>Уже собран<//>
      <div class="stack tight"><${Switch} on=${entry.locked} onChange=${on => act('/bag/keep', { id, qty: on ? 1 : 0 }, null)}>Беречь один экземпляр<//><span class="small muted">Кухня, подарки и продажа его не тронут.</span></div>
      <div><${Button} kind="main" icon="magic-wand" onClick=${() => { closeSheet(); go(`/farm/plan/${entry.grade}/${row.key}`) }}>Как вырастить<//></div>`
  }}<//>`
}
