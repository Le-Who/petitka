const fold = s => s.toLowerCase().replaceAll('ё', 'е').replace(/[^a-zа-я0-9]+/g, ' ').trim()

export function findListings(goods, query, sort, wanted = null) {
  const clean = fold(query), words = clean.split(' ')
  const rows = goods.filter(row => {
    if (wanted && !wanted.has(row.item.id)) return false
    const name = fold(row.item.ru + ' ' + row.item.en)
    return words.every(w => name.includes(w)) || row.codes?.some(code => fold(code) === clean)
  })
  if (sort === 'cheap') return rows.sort((a, b) => a.price - b.price)
  if (sort === 'high') return rows.sort((a, b) => b.price - a.price)
  if (sort === 'name') return rows.sort((a, b) => a.item.ru.localeCompare(b.item.ru, 'ru'))
  const exact = row => !!clean && (fold(row.item.ru) === clean || fold(row.item.en) === clean)
  return rows.sort((a, b) => Number(exact(b)) - Number(exact(a)) || b.planets - a.planets)
}

export function islandIndex(goods) {
  const index = new Map()
  for (const row of goods) {
    for (const code of row.codes) {
      if (!index.has(code)) index.set(code, [])
      index.get(code).push(row)
    }
  }
  return index
}

export function rackOffers(row, index, wanted, query) {
  const typed = fold(query)
  return row.codes.map(code => {
    const also = index.get(code).filter(other => other.id !== row.id)
    return { code, also, needed: also.filter(other => wanted.has(other.item.id)).length, exact: fold(code) === typed }
  }).sort((a, b) => b.exact - a.exact || b.needed - a.needed || b.also.length - a.also.length)
}
