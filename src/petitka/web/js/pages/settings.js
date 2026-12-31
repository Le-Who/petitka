// Настройки: игра, вид, снимки, копии, история, справочник.
import { html, useState, useApi, useJob, Load, Page, Card, Segments, Button, Switch, Stepper, Icon, Badge, Bar, Out, act, post, upload, download, toast,
  confirm, openSheet, openFact, ago, date, time, num, count, left, serverTime, useNow, useEffect, useRef, get } from '../kit.js'
import { voiceSearch } from '../voice.js'
import { useDesktop, PanelOptions } from '../panel.js'

const save = (fields, text = null) => act('/settings/save', fields, text)
const Line = ({ title, note, children }) => html`<div class="set-line"><div><div class="strong">${title}</div>${note && html`<div class="muted small">${note}</div>`}</div><div class="row wrap" style="justify-content:flex-end">${children}</div></div>`

export function JobLine({ job }) {
  if (!job) return null
  if (job.running) return html`<div class="stack tight"><${Bar} value=${job.part} label=${job.title} /><span class="muted small">${job.text}</span></div>`
  return job.error ? html`<p class="small" style="color:var(--berry)"><${Icon} name="warning-circle" /> ${job.error}</p>` : null
}

function History() {
  const state = useApi('/settings/history')
  return html`<${Load} from=${state}>${data => data.rows.length === 0 ? html`<p class="muted">Изменений пока не было.</p>` : html`<div class="stack">${data.rows.map(row => html`<div class="set-line" key=${row.id}>
    <div><div class=${row.undone_at ? 'muted' : 'strong'}>${row.label}</div><div class="muted small">${row.source}, ${ago(row.at)}${row.count > 1 ? `, ${count(row.count, 'запись', 'записи', 'записей')}` : ''}</div></div>
    ${row.undone_at ? html`<${Badge}>отменено<//>` : html`<${Button} small kind="ghost" icon="arrow-counter-clockwise" onClick=${() => act('/today/undo', { change_id: row.id }, 'Отменено')}>Отменить<//>`}</div>`)}</div>`}<//>`
}

function Facts() {
  const state = useApi('/today/facts')
  const names = { time: 'Время', neighbors: 'Соседи', kitchen: 'Кухня', travel: 'Экспедиции', collections: 'Коллекции', flowers: 'Цветы', farm: 'Огород', import: 'Данные' }
  const marks = { confirmed: ['seal-check', 'leaf'], reported: ['seal-question', 'sun'], disputed: ['seal-warning', 'sun'], unknown: ['question', 'berry'] }
  return html`<p class="muted">Правила игры, на которых держатся советы. Зелёные подтверждены, жёлтые известны по одному источнику или спорны, красных никто не раскрыл.</p>
    <${Load} from=${state}>${book => Object.entries(names).map(([key, title]) => {
      const rows = Object.values(book.facts).filter(fact => fact.module === key)
      return rows.length > 0 && html`<div class="stack tight" key=${key}><h3>${title}</h3>${rows.map(fact => html`<button type="button" class="item-row" key=${fact.id} onClick=${() => openFact(fact)}><${Badge} tone=${marks[fact.status][1]} icon=${marks[fact.status][0]}><//><span class="grow">${fact.title}</span></button>`)}</div>`
    })}<//>`
}

function Hotkey({ hotkey, target, reload }) {
  const [catching, setCatching] = useState(false)
  const box = useRef()
  useEffect(() => { catching && box.current?.focus() }, [catching])
  const press = async event => {
    event.preventDefault()
    if (event.key === 'Escape') return setCatching(false)
    if (['Control', 'Shift', 'Alt', 'Meta'].includes(event.key)) return
    const key = event.code.replace(/^(Key|Digit)/, '').toLowerCase()
    const text = [event.ctrlKey && 'ctrl', event.altKey && 'alt', event.shiftKey && 'shift', key].filter(Boolean).join('+')
    setCatching(false)
    await act('/desktop/hotkey', { hotkey: text, target }, 'Сочетание сохранено')
    reload()
  }
  return html`<span class="set-keys">${(hotkey || '').split('+').map(key => html`<kbd key=${key}>${key.toUpperCase()}</kbd>`)}</span>
    ${catching ? html`<button type="button" class="btn small main" ref=${box} onKeyDown=${press} onBlur=${() => setCatching(false)}>Нажмите новое сочетание</button>` : html`<${Button} small onClick=${() => setCatching(true)}>Изменить<//>`}`
}

function Capture() {
  const state = useDesktop()
  if (state.error) return html`<${Load} from=${state} />`
  if (!state.data?.available) return null
  const { data, reload } = state
  const run = async (path, body, text) => { await act(path, body, text); reload() }
  const toggle = () => act('/desktop/compact', { show: !data.compact }, null)
  return html`<${Card} title="Панель рядом с игрой" icon="picture-in-picture"
    aside=${html`<${Button} small kind=${data.compact ? 'soft' : 'main'} onClick=${toggle}>${data.compact ? 'Закрыть' : 'Открыть'}<//>`}>
    <${Line} title="Показать или скрыть" note=${data.panel_error || 'Сочетание работает и в игре. Открытый раздел сохранится.'}>
      <${Hotkey} target="panel" hotkey=${data.panel_hotkey} reload=${reload} /><//>
    <${PanelOptions} desktop=${data} />
    <p class="muted small">${data.buttons
      ? 'При 100% между кнопками видна игра. Нажатия проходят сквозь фон при любой прозрачности.'
      : 'Включите «Только кнопки», чтобы сделать фон прозрачным. В обычном режиме можно изменить размер окна.'}</p>
  <//><${Card} title="Во время игры" icon="game-controller">
    <${Line} title="Снимок по клавише" note=${data.error || 'Снимок сразу попадает в импорт, игра не сворачивается.'}><${Hotkey} hotkey=${data.hotkey} reload=${reload} /><//>
    <${Line} title="Область снимка" note=${data.region ? 'Снимается выбранная часть окна игры.' : 'Снимается всё окно игры.'}>
      ${data.region && html`<${Button} small kind="ghost" onClick=${() => run('/desktop/region', { action: 'clear' }, 'Снова снимается всё окно')}>Всё окно<//>`}<${Button} small icon="selection" onClick=${() => run('/desktop/region', { action: 'select' }, null)}>Выбрать<//><//>
    <${Line} title="Ярлык" note="Чтобы запускать Петитку с рабочего стола."><${Button} small icon="app-window" onClick=${() => act('/desktop/shortcut', { place: 'desktop' }, 'Ярлык на рабочем столе')}>Создать<//><//><//>`
}

function Speech() {
  const [ready, set] = useState(null)
  useEffect(() => { get('/voice/status').then(result => set(result.ready), () => set(false)) }, [])
  const install = async () => { if (await act('/voice/prepare', {}, 'Диктовка готова')) set(true) }
  return html`<${Card} title="Голосовой ввод" icon="microphone">
    <${Line} title="Telegram TinyASR" note=${ready ? 'Готово к работе без интернета. Записи не сохраняются.' : 'Модель занимает 35 МБ. Речь обрабатывается на компьютере.'}>
      ${ready ? html`<${Button} small icon="microphone" onClick=${voiceSearch}>Попробовать<//>`
        : html`<${Button} small icon="cloud-arrow-down" disabled=${ready === null} onClick=${install}>Скачать<//>`}<//>
    <p class="small muted">Нажмите микрофон рядом с полем или <kbd>Alt</kbd> + <kbd>M</kbd>. Для количества сначала нажмите на число. Вне поля назовите предмет или скажите «открой рынок».</p>
  <//>`
}

function Reminders({ settings }) {
  return html`<${Card} title="Уведомления и цены" icon="bell">
    <${Switch} on=${settings.notify_codes} onChange=${notify_codes => save({ notify_codes })}>Новые промокоды<//>
    <${Switch} on=${settings.notify_season} onChange=${notify_season => save({ notify_season })}>Кого ещё успеть поймать<//>
    <p class="small muted">Петитка проверяет коды каждые 4 часа и напоминает о существах за неделю и за сутки до смены сезона. Окно можно свернуть.</p>
    <${Switch} on=${settings.auto_prices} onChange=${auto_prices => save({ auto_prices })}>Собирать цены в фоне<//>
    <p class="small muted">После первого просмотра цен Петитка раз в час записывает цены на вашем сервере, пока программа открыта. На графике видна последняя неделя.</p>
  <//>`
}

function Copies({ data }) {
  const file = useRef()
  const restore = async event => {
    const chosen = event.target.files[0]
    event.target.value = ''
    if (!chosen) return
    try { const answer = await upload('/settings/restore', chosen); toast(`Восстановлено: ${count(answer.records, 'запись', 'записи', 'записей')}`, { undo: answer.change_id }) } catch (error) { toast(error.message, { bad: true }) }
  }
  const old = () => openSheet('Автоматические копии', close => html`<p class="muted">Петитка хранит последние семь ежедневных копий. Перед обновлением или очисткой создаёт отдельную копию.</p>${data.copies.length === 0 && html`<p>Первая копия появится завтра.</p>`}
    ${data.copies.map(copy => html`<${Line} key=${copy.name} title=${copy.name.replace('.petitka', '')} note=${`${date(copy.at)}, ${time(copy.at)}`}><${Button} small onClick=${async () => { if (await act('/settings/restore-copy', { name: copy.name }, 'Копия восстановлена')) close() }}>Вернуть<//><//>`)}`)
  const sample = html`<${Line} title="Пример планеты" note="Посмотреть, как всё выглядит с данными. Ваши записи не меняются."><${Button} small icon="planet" onClick=${() => act('/settings/demo', { on: !data.demo }, null)}>${data.demo ? 'Вернуться к своей' : 'Посмотреть'}<//><//>`
  if (data.demo) return html`<${Card} title="Мои данные" icon="floppy-disk"><p class="muted small">Сейчас открыт пример. Копии, история и очистка появятся, когда вернётесь к своей планете.</p>${sample}<//>`
  return html`<${Card} title="Мои данные" icon="floppy-disk"><p class="muted small">${count(data.records, 'запись', 'записи', 'записей')} на этом компьютере. Никуда не отправляются.</p>
    <${Line} title="Резервная копия" note="Один файл. Его можно перенести на другой компьютер."><${Button} small icon="download-simple" onClick=${() => download('/settings/backup')}>Сохранить<//>
      <${Button} small icon="upload-simple" onClick=${() => file.current.click()}>Восстановить<//><input type="file" accept=".petitka" hidden ref=${file} onChange=${restore} /><//>
    <${Line} title="Автоматические копии" note=${data.copies.length ? `Последняя: ${date(data.copies[0].at)}` : 'Раз в день при запуске'}><${Button} small onClick=${old}>Показать<//><//>
    <${Line} title="История изменений" note="Любую правку и импорт можно отменить."><${Button} small icon="arrow-counter-clockwise" onClick=${() => openSheet('История изменений', () => html`<${History} />`)}>Открыть<//><//>
    ${sample}
    <${Line} title="Начать заново" note="Очистит всё, кроме настроек. Копия сохранится автоматически."><${Button} small kind="danger" onClick=${() => confirm('Очистить все данные?', 'Запасы, соседи, коллекции, участки и цели станут пустыми. Перед этим сохранится копия.', 'Очистить', () => act('/settings/wipe', {}, 'Данные очищены'))}>Очистить<//><//><//>`
}

function Update({ data }) {
  const job = useJob('update')
  const [version, setVersion] = useState(null)
  const title = `Петитка ${data.version}`
  const install = () => post('/settings/install', { install: true }).catch(error => toast(error.message, { bad: true }))
  if (data.can_install) {
    const note = data.demo ? 'Для обновления вернитесь к своей планете.'
      : job?.result?.newer ? 'Перезапускаю Петитку…'
      : job?.result ? 'У вас последняя версия.'
      : 'Если есть новая версия, Петитка сохранит копию записей и перезапустится. Прежняя версия останется в отдельной папке рядом.'
    return html`<${Line} title=${title} note=${note}>
      <${Button} small kind="leaf" icon="arrows-clockwise" busy=${job?.running} disabled=${data.demo || job?.result?.newer} onClick=${install}>Обновить Петитку<//><//>
      <div aria-live="polite"><${JobLine} job=${job} />
        ${data.update_failed && !job && html`<p class="small" style="color:var(--berry)">Не удалось поставить обновление. Сохранена прежняя версия. Закройте другие окна Петитки и попробуйте снова.</p>`}
        ${(job?.error || data.update_failed) && html`<${Out} href="https://github.com/pupa-jupa/dunitka/releases/latest">Открыть выпуск на GitHub<//>`}
      </div>`
  }
  const check = async () => { try { setVersion(await post('/settings/update')) } catch (error) { toast(error.message, { bad: true }) } }
  const note = version ? version.newer ? `Есть версия ${version.latest}.` : 'У вас последняя версия.' : 'Установка в один клик доступна в распакованной версии для Windows.'
  return html`<${Line} title=${title} note=${note}>
    ${version?.newer ? html`<${Button} small kind="leaf" onClick=${() => post('/desktop/open', { url: version.url }).catch(() => open(version.url, '_blank'))}>Скачать<//>` : html`<${Button} small onClick=${check}>Проверить<//>`}<//>`
}

function Book({ data }) {
  const icons = useJob('icons'), catalog = useJob('catalog')
  const start = path => post(path).catch(error => toast(error.message, { bad: true }))
  return html`<${Card} title="Справочник и обновления" icon="book-open-text">
    <${Line} title="Справочник игры" note=${`${count(data.catalog.counts.items, 'предмет', 'предмета', 'предметов')}, данные от ${date(data.catalog.built_at)}. Обновление не меняет ваш прогресс.`}><${Button} small icon="arrows-clockwise" busy=${catalog?.running} onClick=${() => start('/settings/catalog')}>Обновить<//><//><${JobLine} job=${catalog} />
    <${Line} title="Картинки предметов" note=${data.icons.missing ? `Скачано ${num(data.icons.total - data.icons.missing)} из ${num(data.icons.total)}` : 'Все на месте, интернет для них больше не нужен.'}>${data.icons.missing > 0 && html`<${Button} small icon="cloud-arrow-down" busy=${icons?.running} onClick=${() => start('/settings/icons')}>Скачать<//>`}<//><${JobLine} job=${icons} />
    <${Update} data=${data} />
    <${Line} title="Откуда взяты правила" note="Источники и степень уверенности для каждой механики."><${Button} small icon="seal-check" onClick=${() => openSheet('Правила игры', () => html`<${Facts} />`)}>Открыть<//><//>
    <${Line} title="Журнал ошибок" note="Пригодится, если что-то сломалось."><${Button} small onClick=${() => download('/settings/log')}>Сохранить<//><//>
    <p class="muted small">Данные игры: <${Out} href="https://miracleparade.com">Miracle Parade<//>. Часть расчётов: <${Out} href="https://github.com/Wolfsblvt/petit-mcp">petit-mcp<//>. Код Петитки открыт: <${Out} href="https://github.com/Le-Who/petitka">GitHub<//>, лицензия AGPL-3.0. Это неофициальное приложение, оно не связано с HoYoverse.</p><//>`
}

export default function Settings() {
  useNow()
  const state = useApi('/settings/all')
  return html`<${Page} title="Настройки"><${Load} from=${state}>${data => {
    const { settings, clock } = data
    const level = (key, title, note, max) => html`<${Line} title=${title} note=${note}><${Stepper} value=${settings[key]} min=${1} max=${max} label=${title} clear onChange=${value => save({ [key]: value })} /><//>`
    return html`<div class="cols" style="--min:430px">
      <div class="stack loose"><${Card} title="Моя игра" icon="planet">
        <${Line} title="Сервер" note=${`Сейчас там ${serverTime(clock)}, новый день через ${left(clock.next_reset)}`}><select class="input" style="width:auto" aria-label="Сервер" value=${settings.server} onChange=${event => save({ server: event.target.value })}>${data.servers.map(([key, name]) => html`<option value=${key} key=${key}>${name}</option>`)}</select><//>
        ${level('chef_level', 'Уровень повара', 'Какие блюда уже доступны', 10)}${level('farm_level', 'Уровень фермерства', 'Какие сорта урожая открыты', 12)}<//>
        <${Card} title="Вид" icon="paint-brush"><${Line} title="Тема"><${Segments} label="Тема" value=${settings.theme} onChange=${theme => { window.setTheme(theme); save({ theme }) }} options=${[['day', 'День', 'sun'], ['night', 'Ночь', 'moon'], ['auto', 'Как в Windows']]} /><//><//><${Capture} /><${Speech} /></div>
      <div class="stack loose">${data.desktop && html`<${Reminders} settings=${settings} />`}
        <${Copies} data=${data} /><${Book} data=${data} /></div></div>`
  }}<//><//>`
}
