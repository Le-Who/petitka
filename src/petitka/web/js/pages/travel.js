// Экспедиции: куда отправиться сейчас, что там искать и запись улова после возвращения.
import { html, useState, useApi, useNow, act, go, cls, count, num, serverTime, openSheet, openPicker, Page, Section, Load, Card, Button, Icon,
  Badge, Chip, Switch, Stepper, Why, Fact, Empty, Item, ItemRow, Person } from '../kit.js'

const KIND_ICONS = { home: 'planet', ore: 'cube', crop: 'carrot', specialty: 'potted-plant', insect: 'butterfly', shore: 'shrimp',
  'freshwater-fish': 'fish-simple', 'saltwater-fish': 'fish', 'mixed-fish': 'fish', gameplay: 'puzzle-piece' }
const STATUS = { goal: ['target', 'Ваша цель'], need: ['target', 'Нужен для дела'], new: ['sparkle', 'Ещё не пойман'],
  gallery: ['medal', 'Не отдан Морзу'], unknown: ['question', 'Не отмечен'] }
const STATES = [['now', 'Можно встретить сейчас'], ['maybe', 'Под вопросом'], ['later', 'После смены дня и ночи'], ['off', 'Сейчас не встретить']]
const SKIES = [['clear', 'Без осадков', 'sun'], ['snow', 'Снег', 'cloud-snow'], ['rain', 'Дождь', 'cloud-rain']]

const Target = ({ row }) => html`<div class="travel-target" title=${STATUS[row.status][1]}>
  <${Item} item=${row.item} mark=${STATUS[row.status][0]} off=${row.state === 'off'} />
  ${row.when && html`<span class="small muted">${row.when}</span>`}</div>`

const Legend = ({ rows }) => html`<div class="row wrap travel-legend">${Object.entries(STATUS).filter(([key]) => rows.some(row => row.status === key))
  .map(([key, [icon, text]]) => html`<span key=${key}><${Icon} name=${icon} />${text}</span>`)}</div>`

const Conditions = ({ place }) => place.zone && place.type === 'place' ? html`<${Badge} icon=${place.night ? 'moon-stars' : 'sun'}>${place.night ? 'Ночь' : 'День'}<//>
  ${place.sky === 'snow' && html`<${Badge} tone="water" icon="snowflake">Снег<//>`}` : null

// Улов -------------------------------------------------------------------------------------------------------

export const openCatch = place => openSheet(place.zone ? 'Что привезли с островка' : 'Что нашли на планете',
  close => html`<${CatchForm} place=${place} close=${close} />`, { wide: true })

function CatchForm({ place, close }) {
  const [islet, choose] = useState(place.type === 'zone' ? null : place.id), [all, showAll] = useState(false)
  if (islet) return html`<${CatchList} trip=${place.id} islet=${islet} close=${close} />`
  return html`<p class="muted">На каком островке вы высадились?</p>
    <div class="travel-islets">${[...place.best, ...(all ? place.rest : [])].map(row => html`<${IsletButton} key=${row.id} islet=${row} onClick=${() => choose(row.id)} />`)}</div>
    ${!all && place.rest.length > 0 && html`<div><${Button} small kind="ghost" onClick=${() => showAll(true)}>Показать все ${place.best.length + place.rest.length}<//></div>`}`
}

