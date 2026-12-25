import test from 'node:test'
import assert from 'node:assert/strict'
import { EMPTY_FILTERS, addState, buildBrowseQuery, groupByRestaurant } from './browse.js'

const q = (over) => buildBrowseQuery({ ...EMPTY_FILTERS, ...over })

test('no filters gives an empty query', () => assert.equal(q({}), ''))

test('each filter is sent under the name the server uses', () => {
  const s = new URLSearchParams(q({ query: ' dosa ', cuisine: 'South Indian', veg_only: true, spicy: true, max_price: '200', min_rating: '4.5', max_eta_minutes: '30' }))
  assert.equal(s.get('query'), 'dosa')
  assert.equal(s.get('cuisine'), 'South Indian')
  assert.equal(s.get('veg_only'), 'true')
  assert.equal(s.get('min_spice'), '3')
  assert.equal(s.get('max_price'), '200')
  assert.equal(s.get('min_rating'), '4.5')
  assert.equal(s.get('max_eta_minutes'), '30')
})

test('numbers that are not numbers are left out, never sent', () => {
  for (const bad of ['abc', '-5', '1e3', '12px', ' ', '2.5.1']) {
    assert.equal(q({ max_price: bad, max_eta_minutes: bad, min_rating: bad }), '', bad)
  }
})

test('special characters are encoded', () => {
  assert.equal(new URLSearchParams(q({ query: 'a&b=c' })).get('query'), 'a&b=c')
})

test('dishes are grouped by restaurant in the order they came', () => {
  const g = groupByRestaurant([
    { restaurant_id: 'R1', restaurant_name: 'A', dish_id: 'D1' }, { restaurant_id: 'R2', restaurant_name: 'B', dish_id: 'D2' },
    { restaurant_id: 'R1', restaurant_name: 'A', dish_id: 'D3' }])
  assert.deepEqual(g.map((x) => [x.id, x.dishes.length]), [['R1', 2], ['R2', 1]])
  assert.deepEqual(groupByRestaurant(undefined), [])
})

test('a dish from another restaurant or a closed one cannot be added', () => {
  const cart = { restaurant_id: 'R1', restaurant_name: 'Alpha', items: [{}] }
  assert.equal(addState({ restaurant_id: 'R1', open_now: true }, cart).ok, true)
  assert.equal(addState({ restaurant_id: 'R2', open_now: true }, cart).ok, false)
  assert.match(addState({ restaurant_id: 'R2', open_now: true }, cart).why, /Alpha/)
  assert.equal(addState({ restaurant_id: 'R1', open_now: false }, cart).ok, false)
  assert.equal(addState({ restaurant_id: 'R2', open_now: true }, { restaurant_id: null, items: [] }).ok, true)
  assert.equal(addState({ restaurant_id: 'R2', open_now: true }, null).ok, true)
})
