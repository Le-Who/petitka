// Кого можно поймать прямо сейчас. Раздел оверлея: только то, что нужно с удочкой или сачком в руках.
import { html, useState, useEffect, useApi, act, Load, Segments, Switch, Button, ItemRow, Empty, Badge } from '../kit.js'

const GROUPS = [['fish', 'Рыбы'], ['bug', 'Жуки'], ['shore', 'Берег']]
const SHADOWS = { Большой: 'большая тень', Средний: 'средняя тень', Маленький: 'маленькая тень' }
const PORTION = 30
const places = names => names.length > 2 ? `${names.slice(0, 2).join(', ')} и ещё ${names.length - 2}` : names.join(', ')
const note = row => [places(row.where), row.when, SHADOWS[row.shadow]].filter(Boolean).join(' · ')
const catchOne = row => act('/travel/mark', { ids: [row.id], field: 'caught', value: true }, `Поймано: ${row.ru}`)

export default function CatchNow() {
  const state = useApi('/travel/now')
  const [group, choose] = useState(null), [all, showAll] = useState(false), [shown, more] = useState(PORTION)
  useEffect(() => more(PORTION), [group, all])
  return html`<${Load} from=${state}>${({ rows, zones }) => {
    const wanted = rows.filter(row => all || row.missing)
    const of = key => wanted.filter(row => row.group === key)
    const open = group || GROUPS.find(([key]) => of(key).length)?.[0] || 'fish'
    const list = of(open)
    return html`<${Segments} label="Кого ловим" value=${open} onChange=${choose}
        options=${GROUPS.map(([key, name]) => [key, html`${name} <span class="muted">${of(key).length}</span>`])} />
      <${Switch} on=${all} onChange=${showAll}>И тех, кто уже есть<//>
      ${list.length ? html`<div class="card catch-list">${list.slice(0, shown).map(row => html`<${ItemRow} key=${row.id} item=${row} note=${note(row)}>
          ${row.state === 'maybe' && html`<${Badge} tone="sun" title="Зависит от погоды или времени года">может быть<//>`}
          ${row.missing && html`<${Button} small kind="leaf" icon="check" title=${'Отметить поимку: ' + row.ru} onClick=${() => catchOne(row)} />`}<//>`)}
          ${list.length > shown && html`<${Button} small onClick=${() => more(shown + PORTION)}>Показать ещё ${Math.min(PORTION, list.length - shown)}<//>`}</div>`
        : html`<${Empty} icon="binoculars" title="Сейчас никого нового">Смена в 06:00 и 18:00.<//>`}
      ${!zones && html`<p class="muted small">Островки появятся, когда отметите открытые зоны в <a href="#/travel">экспедициях</a>.</p>`}`
  }}<//>`
}