function CatchList({ trip, islet, close }) {
  const place = useApi('/travel/place?id=' + encodeURIComponent(islet))
  const [caught, set] = useState({}), [extra, addExtra] = useState([])
  const add = (id, step) => set(old => {
    const next = { ...old, [id]: (old[id] || 0) + step }
    if (next[id] < 1) delete next[id]
    return next
  })
  const total = Object.values(caught).reduce((sum, qty) => sum + qty, 0)
  const save = async () => {
    const answer = await act('/travel/landed', { place: trip, islet, caught }, total ? 'Улов записан' : 'Поездка отмечена')
    if (answer) close()
  }
  return html`<${Load} from=${place}>${data => {
    const listed = [...data.targets.map(row => row.item), ...data.known, ...(data.finds || []).map(row => row.item)]
    const items = [...extra.filter(item => !listed.some(other => other.id === item.id)), ...listed]
    return html`<p class="muted">Нажмите на картинку столько раз, сколько поймали. Виды отметятся пойманными и попадут в сумку.</p>
      <div class="travel-catch"><${Button} kind="main" icon="check" onClick=${save}>${total ? `Записать: ${num(total)}` : 'Без улова'}<//>
        <${Button} icon="magnifying-glass" onClick=${() => openPicker({ kinds: ['critter', 'forage', 'crop'], onPick: item => { addExtra(old => [item, ...old]); add(item.id, 1) } })}>Найти другое<//>
        ${place.data.zone && html`<span class="small muted">Один якорь спишется, если их число известно</span>`}</div>
      <div class="tiles">${items.map(item => html`<div class="travel-target" key=${item.id}>
        <${Item} item=${item} qty=${caught[item.id]} picked=${!!caught[item.id]} onClick=${() => add(item.id, 1)} />
        ${caught[item.id] && html`<${Button} small icon="minus" title=${`Убрать: ${item.ru}`} onClick=${() => add(item.id, -1)} />`}</div>`)}</div>`
  }}<//>`
}

// Направления ----------------------------------------------------------------------------------------------------

const IsletButton = ({ islet, note, onClick, on }) => html`<button type="button" class=${cls('travel-islet', on && 'on')} aria-pressed=${on == null ? null : !!on} onClick=${onClick}>
  <${Icon} name=${KIND_ICONS[islet.kind]} size="20px" /><span class="grow"><b>${islet.ru}</b><small>${note || islet.kind_name}</small></span>${on && html`<${Icon} name="check" />`}</button>`

function Direction({ row, first }) {
  const route = '/travel/' + row.id
  const note = row.zone ? `Один якорь, по нашей оценке около ${row.minutes} минут` : `Бесплатно, по нашей оценке около ${row.minutes} минут`
  return html`<${Card} class=${cls('travel-direction', first && 'first')}>
    <header class="row top"><span class="travel-sign"><${Icon} name=${row.type === 'zone' ? 'sailboat' : KIND_ICONS[row.kind]} size="24px" /></span>
      <div class="grow stack tight"><h2><a href=${'#' + route}>${row.ru}</a></h2><span class="small muted">${row.type === 'place' && row.zone ? `${row.zone_name}. ${row.kind_name}. ` : ''}${note}</span></div>
      <div class="row wrap travel-badges">${row.done ? html`<${Badge} tone="leaf" icon="check">Сегодня были<//>` : row.blocked ? html`<${Badge} tone="berry" icon="anchor" title=${row.blocked}>Нет якоря<//>` : first && html`<${Badge} tone="sun" icon="star">Полезнее всего<//>`}<${Conditions} place=${row} /></div></header>
    ${row.why.length ? html`<${Why} items=${row.why} />` : html`<p class="muted">Новых целей здесь сейчас нет.</p>`}
    ${row.targets.length > 0 && html`<div class="travel-strip">${row.targets.map(target => html`<${Target} key=${target.item.id} row=${target} />`)}</div>`}
    ${row.best?.length > 0 && html`<div class="stack tight"><h3>Куда высаживаться, самое полезное первым</h3>
      <div class="travel-islets">${row.best.slice(0, first ? 4 : 2).map(islet => html`<${IsletButton} key=${islet.id} islet=${islet} note=${`${islet.kind_name}, целей ${islet.count}`} onClick=${() => go('/travel/' + islet.id)} />`)}</div></div>`}
    <footer class="row wrap"><${Button} kind=${first ? 'main' : 'soft'} icon="basket" onClick=${() => openCatch(row)}>Записать улов<//>
      <${Button} kind="ghost" href=${'#' + route}>${row.targets.length + row.more ? `Все цели: ${row.targets.length + row.more}` : 'Подробнее'}<//></footer><//>`
}

