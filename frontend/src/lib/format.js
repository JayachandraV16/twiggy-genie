export const rupees = (n) => '₹' + Number(n ?? 0).toLocaleString('en-IN')

export const STATUS_STEPS = ['PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED']
export const STATUS_LABELS = {
  PLACED: 'Placed', ACCEPTED: 'Accepted', PREPARING: 'Preparing', OUT_FOR_DELIVERY: 'On the way',
  DELIVERED: 'Delivered', CANCELLED: 'Cancelled',
}
export const isFinished = (status) => status === 'DELIVERED' || status === 'CANCELLED'

export const TOOL_LABELS = {
  search_restaurants: 'Searching dishes', get_menu: 'Reading a menu', add_to_cart: 'Adding to cart',
  update_cart_item: 'Changing the cart', view_cart: 'Looking at the cart', preview_order: 'Preparing the preview',
  place_order: 'Placing the order', track_order: 'Checking the order', cancel_order: 'Cancelling the order',
}

export const DIETS = [
  ['veg', 'Vegetarian'], ['jain', 'Jain'], ['eggetarian', 'Eggetarian'], ['nonveg', 'Non-vegetarian'],
]
export const CITIES = ['Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune']
export const ALLERGENS = ['dairy', 'egg', 'gluten', 'peanut', 'shellfish', 'soy', 'tree_nut']

// An error from the server as one readable sentence. FastAPI sends {detail: "text"} or {detail: [..]} for 422.
export function errorText(body, status) {
  const d = body && body.detail
  if (typeof d === 'string') return d
  if (Array.isArray(d)) return 'Please check what you typed and try again.'
  if (status === 429) return 'Too many requests. Please wait a moment.'
  return 'Something went wrong. Please try again.'
}

export function shorten(value, limit = 1500) {
  const text = typeof value === 'string' ? value : JSON.stringify(value, null, 2)
  return text.length > limit ? text.slice(0, limit) + '\n…' : text
}
