import { html, Icon, useApi, num, cls } from '../kit.js'
import { priceSignal } from '../trading.js'

const label = stamp => new Date(stamp).toLocaleString('ru-RU', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })

function Graph({ points }) {
  const prices = points.map(p => p.price), low = Math.min(...prices), high = Math.max(...prices)
  const start = Date.parse(points[0].at), end = Date.parse(points.at(-1).at)
  const dots = points.map(({ at, price }) => ({
    x: 5 + (Date.parse(at) - start) * 250 / (end - start),
    y: high === low ? 32 : 57 - (price - low) * 50 / (high - low),
    text: label(at) + ' · ' + num(price),
  }))
  const line = dots.map(d => d.x + ',' + d.y).join(' ')
  return html`<div class="market-chart">
    <div class="row between"><span>Мин. <b>${num(low)}</b></span><span>Макс. <b>${num(high)}</b></span></div>
    <svg viewBox="0 0 260 64" preserveAspectRatio="none" role="img"
      aria-label=${`От ${dots[0].text} до ${dots.at(-1).text}. Минимум ${low}, максимум ${high}`}>
      <path d="M5 7H255M5 32H255M5 57H255" stroke="var(--line)" stroke-dasharray="3 4" />
      <polygon points=${'5,64 ' + line + ' 255,64'} fill="currentColor" opacity=".1" />
      <polyline points=${line} fill="none" stroke="currentColor" stroke-width="2.5" stroke-linejoin="round" />
      ${dots.map(({ x, y, text }, i) => html`<circle cx=${x} cy=${y} r=${i === dots.length - 1 ? 4 : 2.5} fill="currentColor">
        <title>${text}</title></circle>`)}
    </svg>
    <div class="row between"><span>${label(start)}</span><span>${label(end)}</span></div>
  </div>`
}

export default function History({ row, section, server, at, offline }) {
  const path = '/market/history?' + new URLSearchParams({ server, section, item: row.id, at })
  const { data, error } = useApi(path)
  const points = data?.points || [], selling = section === 'crops'
  const signal = !offline && priceSignal(points, row.price, selling)
  if (data?.demo) return html`<p class="muted small">На планете-примере история цен не записывается.</p>`
  return html`<section class="market-history small muted">
    <h3><${Icon} name="chart-line-up" /> История цен · 7 дней</h3>
    ${error ? html`<span>${error}</span>` : !data ? 'Загружаем цены…'
      : points.length < 2 ? html`<span>${offline ? 'Для графика нужно хотя бы два замера.' :
        'Сохраняем последнюю цену каждого часа, пока открыта доска. График появится со вторым замером.'}</span>`
      : html`<span>${selling ? 'Максимум за урожай на сервере' : 'Минимум на сервере'} · по часам</span>
        <${Graph} points=${points} />
        ${offline ? html`<span>Без свежей цены совет недоступен.</span>`
          : signal ? html`<div class=${cls('market-signal', signal.good && 'good', !signal.good && signal.percent && 'bad')}>
            <b>${signal.percent === 0 ? 'Обычная цена' : signal.good
              ? (selling ? 'Выгодно сдать по ' : 'Выгодно купить по ') + num(row.price) : 'Можно подождать'}</b>
            <span>${signal.percent ? `На ${Math.abs(signal.percent)}% ${signal.percent > 0 ? 'выше' : 'ниже'} медианы` : 'Медиана'} · ${num(signal.median)}</span>
          </div>` : html`<span>Для совета нужны три предыдущих часа с ценами.</span>`}`}
  </section>`
}
