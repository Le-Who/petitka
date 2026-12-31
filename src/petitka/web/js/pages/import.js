// Импорт: снимки, запись экрана или список, затем проверка черновика и сохранение одним изменением.
import { html, useState, useEffect, useRef, useApi, useJob, listen, post, upload, act, toast, openSheet, openPicker, confirm, cls, num, count, ago, date, time,
  Page, Section, Card, Button, Chip, Segments, Switch, Stepper, Badge, Bar, Icon, Art, Person, Fact, Loading, Load, Mic } from '../kit.js'
import { dictatedList } from '../speech.js'

const token = new URLSearchParams(location.search).get('t') || ''
const ACCEPT = 'image/*,video/*,.mkv,.csv,.txt'
const DOUBTS = {
  collection: 'Подтвердите поимку',
  art: 'Похоже по рисунку. Проверьте поимку',
  memory: 'Вы уже исправляли такое название или рисунок. Проверьте подсказку',
  memory_qty: 'Число из вашего исправления на такой же вырезке',
  icon: 'Похоже сразу на несколько предметов', twins: 'Так называются разные предметы', name: 'Название не совпало точно', grade: 'Непонятно, какой это сорт',
  qty: 'Проверьте число', cut: 'Ячейка обрезана краем снимка',  differs: 'В разных местах разные числа', unsure: 'Картинка нечёткая',
}
const KEY_DOUBTS = ['icon', 'twins', 'name', 'grade', 'unsure', 'memory', 'art']
const KIND_NAMES = { stock: 'Сумка', collect: 'Коллекция', neighbor: 'Сосед', recipe: 'Рецепт' }

// Черновик -----------------------------------------------------------------------------------------

function useDraft() {
  const state = useApi('/imports/draft')
  useEffect(() => listen(event => event.type === 'import' && state.reload()), [state.reload])
  return state
}

const edit = (row, fields) => post('/imports/row', { id: row.id, ...fields }).catch(error => toast(error.message, { bad: true }))
const pickItem = (row, extra) => row.kind === 'neighbor' ? openPeople(row) : openPicker({
  kinds: row.kind === 'recipe' ? ['recipe'] : row.kind === 'collect' ? ['critter', 'forage', 'crop', 'item', 'furniture', 'clothing'] : null,
  onPick: item => edit(row, { key: item.id, ...extra }),
})

function openPeople(row) {
  openSheet('Выберите соседа', close => html`<${People} onPick=${person => { close(); edit(row, { key: person.id }) }} />`)
}
function People({ onPick }) {
  const state = useApi('/imports/people')
  return html`<${Load} from=${state}>${data => html`<div class="import-people">${data.people.map(person => html`
    <button type="button" class="item-row" key=${person.id} onClick=${() => onPick(person)}><${Person} person=${person} size=${40} />${person.ru}</button>`)}</div>`}<//>`
}

function valueText(kind, data) {
  if (!data) return 'неизвестно'
  if (kind === 'stock') return data.qty == null ? '?' : num(data.qty)
  if (kind === 'recipe') return data.known ? 'рецепт открыт' : 'рецепт не открыт'
  if (kind === 'neighbor') return [data.home === true && 'живёт у вас', data.home === false && 'не живёт у вас', data.bond && `доверие ${data.bond}`, data.memo && 'ждёт задания доверия'].filter(Boolean).join(', ') || 'без подробностей'
  return [data.caught === true && 'найдено', data.caught === false && 'не найдено', data.donated === true && 'отдано Морзу', data.donated === false && 'не отдано Морзу',
    data.stars && count(data.stars, 'звезда', 'звезды', 'звёзд')].filter(Boolean).join(', ') || 'без подробностей'
}
const nowValue = row => row.kind === 'stock' ? { qty: row.qty } : row.fields
function changeText(row) {
  const next = valueText(row.kind, nowValue(row))
  if (row.state === 'same') return next
  if (row.kind !== 'stock') return next
  return row.was ? `было ${valueText('stock', row.was)}, стало ${next}` : `стало ${next}, раньше неизвестно`
}

const Picture = ({ row }) => !row.item ? html`<span class="item-dot"><${Icon} name="question" size="22px" /></span>`
  : row.kind === 'neighbor' ? html`<${Person} person=${row.item} size=${44} />`
  : html`<span class=${cls('item-dot', 'q' + (row.item.rarity || 1))}><${Art} item=${row.item} /></span>`
