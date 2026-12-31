// Карточка любого предмета: запас, защита, кому подарить, где взять и куда применить.
import { html, useApi, Load, Art, Badge, Stepper, Switch, Button, Item, Person, Out, Icon, act, ago, num, go, closeSheet, isCompact, tradeLink } from './kit.js'

const RARITY = { 1: 'Среднее', 2: 'Высокое', 3: 'Редкое', 4: 'Особое', 5: 'Чудесное' }
const SEASONS = { spring: 'весна', summer: 'лето', autumn: 'осень', fall: 'осень', winter: 'зима' }

const Fact = ({ name, children }) => children ? html`<div class="row between top small"><span class="muted">${name}</span><span style="text-align:right">${children}</span></div>` : null

const People = ({ title, people, tone, icon }) => people.length > 0 && html`<div class="stack tight"><${Badge} tone=${tone} icon=${icon}>${title}<//>
  <div class="row wrap">${people.map(person => isCompact
    ? html`<span class="row"><${Person} person=${person} size=${34} />${person.ru}</span>`
    : html`<button type="button" class="item-row" style="width:auto" onClick=${() => { closeSheet(); go('/neighbors/' + person.id) }}><${Person} person=${person} size=${34} />${person.ru}</button>`)}</div></div>`

const Uses = ({ title, items }) => items.length > 0 && html`<div class="stack"><h3>${title} <span class="muted">${items.length}</span></h3>
  <div class="tiles" style="--tile:84px">${items.slice(0, 18).map(item => html`<${Item} key=${item.id} item=${item} />`)}</div>${items.length > 18 && html`<span class="small muted">и ещё ${items.length - 18}</span>`}</div>`

export function ItemCard({ id }) {
  const state = useApi('/bag/item?id=' + encodeURIComponent(id))
  return html`<${Load} from=${state}>${data => {
    const { item, facts, likes } = data
    const save = qty => act('/bag/set', { id, qty }, null)
    const want = qty => act('/today/goal', { type: data.goal.type, id, qty }, data.goal.goal ? null : 'Добавлено в цели')
    return html`<div class="row top" style="gap:16px"><span class=${'item-dot q' + (item.rarity || 1)} style="width:96px;height:96px;--s:72px;border-radius:20px"><${Art} item=${item} /></span>
        <div class="stack tight grow"><h2 style="font-size:19px">${item.ru}</h2><span class="muted small">${item.en}</span>
          <div class="row wrap" style="gap:6px"><${Badge}>${data.dish ? 'Блюдо' : data.kind}<//>${item.rarity && html`<${Badge} tone="plum">${RARITY[item.rarity]}<//>`}
            ${data.sell > 0 && html`<${Badge} tone="sun" icon="coins">${num(data.sell)}<//>`}</div></div></div>
      ${data.desc && html`<p class="muted">${data.desc}</p>`}
      <div class="row wrap"><${Button} small icon="storefront" href=${tradeLink(item)}>Где купить<//>
        ${item.kind === 'crop' && html`<${Button} small icon="coins" href=${tradeLink(item, 'crops')}>Куда сдать<//>`}</div>
      <div class="card flat"><div class="row between wrap"><div><h3>В сумке</h3><span class="muted small">${item.qty == null ? 'Количество неизвестно' : `${item.source}, ${ago(item.observed_at)}${item.sure ? '' : ', проверьте'}`}</span></div>
          <${Stepper} value=${item.qty} onChange=${save} label=${'Сколько в сумке: ' + item.ru} /></div>
        ${item.qty != null && html`<div class="row between wrap"><${Switch} on=${item.all_locked} onChange=${on => act('/bag/keep', { id, qty: on ? null : 0 }, null)}>Не тратить совсем<//>
          ${!item.all_locked && html`<label class="row small">Оставлять <${Stepper} value=${item.keep || 0} onChange=${qty => act('/bag/keep', { id, qty }, null)} label="Неприкосновенный запас" /></label>`}</div>`}
        ${item.promised.length > 0 && html`<div class="stack tight small">${item.promised.map(row => html`<span><${Icon} name="hand-coins" /> ${num(row.qty)}: ${row.why}</span>`)}<span class="muted">Свободно: ${num(item.free)}</span></div>`}
        ${item.qty != null && html`<div><${Button} kind="ghost" small icon="question" onClick=${() => save(null)}>Не знаю, сколько<//></div>`}</div>
      ${data.goal && html`<div class="card flat"><div class="row between wrap"><div><h3>Цель</h3><span class="muted small">${data.goal.goal ? 'Учитывается в плане и покупках' : 'План подскажет, как это получить'}</span></div>
        ${data.goal.goal ? html`<div class="row"><${Stepper} value=${data.goal.qty} min=${1} max=${999} label="Сколько нужно" onChange=${want} /><${Button} kind="ghost" small icon="x" title="Убрать цель" onClick=${() => act('/today/goal/remove', { goal: data.goal.goal }, 'Цель убрана')} /></div>`
          : html`<${Button} small icon="target" onClick=${() => want(1)}>Хочу получить<//>`}</div></div>`}
      <div class="stack tight"><${Fact} name="Где взять">${data.where}<//><${Fact} name="Обитает">${facts.zone && `${facts.zone}${facts.habitat_name ? ', ' + facts.habitat_name : ''}`}<//>
        <${Fact} name="Когда">${spawn(facts)}<//><${Fact} name="Тень">${facts.shadow}<//><${Fact} name="Цена по звёздам">${facts.stars?.map(num).join(' · ')}<//>
        ${data.made_by && html`<${Fact} name="Чертёж">${data.made_by.ru}<//>`}</div>
      <${People} title="Обожают" people=${likes.loved} tone="berry" icon="heart" /><${People} title="Нравится" people=${likes.liked} tone="leaf" icon="thumbs-up" /><${People} title="Может не понравиться" people=${likes.unsure} tone="sun" icon="question" /><${People} title="Вернут обратно" people=${likes.disliked} icon="prohibit" />
      ${data.dish && !isCompact && html`<${Button} icon="cooking-pot" onClick=${() => { closeSheet(); go('/kitchen/' + id) }}>Рецепт на кухне<//>`}
      <${Uses} title="Подходит для блюд" items=${data.dishes} /><${Uses} title="Нужен для изготовления" items=${data.crafts} />
      ${data.link && html`<p class="small muted">Источник: <${Out} href=${data.link}>Miracle Parade<//></p>`}`
  }}<//>`
}

/** Условия появления существа одной строкой. */
export function spawn(facts) {
  const parts = new Set()
  for (const rule of facts.spawn || []) {
    const hours = (rule.hours || []).map(([from, to]) => from === 6 && to === 18 ? 'днём' : from === 18 && to === 6 ? 'ночью' : `${from}:00–${to}:00`)
    parts.add([hours.join(', ') || 'в любое время', (rule.seasons || []).map(name => SEASONS[name] || name).join(', ')].filter(Boolean).join(', '))
  }
  return [...parts].join('; ') || (facts.seasons || []).map(name => SEASONS[name] || name).join(', ')
}
