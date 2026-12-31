import assert from 'node:assert/strict'
import test from 'node:test'
import { islandIndex, rackOffers, findListings } from '../src/petitka/web/js/trading.js'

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
