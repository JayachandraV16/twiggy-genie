import test from 'node:test'
import assert from 'node:assert/strict'
import { DEFAULT_FORM, canPlace, chargeRows, dietChoices, lineTotal, minutesLeft, noteLines, placeBody, previewBody } from './checkout.js'

const NOW = Date.parse('2026-12-25T12:00:00Z')
const later = (min) => new Date(NOW + min * 60000).toISOString()

test('the default form asks for cutlery and sends no diet', () => {
  assert.deepEqual(previewBody(DEFAULT_FORM), { cutlery: true, food_note: '', delivery_note: '' })
})

test('the preview body trims the notes and adds the diet only when chosen', () => {
  assert.deepEqual(previewBody({ cutlery: false, food_note: '  less spicy ', delivery_note: ' call ', diet: 'jain' }),
    { cutlery: false, food_note: 'less spicy', delivery_note: 'call', diet_for_this_order: 'jain' })
})

test('cutlery is always a real boolean', () => {
  assert.equal(previewBody({ ...DEFAULT_FORM, cutlery: 'no' }).cutlery, false)
  assert.equal(previewBody({ ...DEFAULT_FORM, cutlery: undefined }).cutlery, false)
})

test('a diet for one order can only be stricter than the profile diet', () => {
  assert.deepEqual(dietChoices('nonveg').map((d) => d[0]), ['eggetarian', 'veg', 'jain'])
  assert.deepEqual(dietChoices('veg').map((d) => d[0]), ['jain'])
  assert.deepEqual(dietChoices('jain'), [])
  assert.deepEqual(dietChoices('unknown').map((d) => d[0]), ['eggetarian', 'veg', 'jain'])
})

test('confirm_high_value is sent only above Rs 2,000 and only as a boolean', () => {
  assert.deepEqual(placeBody({ confirmation_id: 'cf_1', requires_high_value_confirmation: false }, true), { confirmation_id: 'cf_1' })
  assert.deepEqual(placeBody({ confirmation_id: 'cf_1', requires_high_value_confirmation: true }, true), { confirmation_id: 'cf_1', confirm_high_value: true })
  assert.deepEqual(placeBody({ confirmation_id: 'cf_1', requires_high_value_confirmation: true }, 'yes'), { confirmation_id: 'cf_1', confirm_high_value: false })
})

test('minutes left rounds up and never goes below zero', () => {
  assert.equal(minutesLeft(later(10), NOW), 10)
  assert.equal(minutesLeft(later(0.5), NOW), 1)
  assert.equal(minutesLeft(later(-3), NOW), 0)
  assert.equal(minutesLeft('not a date', NOW), 0)
})

test('place is on only with a fresh preview, and the second confirmation above Rs 2,000', () => {
  const ok = { expires_at: later(5), requires_high_value_confirmation: false }
  const big = { expires_at: later(5), requires_high_value_confirmation: true }
  assert.equal(canPlace(null, false, NOW), false)
  assert.equal(canPlace(ok, false, NOW), true)
  assert.equal(canPlace({ ...ok, expires_at: later(-1) }, false, NOW), false)
  assert.equal(canPlace(big, false, NOW), false)
  assert.equal(canPlace(big, true, NOW), true)
  assert.equal(canPlace(big, 'yes', NOW), false)
})

test('charge rows show every charge, and the discount as a minus', () => {
  const rows = chargeRows({ subtotal: 300, tax: 15, delivery_fee: 40, platform_fee: 6, discount: 30 })
  assert.deepEqual(rows.map((r) => [r.label, r.value]), [['Items', 300], ['Taxes', 15], ['Delivery fee', 40], ['Platform fee', 6], ['Discount', -30]])
  assert.deepEqual(chargeRows({ subtotal: 100 }).map((r) => r.value), [100, 0, 0, 0, 0]) // missing fields are 0, never NaN
})

test('a line total comes from the server or from price times quantity', () => {
  assert.equal(lineTotal({ line_total: 300, price: 1, quantity: 1 }), 300)
  assert.equal(lineTotal({ price: 150, quantity: 2 }), 300)
})

test('note lines say what was asked for', () => {
  assert.deepEqual(noteLines({ cutlery: true }), ['Cutlery included'])
  assert.deepEqual(noteLines({ cutlery: false, food_note: 'less spicy', delivery_note: 'call', diet_for_this_order: 'jain' }),
    ['No cutlery', 'Kitchen note: less spicy', 'Rider note: call', 'Diet for this order: Jain'])
})