function Weather({ data }) {
  const { snow, rain } = data.forecast || {}
  const calendar = snow == null ? '' : snow === 100 ? 'По календарю сегодня снежный день: снег идёт примерно 10 часов из суток.'
    : snow > 0 ? `По календарю шанс снежного дня ${snow}%.` : 'По календарю снега сегодня не будет.'
  return html`<${Card} title="Погода на планете" icon="cloud-sun">
    <div class="row wrap" style="gap:6px">${SKIES.map(([key, text, icon]) => html`<${Chip} key=${key} icon=${icon} on=${data.sky === key} onClick=${() => act('/travel/weather', { sky: data.sky === key ? null : key }, null)}>${text}<//>`)}</div>
    <p class="small muted">${data.sky ? 'Погода меняется в течение дня. Поправьте, если на планете уже иначе.' : 'Выберите, что видите на планете: от этого зависят снежные и дождевые виды.'} ${calendar}${rain === 0 ? ' Дождя в календаре пока нет.' : ''} <${Fact} id="time.snow-days" short /></p>
    ${!data.sky && html`<p class="small muted">До 5 уровня Лука-древа погода не меняется. <${Fact} id="time.weather-unlock" short /></p>`}<//>`
}

const ZoneCard = ({ zones }) => html`<${Card} title="Открытые зоны" icon="compass"><div class="stack">${zones.map(zone => html`<div class="stack tight" key=${zone.id}>
  <${Switch} on=${!!zone.open} onChange=${open => act('/travel/zone', { id: zone.id, open }, null)}>${zone.ru}<//>
  ${zone.open && !zone.late && html`<button type="button" class="travel-late small" onClick=${() => act('/travel/zone', { id: zone.id, late: true })}>Записано высадок: ${zone.landed} из 8. Уже видите все 12 островков?</button>`}</div>`)}</div><//>`

const openMap = () => openSheet('Из каких островков выбрать', () => html`<${MapSheet} />`, { wide: true })

function MapSheet() {
  const board = useApi('/travel/board')
  return html`<${Load} from=${board}>${data => html`<p class="muted">Нажмите на островки, между которыми выбираете сегодня. Петитка сравнит только их.</p>
    ${data.zones.filter(zone => zone.open).map(zone => html`<${Section} title=${zone.ru} key=${zone.id}><div class="travel-islets">${zone.islets.map(islet => {
      const on = data.map.includes(islet.id)
      return html`<${IsletButton} key=${islet.id} islet=${islet} on=${on} note=${islet.late && !zone.late ? `${islet.kind_name}, после 8 высадок` : null} onClick=${() => act('/travel/map', { islet: islet.id, on: !on }, null)} />`
    })}</div><//>`)}
    ${!data.zones.some(zone => zone.open) && html`<${Empty} icon="compass" title="Сначала отметьте открытые зоны">Они выбираются справа на странице экспедиций.<//>`}`}<//>`
}

const MapCard = ({ data }) => html`<${Card} title="Выбор островков" icon="map-trifold">
  <p class="small muted">${data.map.length ? `Сегодня сравниваем только ${count(data.map.length, 'отмеченный островок', 'отмеченных островка', 'отмеченных островков')}.` : 'Сравниваем все островки открытых зон. Если выбираете из нескольких, отметьте только их.'}</p>
  <div class="row wrap"><${Button} small icon="map-pin" onClick=${openMap}>${data.map.length ? 'Изменить' : 'Отметить островки'}<//>
    ${data.map.length > 0 && html`<${Button} small kind="ghost" onClick=${() => act('/travel/map', { clear: true })}>Сравнить все<//>`}</div><//>`

const Anchors = ({ data }) => html`<${Card} title="Звёздные якоря" icon="anchor"><div class="row between"><span class="small muted grow">${data.anchors == null ? 'Сколько у вас сейчас?' : data.anchors === 0 ? 'Высадиться не на что.' : `Хватит на ${count(data.anchors, 'высадку', 'высадки', 'высадок')}.`}</span>
  <${Stepper} value=${data.anchors} max=${10} label="Звёздные якоря" onChange=${qty => act('/bag/set', { id: data.anchor, qty }, null)} /></div>
  <p class="small muted">Люмикс-стор продаёт три в день, хранить можно не больше десяти. <${Fact} id="travel.anchor-limits" short /></p><//>`

