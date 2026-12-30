// Соседи: кто живёт на планете, что с кем сделать сегодня, подарки, доверие и совместные ужины.
import { html, useState, useEffect, useRef, useApi, Load, Page, Section, Card, Button, Chip, Icon, Badge, Why, Fact, Switch, Item, ItemRow, Person, Art, Out,
  act, go, openSheet, openPicker, cls, count, num, date } from '../kit.js'

const LEVELS = [1, 2, 3, 4, 5, 6, 7, 8]
const STEPS = [['talk', 'chat-circle-dots', 'Разговор'], ['gift', 'gift', 'Подарок'], ['request', 'clipboard-text', 'Просьба'], ['dinner', 'fork-knife', 'Ужин']]
const MOOD = { loved: ['berry', 'heart', 'Обожает'], liked: ['leaf', 'thumbs-up', 'Нравится'], neutral: [null, 'gift', 'Обычный'] }
const MONTHS = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря']

const FULL = html`<svg class="i" viewBox="0 0 256 256" aria-hidden="true"><path fill="currentColor" d="M240,102c0,70-103.79,126.66-108.21,129a8,8,0,0,1-7.58,0C119.79,228.66,16,172,16,102A62.07,62.07,0,0,1,78,40c20.65,0,38.73,8.88,50,23.89C139.27,48.88,157.35,40,178,40A62.07,62.07,0,0,1,240,102Z" /></svg>`

const Mood = ({ mood }) => html`<${Badge} tone=${MOOD[mood][0]} icon=${MOOD[mood][1]}>${MOOD[mood][2]}<//>`

/** Восемь сердечек: нажатие ставит уровень доверия. */
const Bond = ({ person, large }) => html`<div class=${cls('neighbors-bond', large && 'large')} role="group" aria-label=${`Доверие: ${person.bond ?? 'уровень не отмечен'}`}>
  ${LEVELS.map(level => html`<button type="button" key=${level} class=${cls(level <= person.bond && 'on')} aria-pressed=${level === person.bond} title=${`Уровень ${level}`} aria-label=${`Уровень ${level}`}
    onClick=${() => level !== person.bond && act('/neighbors/bond', { id: person.id, bond: level }, `${person.ru}: уровень ${level}`)}>${level <= person.bond ? FULL : html`<${Icon} name="heart" />`}</button>`)}
  <span class="strong">${person.bond ?? '?'}</span></div>`

/** Отмечает карточку плана ровно в том виде, в каком она сейчас на экране. */
const finish = ({ id, today }, kind, text) => act('/today/done', { id: `${kind}:${id}`, seen: today.seen[kind] }, text)

/** Отмечает или снимает одно действие дня. dine открывает ужин с этим соседом. */
function toggle(person, kind, dine = id => go('/neighbors/dinner/' + id)) {
  const { today, id } = person
  if (today.done[kind]) return act('/neighbors/unmark', { id, what: kind }, 'Отметка снята')
  if (kind === 'talk') return act('/neighbors/talk', { id }, 'Разговор отмечен')
  if (kind === 'dinner') return dine(id)
  if (kind === 'gift') return today.gift ? finish(person, 'gift', 'Подарок отмечен') : go('/neighbors/' + id)
  if (!today.request) return askRequest(person)
  return today.request_blocked ? go('/neighbors/' + id) : finish(person, 'request', 'Просьба выполнена')
}

const askRequest = person => openSheet(`О чём просит ${person.ru}`, close => html`<${Requests} id=${person.id} close=${close} />`)

function Requests({ id, close }) {
  const state = useApi('/neighbors/person?id=' + id)
  const pick = async key => { if (await act('/neighbors/ask', { id, request: key }, 'Просьба записана')) close() }
  return html`<p class="muted">Нажмите на просьбу из разговора. Петитка проверит, есть ли всё нужное.</p>
    <${Load} from=${state}>${data => html`<div class="stack tight">${data.requests.map(row => html`<button type="button" key=${row.key} class="neighbors-ask" onClick=${() => pick(row.key)}>
      <${Icon} name=${row.fits ? 'package' : 'hand-tap'} /><span class="grow">${row.label}</span><${Icon} name="caret-right" /></button>`)}</div>`}<//>`
}