const Crop = ({ row }) => row.crop
  ? html`<img class="import-crop" src=${`/api/imports/crop?id=${row.id}&t=${encodeURIComponent(token)}`} alt="Вырезка со снимка" loading="lazy" />`
  : html`<span class="import-crop import-quote">${row.text ? `«${row.text}»` : html`<${Icon} name="note" size="24px" />`}</span>`

/** У тёзок рядом английское имя, иначе их не различить. */
const fullName = (row, item) => row.doubts.includes('twins') ? `${item.ru} (${item.en})` : item.ru
const reasons = row => row.doubts.map(code => code === 'qty' && row.kind === 'neighbor' ? 'Уровень доверия не прочитался' : code === 'qty' && row.qty == null ? 'Число не прочиталось' : DOUBTS[code] || DOUBTS.unsure).join('. ')

/** Сомнительная строка: вырезка, догадка и всё нужное, чтобы исправить её одним нажатием. */
function Doubt({ row }) {
  const [qty, set] = useState(row.qty)
  useEffect(() => set(row.qty), [row.qty])
  const stock = row.kind === 'stock', typed = stock && qty != null && qty !== row.qty ? { qty } : {}
  const ready = row.item && (!stock || qty != null)
  const { caption } = row
  const learned = row.doubts.some(code => code === 'memory' || code === 'memory_qty')
  return html`<article class=${cls('card import-doubt', caption && 'import-caption', learned && 'import-learned')}>
    <${Crop} row=${row} />
    <div class="stack tight import-guess">
      <div class="row"><${Picture} row=${row} /><div class="grow"><h3>${row.item ? fullName(row, row.item) : 'Предмет не узнан'}</h3>
        ${!caption && html`<span class="small import-reason">${reasons(row)}</span>`}</div></div>
      <div class="row wrap import-options">
        ${(row.doubts.some(code => KEY_DOUBTS.includes(code)) ? row.candidates.slice(0, 3) : []).map(option => html`<button type="button" class="import-candidate" key=${option.key} onClick=${() => edit(row, { key: option.key, ...typed })}>
          ${row.kind === 'neighbor' ? html`<${Person} person=${option.item} size=${26} />` : html`<${Art} item=${option.item} size=${26} />`}<span>${fullName(row, option.item)}</span></button>`)}
        <${Button} small kind="ghost" icon="magnifying-glass" onClick=${() => pickItem(row, typed)}>${caption ? 'Исправить' : row.item ? 'Другой предмет' : 'Найти предмет'}<//>
      </div>
    </div>
    <div class="import-answer">
      ${stock ? html`<${Stepper} value=${qty} onChange=${set} max=${99999} label=${`Количество: ${row.item?.ru || 'предмет не узнан'}`} />` : !caption && html`<span class="small muted">${valueText(row.kind, row.fields)}</span>`}
      ${row.options.length > 1 && html`<div class="row wrap import-numbers">${row.options.map(option => html`<${Chip} key=${option} on=${qty === option} onClick=${() => edit(row, { qty: option })}>${num(option)}<//>`)}</div>`}
      <div class="row import-buttons"><${Button} small kind="leaf" icon="check" disabled=${!ready} onClick=${() => edit(row, stock ? { qty, ok: true } : { ok: true })}>Верно<//>
        <${Button} small kind="ghost" icon="sliders-horizontal" title="Изменить подробнее" onClick=${() => openRow(row)} />
        <${Button} small kind="ghost" icon="x" title="Не записывать" onClick=${() => edit(row, { dropped: true })} /></div>
    </div></article>`
}

