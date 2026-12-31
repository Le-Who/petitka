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

export const choices = row => row.fits?.length ? row.fits.map(item => item.id) : [row.item.id]

// Подсказка сравнивает свежую цену с медианой предыдущих часов без текущего.
export function priceSignal(points, current, selling) {
  if (points.length < 4 || points.at(-1).price !== current) return null
  const past = points.slice(0, -1).map(p => p.price).sort((a, b) => a - b)
  const median = (past[Math.floor((past.length - 1) / 2)] + past[Math.floor(past.length / 2)]) / 2
  const percent = Math.round(100 * (current - median) / median)
  const good = selling ? percent > 0 : percent < 0
  return { median, percent, good }
}

// Обычные запросы доски и открытых карточек. Список покупок и количества остаются в окне.
export async function collectOffers(needs, load, cancelled) {
  const wanted = new Set(needs.flatMap(choices))
  const [racks, shop] = await Promise.all(['racks', 'shop'].map(section =>
    load('board', { section }).catch(() => null)))
  const offers = [], incomplete = new Set()
  if (!racks || racks.stale) incomplete.add('racks')
  else {
    const expires = Date.parse(racks.at) + 86400000
    for (const { item, codes, planets } of racks.rows) {
      if (!wanted.has(item.id)) continue
      if (codes.length < planets) incomplete.add('racks')
      for (const code of codes) offers.push({ code, item, expires, section: 'racks' })
    }
  }
  if (!shop || shop.stale) incomplete.add('shop')
  else {
    if (shop.partial) incomplete.add('shop')
    // Сначала проверяем по странице на каждую покупку. Ограничиваем число запросов за одно нажатие.
    const queue = shop.rows.filter(row => wanted.has(row.item.id)).map(row => ({ row, offset: 0, codes: new Set() }))
    const pageLimit = 12
    for (let page = 0; queue.length && page < pageLimit; page++) {
      if (cancelled()) return null
      const { row, offset, codes } = queue.shift()
      const result = await load('offers', { section: 'shop', item: row.id, offset }).catch(() => null)
      if (!result || result.stale) { incomplete.add('shop'); break }
      if (!result.complete) incomplete.add('shop')
      for (const offer of result.offers) {
        codes.add(offer.code)
        const expires = Math.min(Date.parse(shop.until), Date.parse(offer.until))
        offers.push({ ...offer, item: row.item, expires, section: 'shop' })
      }
      if (result.next != null) queue.push({ row, offset: result.next, codes })
      else if (codes.size < row.planets) incomplete.add('shop')
    }
    if (queue.length) incomplete.add('shop')
  }
  return { offers, incomplete: [...incomplete], racksAt: racks?.at, shopAt: shop?.at }
}

function fewestStops(islands, needs) {
  const options = needs.map(() => [])
  for (const island of islands) for (const index of island.goods.keys()) options[index].push(island)
  const remaining = options.map((_, i) => i).filter(i => options[i].length).sort((a, b) => options[a].length - options[b].length)
  const without = (ids, island) => ids.filter(i => !island.goods.has(i))
  // Сразу получаем полный маршрут, затем улучшаем его, начиная с самых редких товаров.
  let best = []
  const rest = new Set(remaining)
  while (rest.size) {
    let winner, most = 0
    for (const island of islands) {
      if (island.goods.size <= most) continue
      let found = 0
      for (const i of island.goods.keys()) if (rest.has(i)) found++
      if (found > most) { most = found; winner = island }
    }
    best.push(winner)
    for (const i of winner.goods.keys()) rest.delete(i)
  }
  const seen = new Map(), width = islands[0]?.goods.size || 1
  let budget = 30000
  const improve = (ids, path) => {
    if (path.length + Math.ceil(ids.length / width) >= best.length) return
    if (!ids.length) { best = path; return }
    if (ids.length > 64) { budget = 0; return }
    const key = ids.join(',')
    if (seen.get(key) <= path.length) return
    seen.set(key, path.length)
    for (const island of options[ids[0]]) {
      if (--budget <= 0) return
      improve(without(ids, island), [...path, island])
    }
  }
  improve(remaining, [])
  return { best, exact: budget > 0, missing: needs.filter((_, i) => !options[i].length) }
}

export function planRoute(needs, offers, now) {
  const byItem = new Map(), byCode = new Map()
  needs.forEach((need, index) => {
    for (const id of choices(need)) {
      if (!byItem.has(id)) byItem.set(id, [])
      byItem.get(id).push(index)
    }
  })
  let expired = false
  for (const offer of offers) {
    if (offer.expires <= now) { expired = true; continue }
    for (const index of byItem.get(offer.item.id) || []) {
      if (!byCode.has(offer.code)) byCode.set(offer.code, { code: offer.code, goods: new Map() })
      const goods = byCode.get(offer.code).goods
      const old = goods.get(index)
      if (!old || (offer.price ?? Infinity) < (old.price ?? Infinity)) goods.set(index, offer)
    }
  }
  // Острова с одинаковым набором заменяют друг друга. Предпочитаем известные, затем меньшие цены.
  const unique = new Map()
  const cheaper = (a, b) => a.unknown - b.unknown || a.cost - b.cost || a.code.localeCompare(b.code)
  for (const island of byCode.values()) {
    const key = [...island.goods.keys()].sort().join(',')
    island.unknown = 0
    island.cost = 0
    for (const [i, offer] of island.goods) {
      if (offer.price == null) island.unknown++
      else island.cost += offer.price * needs[i].qty
    }
    if (!unique.has(key) || cheaper(island, unique.get(key)) < 0) unique.set(key, island)
  }
  const islands = [...unique.values()].sort((a, b) => b.goods.size - a.goods.size || cheaper(a, b))
  const { best, exact, missing } = fewestStops(islands, needs)
  const stops = best.map(({ code }) => ({ code, buy: [] }))
  needs.forEach((need, index) => {
    let pick, destination
    best.forEach(({ goods }, i) => {
      const offer = goods.get(index)
      if (offer && (!pick || (offer.price ?? Infinity) < (pick.price ?? Infinity))) {
        pick = offer
        destination = stops[i]
      }
    })
    if (pick) destination.buy.push({ ...pick, need })
  })
  for (const stop of stops) stop.expires = Math.min(...stop.buy.map(o => o.expires))
  return { exact, expired, missing, stops: stops.filter(s => s.buy.length).sort((a, b) => a.expires - b.expires) }
}