const Steps = ({ person, dine }) => html`<div class="neighbors-steps">${STEPS.map(([kind, icon, text]) => html`<button type="button" key=${kind} class=${cls(person.today.done[kind] && 'on')}
  aria-pressed=${person.today.done[kind]} title=${person.today.done[kind] ? 'Снять отметку' : text} onClick=${() => toggle(person, kind, dine)}>
  <${Icon} name=${person.today.done[kind] ? 'check' : icon} size="20px" /><span>${text}</span></button>`)}</div>`

function Suggestion({ person }) {
  const { today } = person
  if (person.memo) return html`<div class="neighbors-offer sun"><span class="neighbors-pic"><${Icon} name="notebook" size="26px" /></span>
    <div class="grow"><div class="strong">Сначала задание доверия</div><div class="muted small">${person.next_memo ? `«${person.next_memo}»` : 'Название есть в Звёздной бухте'}. Подарок пока подождёт.</div></div>
    <${Button} small kind="leaf" onClick=${() => act('/today/done', { id: 'memo:' + person.id }, 'Задание выполнено, уровень вырос')}>Готово<//></div>`
  if (today.done.gift) return html`<div class="neighbors-offer done"><span class="neighbors-pic"><${Icon} name="check-circle" size="26px" /></span><div class="grow"><div class="strong">Подарок вручён</div><div class="muted small clip">${today.given.replace(/^[^:]*: /, '')}</div></div></div>`
  if (!today.gift) return html`<div class="neighbors-offer"><span class="neighbors-pic"><${Icon} name="gift" size="26px" /></span><div class="grow"><div class="strong">Подарка пока нет</div><div class="muted small">${today.gift_blocked}</div></div>
    <${Button} small href=${'#/neighbors/' + person.id}>Подобрать<//></div>`
  const { item, made, why, mood } = today.gift
  return html`<div class="neighbors-offer"><${Item} item=${item} name=${false} mark=${MOOD[mood][1]} />
    <a class="grow neighbors-text" href=${'#/neighbors/' + person.id}><div class="strong">${item.ru}</div><div class="muted small">${why[0]}</div></a>
    <${Button} small kind="leaf" onClick=${() => toggle(person, 'gift')}>${made ? 'Готово' : 'Подарено'}<//></div>`
}

const Resident = ({ person, dine }) => html`<article class="card neighbors-card">
  <div class="row"><a href=${'#/neighbors/' + person.id} aria-label=${person.ru}><${Person} person=${person} size=${64} /></a>
    <div class="grow"><div class="row between"><a class="neighbors-name" href=${'#/neighbors/' + person.id}>${person.ru}</a>${person.today.birthday_today && html`<${Badge} tone="sun" icon="cake">день рождения<//>`}</div>
      <${Bond} person=${person} /></div></div>
  <${Suggestion} person=${person} />
  ${person.today.request && !person.today.done.request && html`<button type="button" class="neighbors-line" onClick=${() => go('/neighbors/' + person.id)}><${Icon} name="clipboard-text" /><span class="grow">Просит: ${person.today.request}</span>
    ${person.today.request_blocked ? html`<${Badge} tone="berry">не хватает<//>` : person.today.request_ready && html`<${Badge} tone="leaf">всё есть<//>`}</button>`}
  <${Steps} person=${person} dine=${dine} /></article>`

const Stranger = ({ person }) => html`<article class="card flat neighbors-card">
  <div class="row"><a href=${'#/neighbors/' + person.id} aria-label=${person.ru}><${Person} person=${person} size=${52} /></a><div class="grow"><a class="neighbors-name" href=${'#/neighbors/' + person.id}>${person.ru}</a>
    ${person.seasonal && html`<div><${Badge} tone="water" icon="snowflake">снежный сезон<//></div>`}</div>
    <${Button} small icon="house-line" onClick=${() => act('/neighbors/home', { id: person.id, on: true }, `${person.ru} живёт на планете`)}>Живёт у меня<//></div>
  <${Path} steps=${person.steps} /></article>`

const Path = ({ steps }) => html`<ol class="neighbors-path">${steps.map(step => html`<li class=${cls(step.done && 'done')}><${Icon} name=${step.done ? 'check-circle' : 'circle'} /><span>${step.text}</span></li>`)}</ol>`

/** Выбор жильцов: одно нажатие на портрет. */
const Roster = ({ data, edit }) => {
  const all = [...data.residents, ...data.others].sort((a, b) => a.ru.localeCompare(b.ru, 'ru'))
  return html`<${Card}><div class="row between wrap"><div class="stack tight grow"><h2>Кто живёт на вашей планете?</h2><p class="muted">Нажмите на портреты новосёлов. Уровень доверия отметите потом.</p></div>
      <${Button} kind="main" icon="check" disabled=${!data.residents.length} onClick=${() => edit(null)}>Готово<//></div>
    <div class="neighbors-roster">${all.map(person => html`<button type="button" key=${person.id} class=${cls(person.home && 'on')} aria-pressed=${person.home}
      onClick=${() => { edit(true); act('/neighbors/home', { id: person.id, on: !person.home }, null) }}><${Person} person=${person} size=${76} /><span>${person.ru}</span>${person.home && html`<i><${Icon} name="check" size="14px" /></i>`}</button>`)}</div><//>`
}