const openRow = row => openSheet('Поправить строку', close => html`<${RowSheet} id=${row.id} close=${close} />`)
/** Правка любой строки: предмет, число, куда записать. */
function RowSheet({ id, close }) {
  const state = useDraft()
  const row = state.data?.rows.find(row => row.id === id)
  if (!state.data) return html`<${Loading} />`
  if (!row) return html`<p class="muted">Эта строка объединилась с другой.</p>`
  const field = (name, value) => edit(row, { fields: { [name]: value } })
  return html`<div class="row"><${Crop} row=${row} /><div class="stack tight grow"><h3>${row.item?.ru || 'Предмет не узнан'}</h3>
      <span class="small muted">${row.source}, ${ago(row.at)}</span><span class="small muted">В Петитке сейчас: ${valueText(row.kind, row.was)}</span></div></div>
    <${Button} icon="magnifying-glass" onClick=${() => pickItem(row)}>${row.kind === 'neighbor' ? 'Выбрать соседа' : row.item ? 'Это другой предмет' : 'Найти предмет'}<//>
    <div class="stack tight"><h3>Куда записать</h3><${Segments} label="Куда записать" value=${row.kind} options=${Object.entries(KIND_NAMES)} onChange=${kind => edit(row, { kind })} /></div>
    ${row.kind === 'stock' && html`<div class="stack tight"><h3>Сколько в сумке</h3><span><${Stepper} value=${row.qty} max=${99999} onChange=${qty => edit(row, { qty })} /></span></div>`}
    ${row.kind === 'collect' && html`<div class="stack tight"><${Switch} on=${row.fields.caught} onChange=${on => field('caught', on)}>Найдено<//>
      <${Switch} on=${row.fields.donated} onChange=${on => field('donated', on)}>Отдано Морзу<//></div>`}
    ${row.kind === 'neighbor' && html`<div class="stack tight"><${Switch} on=${row.fields.home} onChange=${on => field('home', on)}>Живёт на моей планете<//>
      <div class="row between"><span>Уровень доверия</span><${Stepper} value=${row.fields.bond ?? null} min=${1} max=${8} label="Уровень доверия" onChange=${bond => field('bond', bond)} /></div></div>`}
    <hr class="divider" /><div class="row wrap"><${Button} kind="leaf" icon="check" disabled=${!row.item || (row.kind === 'stock' && row.qty == null)} onClick=${() => edit(row, { ok: true }).then(close)}>Готово<//>
      <${Button} kind="ghost" icon="trash" onClick=${() => edit(row, { dropped: true }).then(close)}>Не записывать<//></div>`
}

const Cell = ({ row, note, onClick, children }) => html`<div class="import-cell"><button type="button" class="item-row grow" onClick=${onClick || (() => openRow(row))}>
  <${Picture} row=${row} /><span class="grow"><span class="strong import-name">${row.item?.ru || row.text || 'Предмет не узнан'}</span><span class="small muted">${note}</span></span></button>${children}</div>`

const Fold = ({ title, note, open, children }) => html`<details class="card import-fold" open=${open}><summary><${Icon} name="caret-right" /><h2>${title}</h2>${note && html`<span class="small muted">${note}</span>`}</summary>
  <div class="import-grid">${children}</div></details>`

const discard = () => confirm('Удалить черновик?', 'Снимки и правки в нём пропадут. Записанные раньше данные не изменятся.', 'Удалить',
  () => act('/imports/discard', {}, 'Черновик удалён'))

