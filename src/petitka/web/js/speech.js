export const cleanSpeech = text => text.trim().replace(/[.!?…]+$/u, '').trim()

const SMALL = 'ноль один два три четыре пять шесть семь восемь девять десять одиннадцать двенадцать тринадцать четырнадцать пятнадцать шестнадцать семнадцать восемнадцать девятнадцать'.split(' ')
const TENS = 'двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто'.split(' ')
const HUNDREDS = 'сто двести триста четыреста пятьсот шестьсот семьсот восемьсот девятьсот'.split(' ')

export function spokenNumber(text) {
  const clean = cleanSpeech(text).toLowerCase().replace(/\s+штук[аи]?$/u, '')
  if (/^(?:\d+|\d{1,3}(?:\s\d{3})+)$/.test(clean)) return Number(clean.replace(/\s/g, ''))
  const words = clean.split(/\s+/)
  if (words.length === 1 && ['ноль', 'нуль'].includes(clean)) return 0
  let value = 0
  const hundreds = HUNDREDS.indexOf(words[0])
  if (hundreds >= 0) { value = (hundreds + 1) * 100; words.shift() }
  const tens = TENS.indexOf(words[0])
  if (tens >= 0) { value += (tens + 2) * 10; words.shift() }
  if (!words.length) return value
  const last = SMALL.indexOf(words[0].replace(/^одн[аоу]$/, 'один').replace(/^две$/, 'два'))
  return words.length === 1 && last > 0 && (tens < 0 || last < 10) ? value + last : null
}

const SECTIONS = [
  [/^(сегодня|план|дела)$/, '/today'],
  [/^(рынок|торговля|магазин|магазин гленна)$/, '/market'],
  [/^прилавки$/, '/market/racks'],
  [/^(сдать урожай|урожай)$/, '/market/crops'],
  [/^(задания|сезон|снежный сезон|сезон снегопада)$/, '/tasks/snow'],
  [/^(задания )?((космический|галактический) )?базар$/, '/tasks/bazaar'],
  [/^(промо ?коды|коды)$/, '/codes'],
  [/^(покупки|список покупок|что купить)$/, '/shopping'],
  [/^(кого (?:можно )?поймать|поймать|кто сейчас водится)$/, '/catch'],
  [/^(коллекция|коллекции|существа)$/, '/collections'],
  [/^(сумка|сумку|запасы)$/, '/bag'],
  [/^(соседи|соседей)$/, '/neighbors'],
  [/^(кухня|кухню|рецепты)$/, '/kitchen'],
  [/^(экспедиции|экспедицию)$/, '/travel'],
  [/^цветы$/, '/flowers'],
  [/^огород$/, '/farm'],
  [/^(импорт|снимки)$/, '/import'],
]

export function voiceAction(text, compact = false) {
  const query = cleanSpeech(text).replace(/^(?:открой|покажи|найди)(?: мне)?\s+/iu, '')
  const name = query.toLowerCase().replaceAll('ё', 'е')
  const target = SECTIONS.find(([pattern]) => pattern.test(name))
  if (target) return { route: target[1] }
  if (name === 'настройки') return { route: compact ? '/setup' : '/settings' }
  const market = query.match(/^(где купить|на рынке|на прилавках|где продать|куда сдать)\s+(.+)$/iu)
  if (market) {
    const section = /продать|сдать/iu.test(market[1]) ? 'crops' : 'racks'
    return { route: '/market/' + section + '/' + encodeURIComponent(market[2]) }
  }
  return { query }
}

export function dictatedList(current, text) {
  const next = cleanSpeech(text).replace(/[.!?…]+\s+/gu, ', ')
  return [current.trimEnd(), next].filter(Boolean).join('\n')
}
