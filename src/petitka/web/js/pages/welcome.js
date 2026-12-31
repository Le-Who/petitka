// Первый запуск: сервер, соседи, уровни, картинки. Каждый шаг можно пропустить.
import { html, useState, useApi, useJob, Load, Button, Stepper, Person, Segments, act, post, toast, go, cls, num } from '../kit.js'
import { JobLine } from './settings.js'

const STEPS = 4

function People({ people }) {
  const flip = person => act('/today/resident', { id: person.id, home: !person.home }, null)
  return html`<div class="welcome-people">${people.map(person => html`<button type="button" key=${person.id} class=${cls('welcome-person', person.home && 'on')} aria-pressed=${!!person.home} onClick=${() => flip(person)}><${Person} person=${person} size=${72} />${person.ru}</button>`)}</div>`
}

export default function Welcome() {
  const state = useApi('/today/welcome')
  const [step, setStep] = useState(0)
  const icons = useJob('icons')
  const save = fields => act('/settings/save', fields, null)
  const finish = async route => { await save({ onboarded: true }); go(route) }
  const pictures = () => post('/settings/icons').catch(error => toast(error.message, { bad: true }))
  return html`<div class="welcome"><div class="welcome-box"><${Load} from=${state}>${data => {
    const { settings } = data
    const level = (key, title, max) => html`<div class="row between"><span class="strong">${title}</span><${Stepper} value=${settings[key]} min=${1} max=${max} label=${title} clear onChange=${value => save({ [key]: value })} /></div>`
    const screens = [
      () => html`<div class="welcome-top"><img src="/img/app.svg" alt="" /><div class="stack"><h1>Петитка</h1><p class="muted">Помощник для вашей планеты. Помнит соседей, запасы и коллекции и подсказывает, что сегодня полезнее сделать. Всё хранится только на этом компьютере.</p></div></div>
        <div class="card"><h2>На каком сервере вы играете?</h2><p class="muted">От этого зависит начало нового дня. Сейчас на сервере ${data.clock.local.slice(11, 16)}.</p><div><${Segments} label="Сервер" value=${settings.server} onChange=${server => save({ server })} options=${data.servers} /></div></div>`,
      () => html`<div class="stack tight"><h1>Кто живёт на вашей планете?</h1><p class="muted">Нажмите на портреты тех, кто уже переехал. Уровень доверия можно указать позже.</p></div><div class="card"><${People} people=${data.people} /></div>`,
      () => html`<div class="stack tight"><h1>Как далеко вы продвинулись?</h1><p class="muted">Уровни видны в игре в разделах навыков. Не помните, пропустите: советы будут чуть осторожнее.</p></div>
        <div class="card">${level('chef_level', 'Уровень повара', 10)}${level('farm_level', 'Уровень фермерства', 12)}</div>`,
      () => html`<div class="stack tight"><h1>Картинки предметов</h1><p class="muted">Для коллекции достаточно снимка с названиями существ. Чтобы узнавать предметы в сумке и рецепты по значкам, скачайте картинки с Miracle Parade. Потом они будут доступны без интернета.</p></div>
        <div class="card"><div class="row between wrap"><span class="strong">${data.missing ? `Осталось скачать ${num(data.missing)}` : 'Все картинки на месте'}</span>${data.missing > 0 && html`<${Button} icon="cloud-arrow-down" busy=${icons?.running} onClick=${pictures}>Скачать<//>`}</div><${JobLine} job=${icons} />${icons?.running && html`<p class="muted small">Можно идти дальше, загрузка продолжится сама.</p>`}</div>`,
    ]
    const last = step === STEPS - 1
    return html`${screens[step]()}<div class="row between wrap"><div class="welcome-dots" aria-label=${`Шаг ${step + 1} из ${STEPS}`}>${screens.map((_, i) => html`<i key=${i} class=${i <= step ? 'on' : ''}></i>`)}</div>
      <div class="row wrap">${step === 0 ? html`<${Button} kind="ghost" icon="planet" onClick=${() => act('/settings/demo', { on: true }, null)}>Посмотреть пример<//>` : html`<${Button} kind="ghost" onClick=${() => setStep(step - 1)}>Назад<//>`}
        ${last && html`<${Button} onClick=${() => finish('/today')}>Начать без снимка<//>`}<${Button} kind="main" icon=${last ? 'scan' : 'arrow-right'} onClick=${() => last ? finish('/import') : setStep(step + 1)}>${last ? 'Добавить снимок сумки' : 'Дальше'}<//></div></div>`
  }}<//></div></div>`
}
