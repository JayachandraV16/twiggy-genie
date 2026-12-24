import test from 'node:test'
import assert from 'node:assert/strict'
import { errorText, isFinished, rupees, shorten } from './format.js'

test('rupees uses Indian digit groups', () => {
  assert.equal(rupees(343), '₹343')
  assert.equal(rupees(125000), '₹1,25,000')
  assert.equal(rupees(undefined), '₹0')
})

test('finished orders', () => {
  assert.equal(isFinished('DELIVERED'), true)
  assert.equal(isFinished('CANCELLED'), true)
  assert.equal(isFinished('PREPARING'), false)
})

test('error text is always one readable sentence', () => {
  assert.equal(errorText({ detail: 'Wrong email or password.' }, 400), 'Wrong email or password.')
  assert.match(errorText({ detail: [{ loc: ['body'], msg: 'x' }] }, 422), /check what you typed/)
  assert.match(errorText(null, 429), /Too many/)
  assert.match(errorText(null, 500), /Something went wrong/)
})

test('long tool output is cut', () => {
  assert.equal(shorten('abc', 10), 'abc')
  assert.ok(shorten('x'.repeat(5000), 100).length < 110)
  assert.match(shorten({ a: 1 }), /"a": 1/)
})
