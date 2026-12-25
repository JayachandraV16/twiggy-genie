// The filters of the Browse screen and the query string that GET /api/browse wants.

export const EMPTY_FILTERS = {
  query: '', cuisine: '', veg_only: false, spicy: false, max_price: '', min_rating: '', max_eta_minutes: '',
}

export const CUISINES = ['Biryani', 'Chinese', 'Desserts', 'Healthy', 'North Indian', 'Seafood', 'South Indian', 'Street Food']
export const SPICY_LEVEL = 3 // "spicy" means spice level 3 or more, everywhere in Twiggy

const wholeNumber = (v) => /^\d+$/.test(String(v).trim())
const decimal = (v) => /^\d+(\.\d+)?$/.test(String(v).trim())

export function buildBrowseQuery(f) {
  const p = new URLSearchParams()
  if (f.query.trim()) p.set('query', f.query.trim())
  if (f.cuisine) p.set('cuisine', f.cuisine)
  if (f.veg_only) p.set('veg_only', 'true')
  if (f.spicy) p.set('min_spice', String(SPICY_LEVEL))
  if (wholeNumber(f.max_price)) p.set('max_price', String(f.max_price).trim())
  if (wholeNumber(f.max_eta_minutes)) p.set('max_eta_minutes', String(f.max_eta_minutes).trim())
  if (decimal(f.min_rating)) p.set('min_rating', String(f.min_rating).trim())
  return p.toString()
}

// A dish group per restaurant keeps the list easy to read: the cart can hold one restaurant only.
export function groupByRestaurant(dishes) {
  const groups = new Map()
  for (const d of dishes ?? []) {
    if (!groups.has(d.restaurant_id)) {
      groups.set(d.restaurant_id, { id: d.restaurant_id, name: d.restaurant_name, cuisine: d.cuisine, rating: d.restaurant_rating, dishes: [] })
    }
    groups.get(d.restaurant_id).dishes.push(d)
  }
  return [...groups.values()]
}

// Can this dish be added now? The server decides, this only avoids a useless click.
export function addState(dish, cart) {
  if (dish.open_now === false) return { ok: false, why: 'Closed now' }
  if (cart?.restaurant_id && cart.restaurant_id !== dish.restaurant_id) {
    return { ok: false, why: `Your cart has dishes from ${cart.restaurant_name}. Empty it to order from here.` }
  }
  return { ok: true, why: '' }
}