function Dinner({ focus, guest, invite }) {
  const [chosen, choose] = useState('')
  const state = useApi('/neighbors/dinner' + (guest ? '?guest=' + encodeURIComponent(guest) : ''))
  const place = useRef()
  const ready = !!state.data
  useEffect(() => { if (focus && ready) place.current?.scrollIntoView({ block: 'start' }) }, [focus, ready])
  return html`<div ref=${place} class="neighbors-dinner"><${Load} from=${state}>${data => {
    const theme = data.themes.find(row => row.theme === chosen) || data.themes[0]
    const host = data.guests.find(row => row.id === data.guest)
    return html`<${Section} title="Совместный ужин" note="Отдельно от подарка: два блюда под одну тему" aside=${data.open && html`<${Week} data=${data} />`}>
      ${data.open === true ? html`<${Table} data=${data} theme=${theme} host=${host} invite=${invite} choose=${choose} />` : html`<${Locked} data=${data} />`}<//>`
  }}<//></div>`
}

const Week = ({ data }) => html`<div class="row small"><span class="muted">На этой неделе</span><span class="neighbors-week">${[1, 2].map(n => html`<button type="button" key=${n} class=${cls(n <= data.used && 'on')} aria-pressed=${n <= data.used}
    title=${`Отметить ужинов: ${n === data.used ? n - 1 : n}`} aria-label=${`Ужин ${n} из 2`} onClick=${() => act('/neighbors/meal_count', { count: n === data.used ? n - 1 : n }, 'Счётчик исправлен')}><${Icon} name="fork-knife" /></button>`)}</span>
  <span class="strong">${data.used}/${data.limit}</span><${Fact} id="meals.weekly-reset" short /></div>`

const Locked = ({ data }) => html`<${Card}><div class="row top"><span class="neighbors-pic"><${Icon} name="lock-simple" size="26px" /></span><div class="stack grow"><p>${data.open === null ? 'Совместные ужины открываются на 5 уровне готовки, после разговора с Мобаем. Они у вас уже есть?'
    : `Совместные ужины откроются, когда готовка дорастёт до 5 уровня${data.chef ? `, сейчас ${data.chef}` : ''}. Потом поговорите с Мобаем.`} <${Fact} id="meals.unlock" short /></p>
  <div class="row wrap"><${Button} icon="lock-simple-open" onClick=${() => act('/neighbors/meals_open', { on: true }, 'Ужины открыты')}>Ужины уже открыты<//>
    ${data.open === null && html`<${Button} kind="ghost" onClick=${() => act('/neighbors/meals_open', { on: false }, null)}>Ещё нет<//>`}</div></div></div><//>`