const Errands = ({ data }) => html`<${Card} title="Вехи на сегодня" icon="list-checks"><p class="small muted">Отметьте те, что видите в Журнале вех.</p>
  <div class="row wrap" style="gap:6px">${data.errands.map(row => html`<button type="button" key=${row.goal} class=${cls('travel-errand', row.on && 'on')} aria-pressed=${row.on} onClick=${() => act('/travel/errand', { goal: row.goal, on: !row.on }, null)}><${Icon} name=${row.on ? 'check-square' : 'square'} />${row.ru}</button>`)}</div><//>`

const PlanetChoice = () => html`<${Card} tone="sun" title="Какая у вас планета?" icon="planet"><p>От этого зависит, кто на ней живёт. Пока считаем только тех, кто встречается на обеих.</p>
  <div class="row wrap">${[['hexia', 'Хэся, зелёные равнины'], ['tafa', 'Тафис, золотые саванны']].map(([planet, text]) => html`<${Button} key=${planet} onClick=${() => act('/travel/planet', { planet })}>${text}<//>`)}</div><//>`

function Board({ data }) {
  const { clock, rows } = data
  useNow()
  const best = rows.find(row => !row.done && !row.blocked && row.value > 0)
  const note = `На сервере ${serverTime(clock)}, ${clock.is_day ? 'день' : 'ночь'}. В ${data.switch.at} наступит ${data.switch.to}, и на планете сменится часть существ.`
  return html`<${Page} title="Экспедиции" note=${note}>
    ${!data.planet && html`<${PlanetChoice} />`}
    ${data.marked === 0 && html`<${Card} flat title="Петитка ещё не знает вашу коллекцию" icon="butterfly"><p class="muted">Поэтому все виды пока под вопросом. Отметьте пойманных, и советы станут личными.</p><div><${Button} href="#/collections" icon="check-square">Отметить пойманных<//></div><//>`}
    <div class="split"><div class="stack loose">${rows.map(row => html`<${Direction} key=${row.id} row=${row} first=${row === best} />`)}
        ${!data.zones.some(zone => zone.open) && html`<${Card} flat><${Empty} icon="sailboat" title="Уже плаваете в Звёздное море?">Отметьте открытые зоны, и здесь появятся островки.<//><//>`}</div>
      <aside class="travel-side"><div class="stack loose"><${ZoneCard} zones=${data.zones} />${data.zones.some(zone => zone.open) && html`<${MapCard} data=${data} />`}<${Weather} data=${data} /><${Anchors} data=${data} /><${Errands} data=${data} /></div></aside></div><//>`
}

// Одно место ------------------------------------------------------------------------------------------------------------

