// The checkout form and its rules. The server checks everything again. These functions only build requests
// and decide which buttons are on.

export const DEFAULT_FORM = { cutlery: true, food_note: '', delivery_note: '', diet: '' }
export const NOTE_LIMIT = 200

const STRICTNESS = { nonveg: 0, eggetarian: 1, veg: 2, jain: 3 }
const LABELS = { nonveg: 'Non-vegetarian', eggetarian: 'Eggetarian', veg: 'Vegetarian', jain: 'Jain' }

// A diet for one order may only be as strict as the profile diet or stricter.
export function dietChoices(profileDiet) {
  const floor = STRICTNESS[profileDiet] ?? 0
  return Object.keys(STRICTNESS).filter((d) => STRICTNESS[d] > floor).map((d) => [d, LABELS[d]])
}

export function previewBody(form) {
  const body = { cutlery: form.cutlery === true, food_note: form.food_note.trim(), delivery_note: form.delivery_note.trim() }
  if (form.diet) body.diet_for_this_order = form.diet
  return body
}

// confirm_high_value is sent only when the total is above Rs 2,000, and only as a real boolean.
export function placeBody(preview, secondConfirm) {
  const body = { confirmation_id: preview.confirmation_id }
  if (preview.requires_high_value_confirmation) body.confirm_high_value = secondConfirm === true
  return body
}

export function minutesLeft(expiresAt, now = Date.now()) {
  const ms = new Date(expiresAt).getTime() - now
  return Number.isFinite(ms) ? Math.max(0, Math.ceil(ms / 60000)) : 0
}

export function canPlace(preview, secondConfirm, now = Date.now()) {
  if (!preview) return false
  if (minutesLeft(preview.expires_at, now) === 0) return false
  if (preview.requires_high_value_confirmation && secondConfirm !== true) return false
  return true
}

export const lineTotal = (item) => item.line_total ?? item.price * item.quantity

// The rows under the dishes, in the order that the final amount is built.
export function chargeRows(p) {
  return [
    ['Items', p.subtotal],
    ['Taxes', p.tax],
    ['Delivery fee', p.delivery_fee],
    ['Platform fee', p.platform_fee],
    ['Discount', p.discount ? -p.discount : 0],
  ].map(([label, value]) => ({ label, value: value ?? 0 }))
}

export function noteLines(n) {
  const lines = [n.cutlery === false ? 'No cutlery' : 'Cutlery included']
  if (n.food_note) lines.push(`Kitchen note: ${n.food_note}`)
  if (n.delivery_note) lines.push(`Rider note: ${n.delivery_note}`)
  if (n.diet_for_this_order) lines.push(`Diet for this order: ${LABELS[n.diet_for_this_order] ?? n.diet_for_this_order}`)
  return lines
}
