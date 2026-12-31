import { html, useState, useApi, Button, Icon, Bar, Load, NameField, Stepper, act, openSheet, cls } from './kit.js'

export function Pinned({ pin, floating = false }) {
  if (!pin) return null
  const { id, name, current, target, goal } = pin
  const done = current >= target
  const step = step => act('/today/pin/step', { id, step }, null)
  return html`<div class=${cls('pinned', done && 'complete')} data-island=${floating || null}>
    <button type="button" class="pin-edit" title=${name + ' · Изменить цель'} onClick=${editPin}>
      <span class="pin-line"><${Icon} name=${done ? 'check-circle' : 'push-pin'} />
        <span class="clip">${name}</span><b>${current}/${target}</b></span>
      <${Bar} value=${current} max=${target} label=${name} />
    </button>
    ${goal ? html`<${Button} small kind="ghost" title="По данным сумки и коллекции" icon="backpack" onClick=${editPin} />`
      : html`<${Button} small title="Убавить один" icon="minus" disabled=${!current} onClick=${() => step(-1)} />
        <${Button} small kind="main" title="Добавить один" icon="plus" disabled=${done} onClick=${() => step(1)} />`}
  </div>`
}

function Editor({ value, goals, close }) {
  const [name, rename] = useState(value?.name || '')
  const [target, setTarget] = useState(value?.target || 15)
  const [current, setCurrent] = useState(value?.current || 0)
  const save = async body => {
    if (await act('/today/pin', body, null)) close()
  }
  const remove = async () => {
    if (await act('/today/pin/remove', { id: value.id }, 'Цель откреплена')) close()
  }
  return html`<div class="stack pin-form">
    <strong>Название</strong>
    <${NameField} value=${name} onChange=${rename} label="Название цели" placeholder="Например, собрать ракушки" />
    <div class="row wrap between">Сколько нужно
      <${Stepper} value=${target} label="Сколько нужно" min=${1} max=${99999}
        onChange=${n => { setTarget(n); setCurrent(Math.min(n, current)) }} /></div>
    <div class="row wrap between">Уже есть
      <${Stepper} value=${current} label="Уже есть" max=${target} onChange=${setCurrent} /></div>
    <p class="muted small">${value?.goal ? 'Сейчас количество берётся из сумки и коллекции. Сохраните, чтобы считать вручную.' :
      'Кнопки − и + меняют только счётчик. Запасы в сумке останутся прежними.'}</p>
    <div class="row wrap">
      <${Button} kind="main" icon="push-pin" disabled=${!name.trim()} onClick=${() => save({ name, current, target })}>
        ${value?.goal ? 'Считать вручную' : value ? 'Сохранить' : 'Закрепить'}<//>
      ${value && html`<${Button} small kind="ghost" icon="push-pin-slash" onClick=${remove}>Открепить<//>`}
    </div>
    ${goals.length > 0 && html`<h3>Или взять цель из плана</h3>
      <p class="small muted">Прогресс обновится при изменении сумки или отметке о поимке.</p>
      ${goals.map(row => html`<button type="button" class="item-row" key=${row.goal} onClick=${() => save({ goal: row.goal })}>
        <${Icon} name=${row.goal === value?.goal ? 'check-circle' : 'target'} />
        <span class="grow">${row.item.ru}</span><b>× ${row.qty}</b></button>`)}`}
  </div>`
}

function PinSheet({ close }) {
  const plan = useApi('/today/plan')
  return html`<${Load} from=${plan}>${data => html`<${Editor} key=${data.pinned?.id} value=${data.pinned} goals=${data.goals} close=${close} />`}<//>`
}

export function editPin() {
  openSheet('Цель на панели', close => html`<${PinSheet} close=${close} />`)
}
