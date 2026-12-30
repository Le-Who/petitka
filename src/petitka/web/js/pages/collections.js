// Коллекции: поймано, отдано Морзу и лежит в сумке. Три отметки не выводятся друг из друга.
import { html, useState, useEffect, useMemo, useApi, act, cls, count, num, openSheet, openItem, Page, Load, Card, Button, Icon, Chip,
  Segments, Search, Empty, Item, Bar, Fact } from '../kit.js'

const FOUND = { dish: ['Приготовлено', 'приготовлено'], furniture: ['Получено', 'получено'], clothing: ['Получено', 'получено'], fish: ['Поймано', 'поймано'],
  bug: ['Поймано', 'поймано'], shore: ['Поймано', 'поймано'] }
const wordOf = group => FOUND[group] || ['Найдено', 'найдено']
const PORTION = 180
const NEXT = new Map([[null, true], [true, false], [false, null]])

const FILTERS = {
  all: ['Все', () => true],
  missing: ['Не хватает', row => row.caught === false],
  unknown: ['Не отмечено', row => row.caught == null],
  now: ['Можно поймать сейчас', row => row.spot?.state === 'now' && row.caught !== true, true],
  give: ['Поймано, у Морза нет отметки', row => row.caught === true && row.donated !== true, true],
  bring: ['Можно отнести Морзу', row => row.qty > 0 && row.donated !== true, true],
}

function describe(row, creature, word) {
  const found = row.caught == null ? 'не отмечено' : row.caught ? word : `не ${word}`
  const gallery = !creature ? '' : row.donated == null ? ', отдано ли, неизвестно' : row.donated ? ', отдано Морзу' : ', не отдано'
  return `${row.ru}: ${found}${gallery}${row.qty == null ? '' : `, в сумке ${row.qty}`}`
}

/** Отданное видно всегда, «не отдано» у пойманных и при разметке. Без значка: неизвестно. */
const Tile = ({ row, creature, word, giving, onClick }) => html`<div role="group" aria-label=${describe(row, creature, word)}
  class=${cls('collections-tile', row.caught == null ? 'unknown' : row.caught ? 'yes' : 'no')}>
  <${Item} item=${row} qty=${row.qty > 0 ? row.qty : undefined} mark=${row.caught ? 'check' : row.caught == null ? 'question' : null} onClick=${onClick} />
  ${(row.donated || row.donated === false && (giving || row.caught)) && html`<span class=${cls('collections-given', !row.donated && 'not')} title=${row.donated ? 'Отдано Морзу' : 'Не отдано Морзу'}><${Icon} name="medal" /></span>`}</div>`

const Legend = ({ creature, word }) => html`<div class="row wrap travel-legend collections-legend"><span><i class="yes"><${Icon} name="check" /></i>${word}</span>
  <span><i class="no"></i>Не ${word.toLowerCase()}</span><span><i class="unknown"><${Icon} name="question" /></i>Не отмечено</span>
  ${creature && html`<span><i class="given"><${Icon} name="medal" /></i>Отдано Морзу</span><span><i class="given not"><${Icon} name="medal" /></i>Не отдано</span>`}<span><i class="bag">3</i>В сумке</span></div>`

function DonateSheet({ close }) {
  const state = useApi('/travel/collection')
  const [already, set] = useState([])
  const toggle = id => set(old => old.includes(id) ? old.filter(other => other !== id) : [...old, id])
  return html`<${Load} from=${state}>${({ visit, ready }) => {
    const giving = ready.filter(({ item }) => !already.includes(item.id)).length
    const save = async () => (await act('/today/done', { ...visit, extra: { already } }, 'Отметили у Морза')) && close()
    return html`<p class="muted">Поговорите с Морзом и выберите пожертвование. Если он не взял кого-то, потому что вид уже отдан, нажмите на картинку: экземпляр останется в сумке.</p>
    <div class="tiles">${ready.map(({ item, unsure }) => html`<div class="travel-target" key=${item.id}><${Item} item=${item} picked=${!already.includes(item.id)} off=${already.includes(item.id)} onClick=${() => toggle(item.id)} />
      <span class="small muted">${already.includes(item.id) ? 'уже был отдан' : unsure ? 'возможно, отдан' : 'отдаём'}</span></div>`)}</div>
    ${visit && html`<div class="row wrap"><${Button} kind="main" icon="check" onClick=${save}>${giving ? `Отдано: ${giving}` : 'Все уже были отданы'}<//></div>`}`
  }}<//>`
}

