import assert from 'node:assert/strict'
import test from 'node:test'
import { islandIndex, rackOffers, findListings, planRoute, collectOffers, priceSignal } from '../src/petitka/web/js/trading.js'

const rice = { id: '1', item: { id: 'crop.1', ru: 'Рис', en: 'Rice' }, price: 12, planets: 3, codes: ['EUR-12345678', 'EUR-22345678', 'EUR-32345678'] }
const fish = { id: '2', item: { id: 'critter.2', ru: 'Рисовая рыбка', en: 'Rice Fish' }, price: 10, planets: 6, codes: ['EUR-22345678'] }
const fruit = { id: '3', item: { id: 'forage.3', ru: 'Яблоко', en: 'Apple' }, price: 5, planets: 2, codes: ['EUR-32345678'] }
const goods = [fish, rice, fruit]

test('Точное название в приоритете, по коду видны остальные товары острова', () => {
  assert.deepEqual(findListings(goods, 'Рис', 'common'), [rice, fish])
  assert.deepEqual(findListings(goods, 'Rice fish', 'common'), [fish])
  assert.deepEqual(findListings(goods, 'eur-32345678', 'common'), [rice, fruit])
  assert.deepEqual(findListings(goods, 'eur 32345678', 'cheap'), [fruit, rice])
  assert.deepEqual(findListings(goods, 'EUR-00000000', 'common'), [])
  assert.deepEqual(findListings(goods, '', 'high', new Set(['forage.3'])), [fruit])
  assert.deepEqual(goods, [fish, rice, fruit])
})

test('Учитываем список покупок без отправки его продавцам. Введённый код важнее', () => {
  const index = islandIndex(goods)
  const wanted = new Set(['forage.3'])
  const trips = rackOffers(rice, index, wanted, '')
  assert.deepEqual(trips.map(t => t.code), ['EUR-32345678', 'EUR-22345678', 'EUR-12345678'])
  assert.deepEqual(trips[0].also, [fruit])
  assert.equal(trips[0].price, undefined)
  assert.equal(rackOffers(rice, index, wanted, 'eur-12345678')[0].code, rice.codes[0])
})

const need = id => ({ item: { id }, qty: 1 })
const sellers = islands => islands.flatMap((ids, code) => ids.map(id => ({ code: String(code), item: { id }, expires: 10 })))

test('Самая богатая планета даёт три перелёта, две другие вместе покрывают покупки за два', () => {
  const needs = [1, 2, 3, 4, 5, 6, 7].map(need)
  const offers = sellers([[1, 2, 3, 4], [1, 2, 5], [3, 4, 6]])
  const plan = planRoute(needs, offers, 0)
  assert.equal(plan.exact, true)
  assert.deepEqual(plan.stops.map(s => s.code), ['1', '2'])
  assert.deepEqual(plan.stops.flatMap(s => s.buy.map(o => o.item.id)).sort(), [1, 2, 3, 4, 5, 6])
  assert.deepEqual(plan.missing, [need(7)])
})

test('Любой подходящий ингредиент закрывает одну строку. Просроченный код не участвует', () => {
  const needs = [{ fits: [{ id: 3 }, { id: 1 }], qty: 2 }, need(2)]
  const offers = sellers([[1, 2], [3, 2], [3]])
  offers[0].expires = 5
  const plan = planRoute(needs, offers, 5)
  assert.equal(plan.expired, true)
  assert.deepEqual(plan.stops.map(s => s.code), ['1'])
  assert.deepEqual(plan.stops[0].buy.map(o => [o.item.id, o.need.qty]), [[3, 2], [2, 1]])
  assert.deepEqual(planRoute(needs, offers, 10).missing, needs)
  assert.deepEqual(planRoute([], offers, 0).stops, [])
})

test('При равном покрытии с известными ценами берём более дешёвый набор', () => {
  const offers = sellers([[1, 2], [1, 2]]).map((o, i) => ({ ...o, price: [15, 5, 10, 7][i] }))
  const plan = planRoute([need(1), need(2)], offers, 0)
  assert.deepEqual(plan.stops.map(s => s.code), ['1'])
})