function Table({ data, theme, host, invite, choose }) {
  if (data.used >= data.limit) return html`<${Card}><p>Оба ужина этой недели отмечены. Петитка начинает новую неделю в понедельник. Когда это делает игра, неизвестно, поэтому счётчик выше можно поправить.</p><//>`
  if (!host) return html`<${Card}><p class="muted">${data.today.length ? 'Сегодня вы уже поужинали со всеми.' : 'На ужин зовут тех, кто живёт на планете. Отметьте жильцов выше.'}</p><//>`
  return html`<div class="split" style="--side:300px"><${Card}>
      ${data.today.length > 0 && html`<${Badge} tone="sun" icon="info">Сегодня ужин уже был. Можно ли второй в тот же день, источники спорят<//>`}
      <div class="row wrap neighbors-guests" role="group" aria-label="Кого позвать">${data.guests.map(person => html`<button type="button" key=${person.id} class=${cls(person.id === host.id && 'on')} aria-pressed=${person.id === host.id} title=${person.ru} onClick=${() => invite(person.id)}><${Person} person=${person} size=${46} /></button>`)}
        <div class="grow"><h3>Позвать: ${host.ru}</h3><div class="muted small">${host.why.join('. ')}</div></div></div>
      ${theme ? html`<div class="stack tight"><div class="row wrap" style="gap:7px">${data.themes.map(row => html`<${Chip} key=${row.theme} on=${row.theme === theme.theme} icon=${row.ok ? 'check' : null} onClick=${() => choose(row.theme)}>${row.name}<//>`)}</div>
          <span class="muted small">Темы предлагает сосед, полного списка в источниках нет. Здесь виды блюд: выберите подходящий, с галочкой можно подать прямо сейчас. <${Fact} id="meals.themes" short /></span></div>
        <div class="neighbors-plates">${theme.dishes.map(dish => html`<${ItemRow} key=${dish.item.id} item=${dish.item} note=${dish.ready ? 'готово, лежит в сумке' : theme.ok ? 'приготовить, продукты есть' : 'нужно приготовить'} />`)}</div>
        ${theme.spend.length > 0 && html`<div class="stack tight"><span class="muted small">${theme.ok ? 'Уйдёт из сумки' : 'Уже есть'}</span><div class="row wrap" style="gap:8px">${theme.spend.map(row => html`<${Portion} key=${row.item.id} ...${row} />`)}</div></div>`}
        ${theme.missing.length > 0 && html`<div class="stack tight"><span class="muted small">Не хватает</span><div class="row wrap" style="gap:8px">${theme.missing.map(row => html`<${Badge} tone="berry">${row.label}${row.qty > 1 ? ` × ${row.qty}` : ''}<//>`)}</div></div>`}`
        : html`<p class="muted">Пока нет пары знакомых блюд на одну тему. Отметьте известные рецепты на кухне, и пары появятся.</p>`}
      <div class="row wrap">${theme && html`<${Button} kind="leaf" icon="check-circle" disabled=${!theme.ok} onClick=${() => act('/neighbors/meal', { id: host.id, theme: theme.theme }, 'Ужин записан')}>Поужинали<//>`}
        <${Button} kind="ghost" onClick=${() => act('/neighbors/meal', { id: host.id }, 'Ужин записан')}>Были другие блюда<//>${!theme && html`<${Button} icon="cooking-pot" href="#/kitchen">На кухню<//>`}</div><//>
    <${Card} flat title="Что это даст"><${Why} items=${[sure('Доверие с гостем вырастет', 'meals.bond'), sure('Гость оставит подарок', 'meals.rewards'), sure('Обычный подарок дня не тратится', 'meals.not-gift')]} />
      <${Why} icon="question" items=${[sure('Что влияет на лучший подарок, неизвестно', 'meals.result-rule')]} /><${Why} icon="x" items=${[sure('Эффектов блюд на ужине не будет', 'meals.effects')]} />
      ${data.gifts.length > 0 && html`<div class="stack tight"><span class="muted small">За удачный ужин бывает одно из восьми</span><div class="tiles" style="--tile:52px">${data.gifts.map(item => html`<${Item} key=${item.id} item=${item} name=${false} />`)}</div></div>`}
      <p class="muted small">Дома поставьте обеденный стол и два одиночных стула лицом к нему.</p><//></div>`
}

const sure = (text, fact) => html`${text} <${Fact} id=${fact} short />`

const Portion = ({ item, qty }) => html`<span class="neighbors-portion" title=${item.ru}><${Art} item=${item} size=${26} />${item.ru}${qty > 1 ? ` × ${num(qty)}` : ''}</span>`

function List({ focus, wish }) {
  const state = useApi('/neighbors/list')
  const [editing, edit] = useState(null), [guest, invite] = useState(wish)
  const dine = id => { invite(id); document.querySelector('.neighbors-dinner')?.scrollIntoView({ block: 'start' }) }
  return html`<${Load} from=${state}>${data => {
    const setup = editing ?? !data.residents.length
    const silent = data.residents.filter(person => !person.today.done.talk && !person.memo)
    const waiting = data.residents.filter(person => person.today.gift && !person.today.done.gift).length
    const note = !data.residents.length ? 'Начните с портретов: подарки и разговоры подберутся сами.'
      : silent.length || waiting ? `На сегодня: ${[silent.length && count(silent.length, 'разговор', 'разговора', 'разговоров'), waiting && count(waiting, 'подарок', 'подарка', 'подарков')].filter(Boolean).join(' и ')}.` : 'На сегодня с соседями всё.'
    return html`<${Page} title="Соседи" note=${note} aside=${!setup && html`<${Button} kind="ghost" icon="users-three" onClick=${() => edit(true)}>Кто живёт у меня<//>
        ${silent.length > 0 && html`<${Button} kind="main" icon="chat-circle-dots" onClick=${() => act('/neighbors/talk_all', {}, 'Разговоры отмечены')}>Отметить все разговоры<//>`}`}>
      ${setup && html`<${Roster} data=${data} edit=${edit} />`}
      ${data.residents.length > 0 && !setup && html`<div class="neighbors-grid">${data.residents.map(person => html`<${Resident} key=${person.id} person=${person} dine=${dine} />`)}</div>
        <${Dinner} focus=${focus} guest=${guest} invite=${invite} />`}
      ${data.others.length > 0 && !setup && html`<${Section} title="Ещё не переехали" note=${data.snow_until ? `Снежных соседей встретьте дважды до ${date(data.snow_until)}, тогда их можно будет позвать и позже` : 'Островок с соседом попадается в поездке случайно'} aside=${html`<${Fact} id=${data.snow_until ? 'neighbors.seasonal' : 'neighbors.move-in'} short />`}>
        <div class="neighbors-grid">${data.others.map(person => html`<${Stranger} key=${person.id} person=${person} />`)}</div><//>`}<//>`
  }}<//>`
}