const openDonate = () => openSheet('Отнести Морзу', close => html`<${DonateSheet} close=${close} />`, { wide: true })

/** Расхождения между отметками. Петитка их показывает, но сама ничего не дописывает. */
function Mismatch({ rows, word }) {
  const bag = rows.filter(row => row.qty > 0 && row.caught == null).map(row => row.id)
  const given = rows.filter(row => row.donated && !row.caught).map(row => row.id)
  const line = (ids, text) => ids.length > 0 && html`<div class="row between wrap"><span>${text}: ${ids.length}</span>
    <${Button} small onClick=${() => act('/travel/mark', { ids, field: 'caught', value: true })}>Отметить: ${word}<//></div>`
  return bag.length + given.length > 0 && html`<${Card} tone="sun" class="collections-mismatch">${line(bag, 'Лежат в сумке, но без отметки')}${line(given, 'Отданы Морзу, но без отметки о поимке')}<//>`
}

function Gallery({ data }) {
  const { donated, total, opens, known } = data.gallery
  return html`<${Card} class="collections-gallery"><div class="row wrap"><div class="grow stack tight" style="min-width:240px"><h2>${known ? `Отдано Морзу: ${donated} из ${total}` : 'Что уже отдано Морзу'}</h2>
      <span class="small muted">${!known ? `Пока не отмечено. Выберите режим «Отдано» и нажмите на виды, которые уже у Морза. Биосферикум открывается на ${opens}.` : donated >= opens ? 'Видов достаточно для Биосферикума. Он принимает рыб, насекомых и прибрежных существ.' : `До Биосферикума осталось ${count(opens - donated, 'вид', 'вида', 'видов')}: он открывается на ${opens}.`} <${Fact} id="collections.gallery-unlock" short /></span></div>
      ${data.ready.length > 0 && html`<${Button} kind="main" icon="hand-heart" onClick=${openDonate}>Отнести из сумки: ${data.ready.length}<//>`}
</div>
    <${Bar} value=${donated} max=${total} label="Отдано Морзу" /><//>`
}

function Shelves({ rows, creature, word, giving, press }) {
  const shelves = useMemo(() => {
    const map = new Map()
    rows.forEach(row => map.has(row.shelf) ? map.get(row.shelf).push(row) : map.set(row.shelf, [row]))
    return [...map]
  }, [rows])
  return shelves.map(([name, found]) => html`<section class="stack" key=${name}><header class="row"><h3>${name}</h3><span class="small muted">${found.some(row => row.caught != null) ? `${found.filter(row => row.caught).length} из ${found.length}` : `всего ${found.length}`}</span></header>
    <div class="tiles">${found.map(row => html`<${Tile} key=${row.id} row=${row} creature=${creature} word=${word} giving=${giving} onClick=${() => press(row)} />`)}</div></section>`)
}