function Place({ data }) {
  const isZone = data.type === 'zone'
  const note = isZone ? html`Островки в зоне постоянные. Где вы ещё не были, на карте стоит знак вопроса. <${Fact} id="travel.choose-islet" short />` : data.zone ? `${data.zone_name}. ${data.kind_name}.` : 'Рыбы, насекомые и прибрежные существа рядом с домом.'
  return html`<${Page} title=${data.ru} note=${note} aside=${html`<${Button} kind="ghost" icon="arrow-left" href="#/travel">Все направления<//><${Button} kind="main" icon="basket" onClick=${() => openCatch(data)}>Записать улов<//>`}>
    <div class="split"><div class="stack loose">
        ${isZone && html`<${Section} title="Островки по пользе" note="Целей: сколько нужных вам видов можно встретить сейчас"><div class="travel-islets">${data.best.map(islet => html`<${IsletButton} key=${islet.id} islet=${islet} note=${`${islet.kind_name}, целей ${islet.count}`} onClick=${() => go('/travel/' + islet.id)} />`)}</div><//>`}
        ${data.targets.length > 0 && html`<${Legend} rows=${data.targets} />`}
        ${STATES.map(([state, title]) => [state, title, data.targets.filter(row => row.state === state)]).filter(([, , found]) => found.length).map(([state, title, found]) => html`<${Section} key=${state} title=${title} note=${count(found.length, 'вид', 'вида', 'видов')}>
          <div class="tiles">${found.map(row => html`<${Target} key=${row.item.id} row=${row} />`)}</div><//>`)}
        ${!data.targets.length && html`<${Card} flat><${Empty} icon="check-circle" title="Здесь больше некого искать">Все известные обитатели уже пойманы или лежат в сумке.<//><//>`}
        ${data.unplaced?.length > 0 && html`<${Section} title="Островок неизвестен" note="Живут на островках, но на каких, справочник не знает"><div class="tiles">${data.unplaced.map(item => html`<${Item} key=${item.id} item=${item} />`)}</div><//>`}
        ${data.zone && html`<p class="small muted">Показаны главные обитатели из справочника. Могут встретиться и другие обычные виды.</p>`}
        ${data.known.length > 0 && html`<details class="travel-known"><summary>Уже не ищем: ${data.known.length}</summary><div class="tiles" style="--tile:76px">${data.known.map(item => html`<${Item} key=${item.id} item=${item} />`)}</div></details>`}</div>
      <aside class="stack loose">
        ${data.why.length > 0 && html`<${Card} title="Почему сюда" icon="lightbulb"><${Why} items=${data.why} /><//>`}
        ${data.zone && !isZone && html`<${Card} title="Условия на островке" icon="cloud-sun"><div class="row wrap"><${Conditions} place=${data} />${data.sky !== 'snow' && html`<${Badge} icon="sun-dim">Без осадков<//>`}</div>
          <p class="small muted">У островков своё время и погода. Перед отплытием сверьтесь с телефоном в игре. <${Fact} id="travel.weather" short /></p><//>`}
        ${data.finds?.length > 0 && html`<${Card} title="Что собрать" icon="basket"><div class="stack">${data.finds.map(row => html`<${ItemRow} key=${row.item.id} item=${row.item} qty=${row.qty} note=${row.why} />`)}</div><//>`}
        ${data.crew?.length > 0 && html`<${Card} title="Кого взять с собой" icon="users"><div class="stack">${data.crew.map(person => html`<div class="row" key=${person.id}><${Person} person=${person} size=${40} /><span class="grow"><b>${person.ru}</b><div class="small muted">${person.expert ? 'Мастер' : 'Любитель'}: ${person.skill}</div></span></div>`)}</div><//>`}
        ${data.meet?.length > 0 && html`<${Card} title="Кого можно встретить" icon="hand-heart"><div class="stack">${data.meet.map(person => html`<button type="button" class="item-row" key=${person.id} onClick=${() => go('/neighbors/' + person.id)}><${Person} person=${person} size=${40} /><b>${person.ru}</b></button>`)}</div><p class="small muted">Встреча случайна: сосед может не появиться. <${Fact} id="travel.random" short /></p><//>`}
        ${data.zone && html`<${Card} flat><p class="small muted">Высадка стоит один звёздный якорь. Версия островка случайна: обычная, богатая или редкая. <${Fact} id="travel.tiers" short /></p>
          ${data.season && html`<p class="small muted">${data.season === 'on' ? 'Спокойнее успеть до 22 февраля: потом сезонных соседей здесь не встретить, а останется ли сама зона, источники расходятся.' : 'Снежный сезон закончился, сезонных соседей здесь уже не встретить.'} <${Fact} id="travel.snow-zone" short /></p>`}<//>`}</aside></div><//>`
}

const PlacePage = ({ id }) => html`<${Load} from=${useApi('/travel/place?id=' + encodeURIComponent(id))}>${data => html`<${Place} data=${data} />`}<//>`
const BoardPage = () => html`<${Load} from=${useApi('/travel/board')}>${data => html`<${Board} data=${data} />`}<//>`

export default function Travel({ args }) {
  return args[0] ? html`<${PlacePage} id=${args[0]} key=${args[0]} />` : html`<${BoardPage} />`
}
