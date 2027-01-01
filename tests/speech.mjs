import assert from 'node:assert/strict'
import test from 'node:test'
import { spokenNumber, voiceAction, dictatedList } from '../src/petitka/web/js/speech.js'

test('Количество принимаем целиком, не выбирая наугад из двух чисел', () => {
  for (const [phrase, number] of [['12.', 12], ['Ноль!', 0], ['Сто двадцать две', 122], ['1 500', 1500], ['три штуки', 3]]) {
    assert.equal(spokenNumber(phrase), number)
  }
  for (const phrase of ['12 и 13', '0,5', '-2', 'Две три', 'восемь яблок', '', '1.2']) {
    assert.equal(spokenNumber(phrase), null)
  }
})

test('У каждой команды есть явный адрес, обычные слова остаются поисковым запросом', () => {
  assert.deepEqual(voiceAction('Открой рынок.'), { route: '/market' })
  assert.deepEqual(voiceAction('Промокоды!'), { route: '/codes' })
  assert.deepEqual(voiceAction('Покажи космический базар.', true), { route: '/tasks/bazaar' })
  assert.deepEqual(voiceAction('Снежный сезон.'), { route: '/tasks/snow' })
  assert.deepEqual(voiceAction('Найди на рынке рис.', true), { route: '/market/racks/' + encodeURIComponent('рис') })
  assert.deepEqual(voiceAction('Где купить Морской ёж?'), { route: '/market/racks/' + encodeURIComponent('Морской ёж') })
  assert.deepEqual(voiceAction('Где продать рис?'), { route: '/market/crops/' + encodeURIComponent('рис') })
  assert.deepEqual(voiceAction('Найди Белый амур.'), { query: 'Белый амур' })
  assert.deepEqual(voiceAction('Рыночная сумка.'), { query: 'Рыночная сумка' })
  assert.deepEqual(voiceAction('Соседи', true), { route: '/neighbors' })
  assert.deepEqual(voiceAction('Кого поймать?', true), { route: '/catch' })
  assert.deepEqual(voiceAction('Настройки', true), { route: '/setup' })
  assert.deepEqual(voiceAction('Настройки'), { route: '/settings' })
  assert.deepEqual(voiceAction('Удали запасы.'), { query: 'Удали запасы' })
})

test('Диктовка списка дополняет введённые строки', () => {
  assert.equal(dictatedList('яблоко 3', 'Рис 5, помидор 3.'), 'яблоко 3\nРис 5, помидор 3')
  assert.equal(dictatedList('', 'Рис 5. Помидор 3!'), 'Рис 5, Помидор 3')
})