// Страница соседа ---------------------------------------------------------------------------------

const give = (person, item, made) => act('/neighbors/gift', { id: person.id, item, made }, 'Подарок отмечен')
const byHand = dish => dish ? 'Приготовлено и подарено' : 'Сделано и подарено'

function TodayGift({ person }) {
  const { today } = person
  if (person.memo) return html`<${Card} tone="sun" title="Сначала задание доверия" icon="notebook"><p>${person.next_memo ? `«${person.next_memo}» поднимет доверие до ${person.bond + 1} уровня.` : 'Название задания есть в Звёздной бухте.'} Шкала полна, и до задания доверие за подарок, скорее всего, пропадёт.</p>
    <div class="row wrap"><${Button} kind="main" icon="check-circle" onClick=${() => act('/today/done', { id: 'memo:' + person.id }, 'Задание выполнено, уровень вырос')}>Задание выполнено<//><${Fact} id="bond.overflow" /></div><//>`
  if (today.done.gift) return html`<${Card} tone="leaf"><div class="row wrap"><${Icon} name="check-circle" size="30px" /><div class="grow"><h2>Подарок вручён</h2><div class="muted">${today.given.replace(/^[^:]*: /, '')}. Следующий можно подарить после 06:00 по серверу.</div></div>
    <${Button} kind="ghost" icon="arrow-counter-clockwise" onClick=${() => toggle(person, 'gift')}>Снять отметку<//></div><//>`
  if (!person.home) return null
  if (!today.gift) return html`<${Card} title="Подарок на сегодня" icon="gift"><p>${today.gift_blocked}. Ниже видно, что можно найти или сделать.</p>
    <div><${Button} icon="magnifying-glass" onClick=${() => otherGift(person)}>Отметить подарок<//></div><//>`
  const { item, made, why, mood, spend } = today.gift
  return html`<${Card} title="Подарок на сегодня" icon="gift" aside=${html`<${Mood} mood=${mood} />`}><div class="neighbors-gift"><${Item} item=${item} name=${false} /><div class="stack"><h3>${item.ru}</h3><${Why} items=${why} />
      ${made && html`<div class="row wrap" style="gap:8px">${spend.map(row => html`<${Portion} key=${row.item.id} ...${row} />`)}</div>`}
      <div class="row wrap"><${Button} kind="main" icon="gift" onClick=${() => toggle(person, 'gift')}>${made ? byHand(item.kind === 'recipe') : 'Подарено'}<//><${Button} kind="ghost" onClick=${() => otherGift(person)}>Подарено другое<//></div>
      <span class="muted small">Любимое и приятное даёт больше доверия, но точные очки игра не показывает. <${Fact} id="gifts.points" short /></span></div></div><//>`
}

