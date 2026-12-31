import { html, useState, useEffect, useApi, useNow, Segments, Button, Icon, Search, Bar, Art, Badge, Load, Out, Card, Empty, openItem,
  act, cls, left } from '../kit.js'

const done = rows => rows.filter(r => r.done).length
const matches = (text, query) => text.toLowerCase().replaceAll('ё', 'е').includes(query.trim().toLowerCase().replaceAll('ё', 'е'))
const setName = set => `${set.starter ? 'Стартовый набор' : 'Набор'} №${set.number}`

function Checklist({ rows, period }) {
  const change = row => act('/tasks/mark', { period, id: row.id, on: !row.done }, null)
  return html`<div class="task-list">${rows.map(row => html`<button type="button" class="task-row" key=${row.id}
    aria-pressed=${row.done} onClick=${() => change(row)}>
    <span class=${cls('today-tick', row.done && 'on')}><${Icon} name="check" size="13px" /></span>
    <span class="grow stack tight">${row.chapter && html`<span class="small muted">${row.chapter}</span>`}
      <span class="task-name">${row.name}</span>${row.title !== row.name && html`<span class="small muted">${row.title}</span>`}</span>
    ${row.jelly && html`<${Badge} tone="plum">+${row.jelly}<//>`}
  </button>`)}</div>`
}

function Sets({ data, picked, close }) {
  const [text, type] = useState(''), [starter, choose] = useState(picked?.starter ?? false)
  const searching = text.trim()
  const visible = data.sets.filter(set => searching ? set.rows.some(r => matches(r.name + ' ' + r.title, text)) : set.starter === starter)
  const select = async set => {
    if (await act('/tasks/choose', { period: data.period, choice: set.id }, null)) close()
  }
  return html`<div class="stack">
    <p class="small muted">Найдите одну из вех в журнале игры и выберите совпадающую четвёрку.</p>
    <${Search} value=${text} onChange=${type} placeholder="Фраза из задания" />
    ${!searching && html`<div><${Segments} label="Виды наборов" value=${starter} options=${[[false, 'Обычные'], [true, 'Стартовые']]} onChange=${choose} /></div>`}
    <div class="task-sets">${visible.map(set => html`<button type="button" class="task-set" key=${set.id}
      aria-pressed=${set.id === data.choice} onClick=${() => select(set)}>
      <span class="row between"><b>${setName(set)}</b><${Icon} name=${data.choice === set.id ? 'check' : 'caret-right'} /></span>
      ${set.rows.map(r => html`<span class=${cls('small', searching && matches(r.name + ' ' + r.title, text) && 'strong')}>${r.name}</span>`)}
    </button>`)}</div>
    ${!visible.length && html`<${Empty} icon="magnifying-glass" title="Нет такого набора">Попробуйте одно слово из задания.<//>`}
  </div>`
}

function Milestones({ progress, prizes }) {
  const next = prizes.find(p => p.count > progress)
  return html`<${Bar} value=${progress} max=${prizes.at(-1)?.count || 1} label="Награды за прогресс" />
    <p class="small muted">${next ? `За ${next.count} · ${next.reward}` : 'Все этапы пройдены'}</p>`
}

function Snow({ data, compact }) {
  const picked = data.sets.find(s => s.id === data.choice)
  const [choosing, select] = useState(false), [show, expand] = useState(false)
  const caught = data.creatures.filter(c => c.caught).length
  const story = html`<${Card} icon="book-open" title="История сезона" aside=${html`<${Badge}>${done(data.story)} из ${data.story.length}<//>`}>
    <${Checklist} rows=${data.story} period=${data.period} /><//>`
  return html`<div class="tasks-grid"><div class="stack loose">
    <${Card} icon="footprints" title="Ежедневные вехи"
        aside=${picked && html`<${Button} small kind="ghost" onClick=${() => select(!choosing)}>${choosing ? 'Назад' : 'Изменить'}<//>`}>
      ${choosing || !picked ? html`<${Sets} data=${data} picked=${picked} close=${() => select(false)} />`
        : html`<div class="row wrap between"><span class="small muted">${setName(picked)}</span>
          <${Badge} tone="leaf">${done(picked.rows)} из 4<//></div>
          <${Bar} value=${done(picked.rows)} max=${4} label="Вехи на сегодня" />
          <${Checklist} rows=${picked.rows} period=${data.period} />
          ${data.active && html`<p class="small muted">За каждую веху дают одного арчибу снежного источника. Заберите награды в игре.</p>`}`}
    <//>
  </div><div class="stack loose">
    <${Card} title="Существа H84" icon="butterfly">
      <div class="row between"><b>Поймано</b><span>${caught} из ${data.creatures.length}</span></div>
      <${Milestones} progress=${caught} prizes=${data.milestones} />
      <${Button} small icon=${show ? 'caret-up' : 'caret-down'} onClick=${() => expand(!show)}>${show ? 'Свернуть' : 'Кого ещё найти'}<//>
      ${show && html`<div class="task-critters">${data.creatures.filter(c => !c.caught).map(c => html`<div key=${c.id} class="row"><button class="item-row grow" type="button" onClick=${() => openItem(c.id)}><${Art} size=${38} item=${c} /><span class="grow">${c.ru}</span></button>
        <${Button} small title=${'Поймано · ' + c.ru} icon="check" onClick=${() => act('/travel/mark', { ids: [c.id], field: 'caught', value: true }, 'Поймано · ' + c.ru)} /></div>`)}</div>`}
      ${!compact && html`<${Button} small kind="ghost" href="#/import/creatures" icon="scan">Добавить улов<//>`}<//>
    ${story}
    <p class="small muted">${data.active ? 'До конца сезона ' + left(data.end) : 'Сезон сейчас не идёт. Доступен архив заданий.'} · <${Out} href="https://miracleparade.com/guides/season-of-snowfall">Правила сезона<//></p>
  </div></div>`
}

function Bazaar({ data }) {
  const [text, type] = useState(''), [onlyOpen, hide] = useState(false)
  const rows = data.mingle.filter(r => (!onlyOpen || !r.done) && matches(r.name, text))
  const number = done(data.first)
  const jelly = data.mingle.reduce((sum, r) => sum + (r.done ? r.jelly : 0), 0)
  return html`<div class="tasks-grid">
    <${Card} title="Ежедневный досуг" icon="tent">
      <div class="row wrap between"><span class="small muted">Выполнено сегодня · ${done(data.mingle)}</span><${Badge} tone="plum">До ${Math.min(jelly, 80)} из 80 желе<//></div>
      <p class="small muted">Отмечайте задания из своей игры. Лимит в 80 желе общий для всех занятий на базаре. Здесь учтены только задания из списка.</p>
      <${Search} value=${text} onChange=${type} placeholder="Например, кофе" />
      <label class="row small"><input type="checkbox" checked=${onlyOpen} onChange=${e => hide(e.target.checked)} />Скрыть выполненные</label>
      ${rows.length ? html`<${Checklist} rows=${rows} period=${data.period} />` : html`<p class="muted small">Нет заданий по этому фильтру.</p>`}
    <//>
    <${Card} title="Разовые задания" icon="flag" aside=${html`<${Badge}>${number} из ${data.first.length}<//>`}>
      <${Milestones} progress=${number} prizes=${data.prizes} />
      <${Checklist} rows=${data.first} period=${data.period} />
    <//></div>`
}

