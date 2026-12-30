// Сумка: всё, что приложение знает о запасах. Количество меняется прямо здесь.
import { html, useState, useApi, Load, Page, Segments, Search, Item, ItemRow, Stepper, Button, Chip, Empty, Section, Badge, Icon,
  act, openPicker, openItem, num, count, ago } from '../kit.js'

const SHOW = { all: () => true, free: row => row.free > 0, promised: row => row.promised.length > 0, locked: row => row.locked, old: row => row.stale || !row.sure }

export default function Bag() {
  const state = useApi('/bag/list')
  const [group, setGroup] = useState('all'), [text, type] = useState(''), [show, setShow] = useState('all'), [edit, setEdit] = useState(false)
  const add = () => openPicker({ title: 'Что добавить?', onPick: item => openItem(item.id) })
  return html`<${Page} title="Сумка" note="Нажмите на предмет, чтобы изменить количество, защитить запас или узнать, кому его подарить."
    aside=${html`<${Button} icon="plus" onClick=${add}>Добавить<//><${Button} kind="main" icon="scan" href="#/import">Снимок сумки<//>`}>
    <${Load} from=${state}>${data => {
      if (!data.rows.length) return html`<${Empty} icon="backpack" title="В сумке пока ничего не отмечено" action=${html`<${Button} icon="plus" onClick=${add}>Добавить вручную<//>`}>Сделайте снимок открытой сумки в игре: Петитка сама прочитает предметы и количества.<//>`
      const words = text.toLowerCase().replaceAll('ё', 'е').split(/\s+/).filter(Boolean)
      const fits = row => (group === 'all' || row.group === group) && SHOW[show](row) && words.every(word => (row.ru + ' ' + row.en).toLowerCase().replaceAll('ё', 'е').includes(word))
      const rows = data.rows.filter(fits)
      const worth = rows.reduce((sum, row) => sum + (row.sell || 0) * row.qty, 0)
      const used = Object.entries(data.groups).filter(([key]) => data.rows.some(row => row.group === key))
      const toggle = key => setShow(show === key ? 'all' : key)
      const amount = key => data.rows.filter(SHOW[key]).length
      return html`<div class="row wrap"><div style="flex:1 1 260px;max-width:380px"><${Search} value=${text} onChange=${type} /></div>
          <${Segments} label="Вид предметов" value=${group} onChange=${setGroup} options=${[['all', 'Всё'], ...used]} /></div>
        <div class="row wrap"><${Chip} on=${show === 'free'} icon="hand-coins" onClick=${() => toggle('free')}>Свободно ${amount('free')}<//>
          <${Chip} on=${show === 'promised'} icon="list-checks" onClick=${() => toggle('promised')}>Уже нужно ${amount('promised')}<//>
          <${Chip} on=${show === 'locked'} icon="lock-simple" onClick=${() => toggle('locked')}>Под защитой ${amount('locked')}<//>
          ${amount('old') > 0 && html`<${Chip} on=${show === 'old'} icon="clock-countdown" onClick=${() => toggle('old')}>Стоит сверить ${amount('old')}<//>`}
          <${Chip} on=${edit} icon="pencil-simple" onClick=${() => setEdit(!edit)}>Быстрая правка<//>
          <span class="grow"></span><span class="muted">${count(rows.length, 'предмет', 'предмета', 'предметов')}, на продажу <span class="bag-total">${num(worth)}</span> ${count(worth, 'монетка', 'монетки', 'монеток').split(' ').at(-1)}</span></div>
        ${rows.length === 0 && html`<${Empty} icon="magnifying-glass" title="Здесь пусто">Попробуйте другой раздел или уберите фильтр.<//>`}
        ${Object.entries(data.groups).map(([key, title]) => {
          const list = rows.filter(row => row.group === key)
          if (!list.length) return null
          return html`<${Section} key=${key} title=${title} note=${count(list.length, 'предмет', 'предмета', 'предметов')}>${edit
            ? html`<div class="cols" style="--min:330px;gap:2px 26px">${list.map(row => html`<div class="bag-row" key=${row.id}><${ItemRow} item=${row} note=${`${row.source}, ${ago(row.observed_at)}`} />
                <${Stepper} value=${row.qty} label=${'Сколько: ' + row.ru} onChange=${qty => act('/bag/set', { id: row.id, qty }, null)} /></div>`)}</div>`
            : html`<div class="tiles">${list.map(row => html`<${Item} key=${row.id} item=${row} qty=${row.qty} off=${row.qty === 0} mark=${row.locked ? 'lock-simple' : row.stale || !row.sure ? 'clock-countdown' : row.promised.length ? 'hand-coins' : null} />`)}</div>`}<//>`
        })}`
    }}<//><//>`
}