const otherGift = person => openPicker({ title: 'Что подарили', kinds: ['crop', 'forage', 'critter', 'furniture', 'clothing', 'recipe', 'item'], onPick: item => give(person, item.id) })

const Others = ({ person }) => html`<${Card} title="Другие подарки из сумки">${person.alternatives.length ? html`<p class="muted small">Лучшие сверху. Нажмите, если подарили именно это.</p>
  <div class="neighbors-options">${person.alternatives.map(row => html`<button type="button" key=${row.item.id} class="neighbors-option" disabled=${person.today.done.gift} onClick=${() => give(person, row.item.id)}>
    <span class=${'item-dot q' + (row.item.rarity || 1)}><${Art} item=${row.item} /></span><span class="grow"><span class="strong">${row.item.ru}</span> <span class="muted nowrap">× ${num(row.qty)}</span><div class="muted small">${row.why}</div></span>
    <span class=${'neighbors-mood ' + row.mood}><${Icon} name=${MOOD[row.mood][1]} label=${MOOD[row.mood][2]} /></span></button>`)}</div>`
  : html`<p class="muted">${person.bag_known ? 'Других подходящих подарков в сумке нет.' : 'Содержимое сумки пока неизвестно. Добавьте её снимок или отметьте предметы вручную.'}</p>`}<//>`

const Makes = ({ person }) => person.makes.length > 0 && html`<${Card} title="Приготовить или изготовить">${person.makes.map(row => html`<div class="neighbors-make" key=${row.item.id}>
    <${Item} item=${row.item} name=${false} mark=${MOOD[row.mood][1]} /><div class="stack tight"><div class="row between wrap"><h3>${row.item.ru}</h3>${row.ok ? html`<${Badge} tone="leaf" icon="check">всё есть<//>` : html`<${Badge}>${row.slots.some(slot => slot.have == null) ? 'отмечено не всё' : row.missing ? `не хватает ${num(row.missing)}` : row.dish ? 'продукты есть' : 'материалы есть'}<//>`}</div>
      <span class="muted small">${row.note || row.why}</span>
      <div class="row wrap" style="gap:6px">${row.slots.map(slot => html`<span class=${cls('neighbors-portion', slot.have != null && slot.have < slot.need && 'short')}><${Art} item=${slot.item} size=${24} />${slot.label} ${slot.have == null ? '?' : num(slot.have)}/${num(slot.need)}</span>`)}</div>
      ${row.ok && !person.today.done.gift && !person.memo && person.home && html`<div><${Button} small onClick=${() => give(person, row.item.id, true)}>${byHand(row.dish)}<//></div>`}</div></div>`)}<//>`