export function TaskBook({ args = [], compact }) {
  const [tab, choose] = useState(args[0] === 'bazaar' ? 'bazaar' : 'snow')
  useEffect(() => choose(args[0] === 'bazaar' ? 'bazaar' : 'snow'), [args[0]])
  const state = useApi('/tasks/list')
  useNow()
  return html`<div class=${compact ? 'tasks-mini stack' : 'page tasks'}>
    ${!compact && html`<h1>Задания</h1>`}
    <div class="row between wrap">
      <${Segments} label="Задания" value=${tab} options=${compact ? [['snow', 'Сезон'], ['bazaar', 'Базар']]
        : [['snow', 'Снежный сезон', 'snowflake'], ['bazaar', 'Галактический базар', 'tent']]} onChange=${choose} />
      ${state.data && html`<span class="small muted">Новый день через ${left(state.data.reset)}</span>`}</div>
    <${Load} from=${state}>${data => tab === 'snow'
      ? html`<${Snow} data=${data} key=${data.period} compact=${compact} />` : html`<${Bazaar} data=${data} key=${data.period} />`}<//>
    <p class="small muted">Ежедневные отметки сбрасываются в 06:00 на сервере. История и разовые задания сохраняются. <${Out} href="https://miracleparade.com/dailies">Miracle Parade<//></p>
  </div>`
}

export default TaskBook