function Compare({ pairs }) {
  const [picked, pick] = useState('')
  const [preview, show] = useState(false)
  const keyOf = pair => pair.id + ':' + pair.kind
  const pair = pairs.find(p => keyOf(p) === picked) || pairs[0]
  if (!pair) return null
  const { changes, kind } = pair
  const visible = changes.filter(item => item.now && item.box?.length === 4)
  const stamp = at => `${date(at)}, ${time(at)}`
  const label = p => `${KIND_NAMES[p.kind]} · ${p.name} · ${stamp(p.at)}`
  return html`<div class="card import-compare">
    <div class="row wrap between">
      <h2>С прошлого снимка</h2>
      ${pairs.length > 1 ? html`<select class="input" aria-label="Какие снимки сравнить" value=${keyOf(pair)} onChange=${e => pick(e.target.value)}>
        ${pairs.map((p, index) => html`<option key=${keyOf(p)} value=${keyOf(p)}>${pairs.length - index}. ${label(p)}</option>`)}</select>`
        : html`<b>${label(pair)}</b>`}
    </div>
    <p class="small muted">Сравнение с ${pair.previous ? `«${pair.previous}»` : 'сохранённым снимком'} от ${stamp(pair.previous_at)}. ${changes.length ? 'Показаны данные черновика. То, что вышло из кадра, не списывается.' : 'Среди распознанных позиций изменений нет.'}</p>
    ${!!changes.length && html`<div class="import-deltas">${changes.map(item => {
      const { was, now } = item
      return html`<div key=${item.key} class=${cls('import-delta', !was ? 'added' : !now ? 'absent' : 'different')}>
        <b>${item.name}</b>
        <span class="small">${!was ? (kind === 'collect' ? 'Появилось в кадре' : `В кадре · ${valueText(kind, now)}`) : !now ? 'Не видно на новом снимке' : `${valueText(kind, was)} → ${valueText(kind, now)}`}</span>
      </div>`
    })}</div>`}
    ${!!visible.length && html`<div><${Button} small kind="ghost" icon="images" aria-expanded=${preview} onClick=${() => show(!preview)}>${preview ? 'Скрыть снимок' : 'Подсветить на снимке'}<//></div>`}
    ${preview && !!visible.length && html`<div class="import-preview">
      <img src=${`/api/imports/preview?id=${pair.id}&t=${encodeURIComponent(token)}`} alt="Новый снимок с подсветкой распознанных изменений" />
      ${visible.map(({ key, name, was, box: [left, top, width, height] }) => html`<span key=${key} title=${name}
        class=${was ? 'different' : 'added'} style=${{ left: left + '%', top: top + '%', width: width + '%', height: height + '%' }} />`)}
    </div>`}
  </div>`
}

function Review({ draft, sending }) {
  const [saving, setSaving] = useState(false)
  const group = (...states) => draft.rows.filter(row => states.includes(row.state))
  const doubts = group('doubt'), held = group('newer', 'less'), changes = group('new', 'change'), same = group('same'), dropped = group('dropped')
  const captions = doubts.length > 0 && doubts.every(row => row.caption)
  const confirmCaptions = () => act('/imports/confirm-captions', { ids: doubts.map(row => row.id) }, null)
  const save = async () => {
    setSaving(true)
    try {
      const answer = await post('/imports/apply')
      const skipped = answer.left.doubt + answer.left.held
      toast((answer.saved ? `Записано: ${num(answer.saved)}.` : 'Всё уже было записано.') + (skipped ? ` Осталось как было: ${num(skipped)}.` : ''), { undo: answer.change_id, link: ['#/today', 'К плану'] })
    } catch (error) {
      toast(error.message, { bad: true })
    } finally {
      setSaving(false)
    }
  }
  const failed = draft.pictures.filter(picture => picture.status === 'failed' || (picture.status === 'read' && !picture.found))
  const hints = [...new Set(draft.pictures.filter(picture => picture.found && picture.note).map(picture => picture.note))]
  return html`
    ${failed.length > 0 && html`<${Card} tone="berry" icon="warning-circle" title=${`Не прочитано: ${count(failed.length, 'файл', 'файла', 'файлов')}`}
      aside=${html`<${Button} small icon="arrows-clockwise" disabled=${draft.reading || sending} onClick=${() => act('/imports/reread', {}, null)}>Прочитать заново<//>`}>
      <ul class="import-plain">${failed.map(picture => html`<li key=${picture.id}>${picture.name}: ${picture.error || picture.note || 'Знакомых предметов не нашлось.'}</li>`)}</ul><//>`}
    ${hints.length > 0 && html`<div class="card flat import-hints">${hints.map(hint => html`<div class="row" key=${hint}><${Icon} name="lightbulb" size="20px" /><span>${hint}</span></div>`)}</div>`}
    <${Compare} pairs=${draft.comparisons} />
    ${doubts.length > 0 && html`<${Section} title=${`Проверьте ${count(doubts.length, 'строку', 'строки', 'строк')}`}
      note=${captions ? 'Слева подпись на снимке, рядом название в игре.' : `${doubts.some(row => row.crop) ? 'Слева кусочек снимка' : 'Слева строка из списка'}, рядом догадка. Если не проверить, прежнее значение не изменится.`}
      aside=${captions && doubts.length > 1 && html`<${Button} small icon="check" disabled=${draft.reading} onClick=${confirmCaptions}>Подтвердить все<//>`}>
      <div class="stack">${doubts.map(row => html`<${Doubt} key=${row.id} row=${row} />`)}</div><//>`}
    ${held.length > 0 && html`<${Section} title="Оставим как есть" note="Снимок похож на старый. Если прав всё же он, возьмите значение с него.">
      <div class="card"><div class="import-held">${held.map(row => html`<${Cell} key=${row.id} row=${row} note=${`${row.state === 'newer' ? `изменено ${ago(row.was_at)}, позже снимка` : 'на снимке меньше, чем уже достигнуто'}: ${valueText(row.kind, row.was)}`}>
        <${Button} small onClick=${() => edit(row, { forced: true })}>${`Взять со снимка: ${valueText(row.kind, nowValue(row))}`}<//><//>`)}</div></div><//>`}
    ${changes.length > 0 && html`<${Fold} title=${`Запишется: ${num(changes.length)}`} note="Нажмите на предмет, чтобы поправить" open=${true}>${changes.map(row => html`<${Cell} key=${row.id} row=${row} note=${changeText(row)}>
      <${Button} small kind="ghost" icon="x" title=${`Не записывать: ${row.item.ru}`} onClick=${() => edit(row, { dropped: true })} /><//>`)}<//>`}
    ${same.length > 0 && html`<${Fold} title=${`Без изменений: ${num(same.length)}`} note="Совпало с тем, что уже записано">${same.map(row => html`<${Cell} key=${row.id} row=${row} note=${changeText(row)} />`)}<//>`}
    ${dropped.length > 0 && html`<${Fold} title=${`Не записывать: ${num(dropped.length)}`} note="Нажмите, чтобы вернуть">${dropped.map(row => html`<${Cell} key=${row.id} row=${row} note=${valueText(row.kind, nowValue(row))} onClick=${() => edit(row, { dropped: false })} />`)}<//>`}
    <div class="import-bar"><div class="grow"><b>${changes.length ? `Запишется ${count(changes.length, 'строка', 'строки', 'строк')}` : same.length ? 'Всё совпадает с записанным' : 'Пока записывать нечего'}</b>
        ${doubts.length > 0 && html`<span class="small muted">Без проверки ${count(doubts.length, 'строка останется', 'строки останутся', 'строк останется')} как было</span>`}</div>
      <${Button} kind="ghost" icon="trash" disabled=${sending} onClick=${discard}>Удалить<//>
      <${Button} kind="main" icon="check" busy=${saving} disabled=${sending || draft.reading || !(changes.length + same.length)} onClick=${save}>${changes.length || !same.length ? 'Сохранить' : 'Готово'}<//></div>`
}

// Добавление -------------------------------------------------------------------------------------------

/** Отправляет файлы по очереди, чтобы десятки снимков не мешали пользоваться приложением. */
const screenshot = name => /\.(png|jpe?g|webp|bmp|tiff?)$/i.test(name)
const ordered = files => files.sort((a, b) => a.lastModified - b.lastModified || a.name.localeCompare(b.name, 'ru', { numeric: true }))

function useSender(draft) {
  const [left, setLeft] = useState(0)
  const queue = useRef(Promise.resolve())
  const active = useRef(draft)
  active.current = draft
  const send = (files, pasted = false) => {
    const current = active.current
    if (!current || !files.length) return
    const images = files.every(file => screenshot(file.name))
    const limit = images ? Math.max(0, current.limit - current.pictures.length) : current.limit
    if (!limit) return toast('В черновике нет места. Сначала сохраните снимки.', { bad: true })
    const batch = (images ? ordered(files) : files).slice(-limit)
    setLeft(value => value + batch.length)
    queue.current = queue.current.then(async () => {
      let same = 0, failed = 0, lastError = ''
      for (const file of batch) {
        try {
          if (current.id !== active.current?.id) continue
          const query = new URLSearchParams({ draft: current.id, name: pasted ? 'Снимок из буфера.png' : file.name,
            at: new Date(file.lastModified || Date.now()).toISOString() })
          const answer = await upload('/imports/file?' + query, file)
          if (answer.status === 'same') same++
        } catch (error) {
          failed++
          lastError = error.message
        } finally {
          setLeft(value => value - 1)
        }
      }
      if (current.id !== active.current?.id) return
      if (files.length > 1) {
        const summary = [`Добавлено файлов: ${batch.length - same - failed}`, same && `повторов: ${same}`, failed && `ошибок: ${failed}`,
          files.length > limit && `не поместилось: ${files.length - limit}`].filter(Boolean).join(', ')
        toast(summary + (lastError ? '. ' + lastError : ''), { bad: !!failed })
      } else if (failed) toast(lastError, { bad: true })
      else if (same) toast('Этот снимок уже есть в черновике')
    })
  }
  return [left, send]
}

const sendText = (text, kind = 'stock') => post('/imports/text', { text, kind }).then(() => true, error => { toast(error.message, { bad: true }); return false })

/** Перетаскивание и Ctrl+V работают на всей странице. */
function useDropAndPaste(send) {
  const [over, setOver] = useState(false)
  useEffect(() => {
    let timer
    const drag = event => { event.preventDefault(); setOver(true); clearTimeout(timer); timer = setTimeout(() => setOver(false), 180) }
    const drop = event => { event.preventDefault(); setOver(false); if (event.dataTransfer.files.length) send([...event.dataTransfer.files]) }
    const paste = event => {
      const files = [...event.clipboardData.files], text = event.clipboardData.getData('text')
      if (!files.length && (event.target.closest?.('input, textarea') || !text.trim())) return
      event.preventDefault()
      const field = document.querySelector('.import-text')
      if (files.length) send(files, true)
      else if (field?.dataset.kind === 'collect') { field.focus(); field.setRangeText(text); field.dispatchEvent(new Event('input', { bubbles: true })) }
      else sendText(text)
    }
    const handlers = { dragover: drag, drop, paste }
    for (const [name, handler] of Object.entries(handlers)) addEventListener(name, handler)
    return () => { clearTimeout(timer); for (const [name, handler] of Object.entries(handlers)) removeEventListener(name, handler) }
  }, [])
  return over
}

function FileButton({ send, kind }) {
  const input = useRef()
  const folder = useRef()
  const series = event => {
    const files = [...event.target.files].filter(file => screenshot(file.name) && file.webkitRelativePath.split('/').length <= 2)
    event.target.value = ''
    if (files.length) send(files)
    else toast('В папке нет снимков. Вложенные папки пропускаются.')
  }
  return html`<div class="row wrap import-file-buttons">
    <${Button} kind=${kind} icon="folder-open" onClick=${() => input.current.click()}>Выбрать файлы<//>
    <${Button} kind="soft" icon="images" onClick=${() => folder.current.click()} title="Все снимки выбранной папки, без вложенных папок">Серия из папки<//>
    <input ref=${input} type="file" hidden multiple accept=${ACCEPT} onChange=${event => { send([...event.target.files]); event.target.value = '' }} />
    <input ref=${folder} type="file" hidden multiple webkitdirectory onChange=${series} />
  </div>`
}

/** Только выбранная папка. Файл попадает в очередь, когда его размер и дата перестали меняться. */
function ImportTools({ draft, send }) {
  const [folder, watch] = useState(null)
  const choose = async () => {
    try { watch(await window.showDirectoryPicker({ mode: 'read' })) }
    catch (error) {
      if (error.name !== 'AbortError') toast('Не удалось открыть папку. Для уже готовых снимков нажмите «Серия из папки».', { bad: true })
    }
  }
  useEffect(() => {
    if (!folder) return
    let active = true, timer, previous
    const seen = new Map()
    const scan = async () => {
      try {
        const batch = [], current = new Map()
        for await (const entry of folder.values()) {
          if (!active) return
          if (entry.kind !== 'file' || !screenshot(entry.name)) continue
          if (current.size >= 2000) throw new Error('В папке больше 2 000 снимков. Выберите папку поменьше.')
          const file = await entry.getFile().catch(() => null)
          if (!file?.size) continue
          const stamp = file.lastModified + ':' + file.size
          current.set(file.name, stamp)
          if (!previous) seen.set(file.name, stamp)
          else if (seen.get(file.name) !== stamp && previous.get(file.name) === stamp) {
            seen.set(file.name, stamp)
            batch.push(file)
          }
        }
        if (!active) return
        previous = current
        if (batch.length) send(batch)
        timer = setTimeout(scan, 2000)
      } catch (error) {
        if (!active) return
        watch(null)
        toast(error.name === 'Error' ? error.message : 'Нет доступа к папке. Откройте её заново.', { bad: true })
      }
    }
    scan()
    return () => { active = false; clearTimeout(timer) }
  }, [folder])
  const forget = () => confirm('Забыть исправления?', 'Будущие импорты перестанут предлагать выученные варианты. Черновик и записи о предметах сохранятся.', 'Забыть',
    () => act('/imports/forget', {}, 'Исправления забыты'))
  return html`<div class="import-tools stack tight">
    ${typeof window.showDirectoryPicker === 'function' && html`<div class="row wrap">
      <${Button} small kind=${folder ? 'leaf' : 'soft'} icon="folder-open" onClick=${folder ? () => watch(null) : choose}>${folder ? 'Остановить' : 'Следить за папкой'}<//>
      <span class="small grow">${folder ? `Жду новые снимки в «${folder.name}» до сохранения или выхода из импорта.` : 'Новые снимки будут добавляться сами, пока открыт импорт.'}</span>
    </div>`}
    <div class="row wrap"><span class="small grow">После сохранения Петитка запомнит исправления и предложит их при следующем импорте.</span>
      ${draft.remembered > 0 && html`<${Button} small kind="ghost" disabled=${draft.reading} onClick=${forget}>Забыть исправления<//>`}
    </div>
  </div>`
}

function Hotkey() {
  const { data } = useApi('/desktop/status')
  if (!data?.available || !data.registered) return null
  return html`<p>Прямо в игре нажмите ${data.hotkey.split('+').map((key, index) => html`${index > 0 && ' + '}<kbd>${key[0].toUpperCase() + key.slice(1)}</kbd>`)}, и снимок сам окажется здесь.</p>`
}

function ListForm({ done }) {
  const [text, set] = useState('')
  const [kind, choose] = useState(location.hash === '#/import/creatures' ? 'collect' : 'stock')
  const catches = kind === 'collect'
  const send = async () => { if (await sendText(text, kind)) { set(''); done?.() } }
  return html`<div><${Segments} label="Что в списке" value=${kind} onChange=${choose} options=${[['stock', 'Сумка', 'backpack'], ['collect', 'Поймано', 'butterfly']]} /></div>
    <label class="stack tight"><span class="small muted">${catches ? 'Только названия существ. Количество в сумке и отметки Морза сохранятся.' : 'Названия на русском или английском, число до или после.'}</span>
      <span class="voice-field"><textarea class="input import-text" data-kind=${kind} rows="4" placeholder=${catches ? 'Белый амур, морской ёж' : 'Яблоко 5, рис 14, 3 помидора'} value=${text} onInput=${event => set(event.target.value)}
        onKeyDown=${event => event.key === 'Enter' && event.ctrlKey && text.trim() && send()}></textarea>
        <${Mic} mode=${catches ? 'catches' : 'list'} label=${catches ? 'Список существ' : 'Список предметов'} onText=${phrase => set(old => dictatedList(old, phrase))} /></span></label>
    <div class="row"><${Button} icon="list-checks" disabled=${!text.trim()} onClick=${send}>Разобрать список<//></div>`
}

const Privacy = () => html`<span class="small muted import-privacy"><${Icon} name="lock-simple" />Снимки читаются только на этом компьютере и удаляются, когда вы сохраните или удалите черновик.</span>`

function Zone({ over, send }) {
  return html`<div class="split" style="--side:350px"><div class=${cls('card', 'import-zone', over && 'over')}>
      <span class="import-zone-icon"><${Icon} name="images" /></span>
      <h2>${over ? 'Отпускайте, дальше Петитка сама' : 'Перетащите сюда снимки или запись экрана'}</h2>
      <p class="muted">Серию разберём по времени съёмки, повторы пропустим. Вставить из буфера можно через <kbd>Ctrl</kbd> + <kbd>V</kbd>.</p><${Hotkey} />
      <${FileButton} send=${send} kind="main" /><${Privacy} /></div>
    <${Card} icon="note-pencil" title="Списком или голосом"><${ListForm} /><//></div>`
}

const NoAccount = () => html`<div class="card flat import-account"><${Icon} name="question" size="22px" />
  <p class="small">Из аккаунта HoYoverse сумку не получить: официальный способ её выгрузить не найден. <${Fact} id="import.no-api" /> Карта планеты в HoYoLAB
    показывает соседей и сколько всего открыто, но не сами предметы. <${Fact} id="import.hoyolab-card" /></p></div>`

const SlimZone = ({ over, send }) => html`<div class=${cls('card', 'import-slim', over && 'over')}><${Icon} name="images" size="26px" />
  <div class="stack tight grow"><h3>Добавьте ещё снимки, если нужно</h3><${Privacy} /></div>
  <${FileButton} send=${send} /><${Button} kind="ghost" icon="note-pencil" onClick=${() => openSheet('Список предметов', close => html`<${ListForm} done=${close} />`)}>Списком<//></div>`

function Reading({ job, sending }) {
  if (!sending && !job?.running) return null
  return html`<div class="card import-reading" role="status"><div class="row"><${Icon} name="scan" size="24px" /><b class="grow">${job?.running ? job.text || 'Готовлюсь читать снимки' : 'Добавляю файлы'}</b>
      ${sending > 0 && html`<span class="small muted">в очереди ещё ${count(sending, 'файл', 'файла', 'файлов')}</span>`}</div>
    <${Bar} value=${job?.running ? job.part : 0} label="Чтение снимков" /></div>`
}

/** После загрузки иконок черновик перечитывается сам. */
function IconsNeeded({ draft }) {
  const { data, reload } = useApi('/imports/reader')
  const job = useJob('icons')
  const was = useRef(false)
  useEffect(() => {
    if (was.current && job && !job.running) { reload(); if (draft.pictures.length && !job.error) act('/imports/reread', {}, null) }
    was.current = !!job?.running
  }, [job?.running])
  if (!data || (!data.missing && !data.creatures && !job?.running)) return null
  const catches = draft.pictures.length && draft.pictures.every(p => p.found) && draft.rows.every(row => row.kind === 'collect')
  if (!job?.running && !job?.error && catches) {
    if (!data.creatures) return null
    return html`<div><${Button} small kind="soft" icon="download-simple" disabled=${draft.reading}
      onClick=${() => act('/imports/creatures', {}, null)}>Скачать ещё ${count(data.creatures, 'рисунок', 'рисунка', 'рисунков')} и перечитать снимки<//></div>`
  }
  return html`<${Card} tone="sun" icon="cloud-arrow-down" title="Распознавание по рисункам">
    <p>${data.creatures ? `Для существ без названий осталось скачать ${num(data.creatures)} из ${num(data.creatures_total)} картинок. Названия читаются и без сети.` :
      'Картинки существ уже загружены. Для сумки и книги рецептов можно докачать остальные.'}</p>
    ${!job?.running && html`<div class="row wrap">
      ${data.creatures > 0 && html`<${Button} small icon="download-simple" disabled=${draft.reading} onClick=${() => act('/imports/creatures', {}, null)}>Скачать существ<//>`}
      ${data.missing > 0 && !catches && html`<${Button} small kind=${data.creatures ? 'ghost' : 'soft'} disabled=${draft.reading} onClick=${() => act('/settings/icons', {}, null)}>Все картинки<//>`}
    </div>`}
    ${job?.running && html`<${Bar} value=${job.part} tone="sun" label="Загрузка картинок" />`}${job?.error && html`<p class="small">${job.error}</p>`}<//>`
}

// Что снять заново и прошлые импорты ---------------------------------------------------------------------------

const SCREEN_ICONS = { bag: 'backpack', neighbor: 'users-three', collect: 'butterfly' }

function Stale() {
  const { data } = useApi('/imports/stale')
  if (!data?.screens.length) return null
  return html`<${Section} title="Что стоит снять" note="Чем свежее данные, тем точнее план"><div class="cols" style="--min:300px">${data.screens.map(screen => html`<${Card} key=${screen.id} style=${screen.items.length ? 'grid-column:1/-1' : null} icon=${SCREEN_ICONS[screen.id]} title=${screen.title}>
    <p class="muted">${screen.hint}</p>
    ${screen.people.length > 0 && html`<div class="row wrap">${screen.people.map(person => html`<span class="row" key=${person.id}><${Person} person=${person} size=${36} />${person.ru}</span>`)}</div>`}
    ${screen.items.length > 0 && html`<div class="import-grid">${screen.items.map(({ item, why, at }) => html`<div class="row" key=${item.id}><span class=${cls('item-dot', 'q' + (item.rarity || 1))}><${Art} item=${item} /></span>
      <span class="grow"><span class="strong import-name">${item.ru}</span><span class="small muted">${why}${at && `, ${ago(at)}`}</span></span></div>`)}</div>`}
    ${screen.more > 0 && html`<span class="small muted">и ещё ${num(screen.more)}</span>`}<//>`)}</div><//>`
}

/** Отменяет импорт целиком. Записи, которые изменились уже после него, остаются. */
async function undoImport(row) {
  const answer = await act('/today/undo', { change_id: row.id }, null)
  if (answer) toast(answer.kept.length ? `Импорт отменён. Осталось: ${count(answer.kept.length, 'запись', 'записи', 'записей')}, они изменились позже` : 'Импорт отменён')
}

function History() {
  const { data } = useApi('/imports/history')
  if (!data?.rows.length) return null
  return html`<${Section} title="Прошлые импорты"><div class="card import-history">${data.rows.map(row => html`<div class="row" key=${row.id}>
    <span class="small muted nowrap import-when">${date(row.at)}, ${time(row.at)}</span><span class="grow">${row.text}</span><span class="small muted nowrap">${row.source}</span>
    ${row.undone_at ? html`<${Badge}>отменено<//>` : html`<${Button} small kind="ghost" icon="arrow-counter-clockwise" onClick=${() => undoImport(row)}>Отменить<//>`}</div>`)}</div><//>`
}

// Страница --------------------------------------------------------------------------------------------------

export default function ImportPage() {
  const state = useDraft()
  const [sending, send] = useSender(state.data)
  const over = useDropAndPaste(send)
  const job = useJob(state.data?.job || 'import')
  return html`<${Page} title="Импорт" note="Снимите сумку, названия или рисунки существ. Перед сохранением проверьте черновик.">
    <${Load} from=${state}>${draft => {
      const busy = draft.pictures.length > 0 || draft.rows.length > 0
      return html`${busy ? html`<${SlimZone} over=${over} send=${send} />` : html`<${Zone} over=${over} send=${send} />`}
        <${ImportTools} draft=${draft} key=${draft.id} send=${send} />
        <${IconsNeeded} draft=${draft} /><${Reading} job=${job} sending=${sending} />
        ${busy ? html`<${Review} draft=${draft} sending=${sending > 0} />` : html`<${Stale} /><${NoAccount} /><${History} />`}`
    }}<//><//>`
}