const Tastes = ({ person }) => html`<${Card} title="Вкусы" class="neighbors-tastes"><div class="stack tight"><${Badge} tone="berry" icon="heart">Обожает<//>${person.loved.map(row => html`<${ItemRow} key=${row.item.id} item=${row.item} note=${row.where}>
      <span class=${cls('strong', !row.qty && 'muted')} title="В сумке">${row.qty == null ? '?' : num(row.qty)}</span><//>`)}</div>
    <div class="stack tight"><${Badge} tone="leaf" icon="thumbs-up">Нравится<//><p>${person.liked.join(', ')}</p>
      ${person.liked_have.length > 0 && html`<div class="tiles" style="--tile:58px">${person.liked_have.map(row => html`<${Item} key=${row.item.id} item=${row.item} qty=${row.qty} name=${false} />`)}</div>`}</div>
    ${person.disliked.length > 0 && html`<div class="stack tight"><${Badge} icon="prohibit">Вернёт обратно<//><p>${person.disliked.join(', ')}</p></div>`}<//>`

const Now = ({ person }) => html`<${Card} title="Чем может быть занят${person.she ? 'а' : ''} сейчас" icon="clock">${person.pastimes.map(row => html`<div class="neighbors-now" key=${row.name}><span class="strong">${row.name}</span><span class="muted small">${[row.often.toLowerCase(), row.hours].filter(Boolean).join(', ')}</span>
    ${row.weather && html`<span class="muted small">Погода: ${row.weather.toLowerCase()}</span>`}</div>`)}
  <p class="muted small">${person.pastimes.length ? `Это склонности для ${person.hour}:00 по серверу, а не расписание. Точное место игра не сообщает.` : 'О занятиях в этот час источники ничего не говорят.'}</p><//>`

const Asking = ({ person }) => {
  const { request, request_blocked: blocked, request_why: why, done } = person.today
  return html`<${Card} title="Просьба" icon="clipboard-text">${request ? html`<div class="strong">${request}</div>
      <span class="muted small">${done.request ? 'Выполнена.' : blocked ? `${blocked}. Недостающее уже в общем списке покупок.` : `${why.join('. ')}.`}</span>
      <div class="row wrap">${!done.request && !blocked && html`<${Button} small kind="leaf" icon="check" onClick=${() => toggle(person, 'request')}>Выполнено<//>`}
        <${Button} small kind="ghost" onClick=${() => askRequest(person)}>${done.request ? 'Попросили ещё' : 'Просьба другая'}<//></div>`
    : html`<p class="muted small">Если в разговоре о чём-то попросят, отметьте здесь. Просьбы случайные, за них растёт доверие.</p><div><${Button} small icon="plus" onClick=${() => askRequest(person)}>Выбрать просьбу<//></div>`}<//>`
}

function Ladder({ person }) {
  const [all, show] = useState(false)
  const bond = person.bond || 0
  const rows = all ? person.levels : person.levels.filter(row => row.level > bond).slice(0, 2).concat(person.levels.filter(row => row.level > bond + 2 && (row.own.length || row.items.length)))
  return html`<${Card} title="Что откроет доверие" icon="heart"><p>${person.payoff}</p>
    <ol class="neighbors-levels">${rows.map(row => html`<li key=${row.level} class=${cls(row.level <= bond && 'done')}><b>${row.level}</b><div class="stack tight"><span class="strong">${[...row.own.map(own => own.name), row.name].join(', ')}</span>
      <span class="muted small">${row.own.length ? row.own.map(own => own.text).join('. ') : row.text}</span>${row.memo && row.level > bond && html`<span class="small neighbors-memo"><${Icon} name="notebook" /> ${row.level === 2 ? row.memo : `Задание «${row.memo}»`}</span>`}
      ${row.items.length > 0 && html`<div class="row" style="gap:8px">${row.items.map(item => html`<div style="width:62px" key=${item.id}><${Item} item=${item} name=${false} /></div>`)}</div>`}</div></li>`)}</ol>
    <div class="row between"><${Button} small kind="ghost" icon=${all ? 'caret-up' : 'caret-down'} onClick=${() => show(!all)}>${all ? 'Только главное' : 'Все уровни'}<//><${Fact} id="bond.unlocks" /></div><//>`
}

