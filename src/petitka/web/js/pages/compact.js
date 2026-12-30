// Компактная панель рядом с игрой: ближайшие дела и снимок экрана.
import { html, useState, useApi, Load, Segments, Button, Icon, Empty, act, post, toast, left, useNow } from '../kit.js'
import { Action, TIMES } from './today.js'

export default function Compact() {
  useNow()
  const [minutes, setMinutes] = useState(null)
  const state = useApi('/today/plan' + (minutes === null ? '' : '?minutes=' + minutes))
  const desktop = useApi('/desktop/status').data
  const choose = value => { setMinutes(value); act('/settings/save', { minutes: value }, null) }
  const shoot = () => post('/desktop/grab').catch(error => toast(error.message, { bad: true }))
  return html`<div class="compact"><header class="compact-head">${state.data && html`<div class="row between small strong"><span class="row" style="gap:6px"><${Icon} name=${state.data.clock.is_day ? 'sun' : 'moon'} />${state.data.clock.local.slice(11, 16)} на сервере</span>
      <span class="muted">до нового дня ${left(state.data.clock.next_reset)}</span></div>
      <${Segments} label="Сколько есть времени" value=${state.data.minutes} options=${TIMES} onChange=${choose} />`}</header>
    <div class="compact-list"><${Load} from=${state}>${data => data.now.length ? data.now.map(card => html`<${Action} key=${card.id} card=${card} compact />`)
      : html`<${Empty} icon="confetti" title="Дел не осталось">Можно просто погулять по планете.<//>`}<//></div>
    <footer class="compact-foot">${desktop?.available && html`<${Button} wide icon="camera" onClick=${shoot} title="Снимок игры в импорт">Снимок<//>`}
      <${Button} icon="x" title="Закрыть панель" onClick=${() => post('/desktop/compact', { show: false })} /></footer></div>`
}