function Collection({ data, group, choose }) {
  const [mode, setMode] = useState('look'), [filter, setFilter] = useState('all'), [text, type] = useState(''), [shown, more] = useState(PORTION)
  const { rows, creature } = data
  const [title, word] = wordOf(group)
  useEffect(() => { more(PORTION) }, [group, filter, text])
  useEffect(() => { if (!creature) { setFilter(old => FILTERS[old][2] ? 'all' : old); setMode(old => old === 'donated' ? 'look' : old) } }, [creature])
  const needle = text.trim().toLowerCase().replaceAll('ё', 'е')
  const visible = useMemo(() => rows.filter(FILTERS[filter][1]).filter(row => !needle || `${row.ru} ${row.en}`.toLowerCase().replaceAll('ё', 'е').includes(needle)), [rows, filter, needle])
  const press = row => mode === 'look' ? openItem(row.id) : mode === 'bag' ? act('/travel/bag', { id: row.id }, `В сумке: ${row.ru}`)
    : act('/travel/mark', { ids: [row.id], field: mode, value: NEXT.get(row[mode] ?? null) }, null)
  const marking = mode === 'caught' || mode === 'donated'
  const open = marking ? visible.filter(row => row[mode] !== true).map(row => row.id) : []
  const blank = marking ? visible.filter(row => row[mode] == null).map(row => row.id) : []
  const modes = [['look', 'Смотреть', 'eye'], ['caught', title, 'check'], ...(creature ? [['donated', 'Отдано', 'medal']] : []), ['bag', 'В сумку', 'backpack']]
  const hint = { look: 'Нажмите на картинку, чтобы открыть карточку.', caught: `Каждое нажатие меняет отметку: ${word}, не ${word}, не отмечено.`,
    donated: 'Каждое нажатие меняет отметку: отдано, не отдано, не отмечено.', bag: 'Каждое нажатие кладёт в сумку одну штуку. Отметки при этом не меняются.' }[mode]
  return html`<${Gallery} data=${data} />
    <nav class="collections-groups" aria-label="Группы">${data.groups.map(row => html`<button type="button" key=${row.id} class=${cls(row.id === group && 'on')} aria-pressed=${row.id === group} onClick=${() => choose(row.id)}>
      <b>${row.ru}</b><span class="small">${row.known ? `${num(row.caught)} из ${num(row.total)}` : 'Пока не отмечено'}</span><${Bar} value=${row.caught} max=${row.total} label=${row.ru} /></button>`)}</nav>
    <${Mismatch} rows=${rows} word=${word} />
    <div class="collections-tools"><div class="row wrap between"><${Segments} label="Что отмечаем" value=${mode} options=${modes} onChange=${setMode} /><div class="collections-search"><${Search} value=${text} onChange=${type} placeholder="Найти по названию" /></div></div>
      <div class="row wrap" style="gap:6px">${Object.entries(FILTERS).filter(([, row]) => creature || !row[2]).map(([key, [name, test]]) => html`<${Chip} key=${key} on=${filter === key} onClick=${() => setFilter(key)}>${name} <span class="collections-count">${rows.filter(test).length}</span><//>`)}</div>
      <div class="row wrap"><span class="small muted grow" style="min-width:220px">${hint}</span>
        ${blank.length > 0 && html`<${Button} small kind="ghost" onClick=${() => act('/travel/mark', { ids: blank, field: mode, value: false }, `Отмечено: ${blank.length}`)}>Остальных нет: ${blank.length}<//>`}
        ${open.length > 0 && html`<${Button} small icon="check-square" onClick=${() => act('/travel/mark', { ids: open, field: mode, value: true }, `Отмечено: ${open.length}`)}>Отметить все: ${open.length}<//>`}</div></div>
    ${visible.length ? html`<${Legend} creature=${creature} word=${title} /><${Shelves} rows=${visible.slice(0, shown)} creature=${creature} word=${word} giving=${mode === 'donated'} press=${press} />
      ${visible.length > shown && html`<div class="row"><${Button} wide onClick=${() => more(shown + PORTION)}>Показать ещё ${Math.min(PORTION, visible.length - shown)}<//></div>`}`
      : html`<${Card} flat><${Empty} icon=${needle ? 'magnifying-glass' : 'butterfly'} title=${needle ? 'Ничего не нашлось' : 'Здесь пусто'}
        action=${html`<${Button} onClick=${() => { setFilter('all'); type('') }}>Показать все<//>`}>${EMPTY[filter]}<//><//>`}`
}

const EMPTY = { all: 'Попробуйте другое название.', missing: 'Ничего не отмечено как ненайденное.', unknown: 'В этой группе всё отмечено.',
  now: 'Сейчас новых видов нет. Посмотрите после 06:00 или 18:00, или отметьте открытые зоны в экспедициях.',
  give: 'Всё пойманное уже у Морза.', bring: 'В сумке нет видов, которые можно отдать.' }

export default function Collections({ args }) {
  const [group, choose] = useState(args[0] || 'fish')
  const state = useApi('/travel/collection?group=' + group)
  return html`<${Page} title="Коллекции" note="Поймано, отдано Морзу и лежит в сумке: три разные отметки.">
    <${Load} from=${state}>${data => html`<${Collection} data=${data} group=${data.group} choose=${choose} />`}<//><//>`
}