const About = ({ person }) => html`<${Card} flat title=${person.service ? person.service.title : 'Особая услуга'} icon="star">
  ${person.service ? html`<p>${person.service.text}</p>` : html`<p class="muted">Об особой услуге источники ничего не говорят.</p>`}
  ${person.service && html`<div><${Fact} id=${person.service.id} /></div>`}
  <div class="stack tight small">${person.skills.expert && html`<span><span class="muted">В поездке мастер:</span> ${person.skills.expert.toLowerCase()}</span>`}${person.skills.enthusiast && html`<span><span class="muted">Любитель:</span> ${person.skills.enthusiast.toLowerCase()}</span>`}
    ${person.skills.weak && html`<span><span class="muted">Не станет делать:</span> ${person.skills.weak.toLowerCase()}</span>`}</div>
  ${person.about && html`<p class="muted small">${person.about}</p>`}${person.link && html`<p class="small"><${Out} href=${person.link}>Страница на Miracle Parade<//></p>`}<//>`

function Profile({ id }) {
  const state = useApi('/neighbors/person?id=' + encodeURIComponent(id))
  return html`<div class="page"><${Load} from=${state}>${person => html`
    <header class="neighbors-head"><${Person} person=${person} size=${116} /><div class="stack grow"><a class="neighbors-back" href="#/neighbors"><${Icon} name="arrow-left" /> Все соседи</a>
        <div class="row wrap"><h1>${person.ru}</h1>${person.role && html`<${Badge}>${person.role}<//>`}${person.birthday && html`<${Badge} tone=${person.today.birthday_today ? 'sun' : null} icon="cake">${person.birthday.day} ${MONTHS[person.birthday.month - 1]}<//>`}</div>
        <${Bond} person=${person} large />
        <div class="row wrap" style="gap:18px"><${Switch} on=${person.home} onChange=${on => act('/neighbors/home', { id: person.id, on }, on ? 'Живёт на планете' : 'Не живёт на планете')}>Живёт у меня<//>
          ${person.bond !== 8 && html`<${Switch} on=${person.memo} onChange=${on => act('/neighbors/memo', { id: person.id, on }, on ? 'Сначала задание, потом подарки' : 'Отметка снята')}>Шкала полна, ждёт задания<//>`}</div></div></header>
    ${person.home && html`<${Steps} person=${person} />`}
    <div class="split"><div class="stack loose">${person.meeting && html`<${Card} title="Как познакомиться и позвать к себе" icon="map-pin"><${Path} steps=${person.meeting.steps} />${person.meeting.seasonal && html`<p class="muted small">Это сосед Снежного сезона. Две встречи до конца сезона позволят звать и потом. <${Fact} id="neighbors.seasonal" short /></p>`}<//>`}
        <${TodayGift} person=${person} />${person.home && !person.memo && html`<${Others} person=${person} />`}<${Makes} person=${person} /><${Tastes} person=${person} /></div>
      <div class="stack loose neighbors-side">${person.home && html`<${Asking} person=${person} /><${Now} person=${person} />`}<${Ladder} person=${person} /><${About} person=${person} /></div></div>`}<//></div>`
}

export default function Neighbors({ args }) {
  return args[0]?.startsWith('neighbor.') ? html`<${Profile} id=${args[0]} key=${args[0]} />` : html`<${List} focus=${args[0] === 'dinner'} wish=${args[1]} />`
}