test('Остановок ровно столько, сколько при переборе всех подмножеств островов', () => {
  let seed = 314159
  const sample = () => (seed = Math.imul(48271, seed) >>> 0) % 10 < 3
  const ids = [1, 2, 3, 4, 5, 6, 7, 8]
  for (let run = 0; run < 150; run++) {
    const islands = Array.from({ length: 7 }, () => ids.filter(sample))
    const obtainable = new Set(islands.flat())
    let best = islands.length
    for (let mask = 0; mask < 2 ** islands.length; mask++) {
      const subset = islands.filter((_, i) => mask & (1 << i))
      if (new Set(subset.flat()).size === obtainable.size) best = Math.min(best, subset.length)
    }
    const plan = planRoute(ids.map(need), sellers(islands), 0)
    assert.equal(plan.exact, true)
    assert.equal(plan.stops.length, best)
    assert.deepEqual(new Set(plan.stops.flatMap(s => s.buy.map(o => o.item.id))), obtainable)
  }
})

test('Маршрут совмещает прилавок с магазином, без вымышленной цены и лишних запросов', async () => {
  const stamp = '2026-12-30T00:00:00Z', until = '2026-12-30T12:00:00Z'
  const needs = [need(rice.item.id), need(fish.item.id)]
  const requested = []
  const load = async (path, data) => {
    if (path === 'board') return data.section === 'racks' ? { at: stamp, rows: [fish] } : { until, rows: [rice, fruit] }
    requested.push(data)
    return { offers: [{ code: rice.codes[data.offset], price: 25, until }], complete: true, next: data.offset < 2 ? data.offset + 1 : null }
  }
  const data = await collectOffers(needs, load, () => false)
  assert.deepEqual(requested, [0, 1, 2].map(offset => ({ section: 'shop', item: rice.id, offset })))
  assert.deepEqual(data.incomplete, ['racks'])
  const plan = planRoute(needs, data.offers, Date.parse(stamp))
  assert.equal(plan.stops.length, 1)
  assert.equal(plan.stops[0].code, rice.codes[1])
  assert.deepEqual(plan.stops[0].buy.map(o => o.price), [25, undefined])
})

test('Если доска недоступна, пропускаем старые коды и отмечаем неполноту', async () => {
  const data = await collectOffers([need(rice.item.id)], async (_, { section }) => {
    if (section === 'shop') throw new Error('offline')
    return { stale: true, rows: [rice] }
  }, () => false)
  assert.deepEqual(data.incomplete, ['racks', 'shop'])
  assert.deepEqual(data.offers, [])
})

test('Ограниченный поиск отмечает неполные данные и не продолжает запросы после отмены', async () => {
  const at = '2026-12-30T00:00:00Z', until = '2026-12-30T12:00:00Z'
  const needs = [need(rice.item.id)]
  let pages = 0
  const load = async (path, data) => {
    if (path === 'board') return data.section === 'racks' ? { at, rows: [] } : { until, rows: [rice] }
    pages++
    return { offers: [{ code: String(pages), price: 99, until }], next: data.offset + 12, complete: true }
  }
  const partial = await collectOffers(needs, load, () => false)
  assert.equal(pages, 12)
  assert.deepEqual(partial.incomplete, ['shop'])
  assert.equal(await collectOffers(needs, load, () => true), null)
  assert.equal(pages, 12)
})

test('Большой список даёт пометку о приближённом маршруте и сохраняет все доступные товары', () => {
  const ids = Array.from({ length: 75 }, (_, i) => i)
  const plan = planRoute(ids.map(need), sellers([[0, 1, 2], ...ids.slice(3).map(i => [i])]), 0)
  assert.equal(plan.exact, false)
  assert.deepEqual(plan.missing, [])
  assert.deepEqual(new Set(plan.stops.flatMap(s => s.buy.map(o => o.item.id))), new Set(ids))
})

test('Покупать выгодно ниже медианы, продавать выше. Нужны три предыдущих часа с ценами', () => {
  const points = [80, 1000, 100, 90].map(price => ({ price }))
  assert.deepEqual(priceSignal(points, 90, false), { median: 100, percent: -10, good: true })
  assert.equal(priceSignal(points, 90, true).good, false)
  assert.equal(priceSignal(points, 99, true), null)
  assert.equal(priceSignal(points.slice(1), 90, false), null)
  assert.equal(priceSignal([...points, { price: 200 }], 200, true).good, true)
})
