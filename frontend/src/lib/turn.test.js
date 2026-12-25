import test from 'node:test'
import assert from 'node:assert/strict'
import { applyEvent, applyToLast, fromHistory, lastPreview, newAssistant } from './turn.js'

const run = (events) => events.reduce((m, [k, d]) => applyEvent(m, k, d), newAssistant())

test('a tool call runs, then shows its result, then the answer', () => {
  const m = run([
    ['tool_call', { name: 'search_restaurants', args: { query: 'dosa' } }],
    ['tool_result', { name: 'search_restaurants', ok: true, blocked: false, data: { count: 2 }, text: '' }],
    ['text', { text: 'Found two.', provider: 'gemini' }],
  ])
  assert.deepEqual(m.parts.map((p) => p.type), ['tool', 'text'])
  assert.equal(m.parts[0].status, 'ok')
  assert.deepEqual(m.parts[0].data, { count: 2 })
  assert.equal(m.parts[1].provider, 'gemini')
})

test('a running tool is shown before its result arrives', () => {
  const m = run([['tool_call', { name: 'view_cart', args: {} }]])
  assert.equal(m.parts[0].status, 'running')
})

test('a blocked call and a failed call look different', () => {
  const m = run([
    ['tool_call', { name: 'place_order', args: {} }],
    ['tool_result', { name: 'place_order', ok: false, blocked: true, data: null, text: 'Blocked: no yes' }],
    ['tool_call', { name: 'add_to_cart', args: {} }],
    ['tool_result', { name: 'add_to_cart', ok: false, blocked: false, data: null, text: 'contains peanut' }],
  ])
  assert.deepEqual(m.parts.map((p) => p.status), ['blocked', 'error'])
  assert.equal(m.parts[1].text, 'contains peanut')
})

test('two calls to the same tool get their own results in order', () => {
  const m = run([
    ['tool_call', { name: 'search_restaurants', args: { query: 'a' } }],
    ['tool_call', { name: 'search_restaurants', args: { query: 'b' } }],
    ['tool_result', { name: 'search_restaurants', ok: true, data: { n: 'b' } }],
    ['tool_result', { name: 'search_restaurants', ok: false, blocked: false, text: 'oops' }],
  ])
  assert.equal(m.parts[1].status, 'ok')
  assert.equal(m.parts[0].status, 'error')
})

test('a result with no matching call changes nothing', () => {
  const m = run([['tool_result', { name: 'view_cart', ok: true, data: {} }]])
  assert.equal(m.parts.length, 0)
})

test('an error event sets the error text and keeps what was shown', () => {
  const m = run([['text', { text: 'half' }], ['error', { text: 'No model.' }]])
  assert.equal(m.error, 'No model.')
  assert.equal(m.parts.length, 1)
})

test('applyEvent does not change the message it was given', () => {
  const before = newAssistant()
  applyEvent(before, 'text', { text: 'x' })
  assert.equal(before.parts.length, 0)
})

test('history becomes text-only messages', () => {
  const m = fromHistory([{ role: 'user', text: 'hi' }, { role: 'assistant', text: 'hello' }])
  assert.equal(m[0].text, 'hi')
  assert.equal(m[1].parts[0].text, 'hello')
  assert.deepEqual(fromHistory(undefined), [])
})

test('lastPreview finds the newest successful preview only', () => {
  const ok = (total) => ({ type: 'tool', name: 'preview_order', status: 'ok', data: { total } })
  const bad = { type: 'tool', name: 'preview_order', status: 'error', data: null }
  const messages = [
    { role: 'user', text: 'a' }, { role: 'assistant', parts: [ok(100)] },
    { role: 'assistant', parts: [ok(200), bad] },
  ]
  assert.equal(lastPreview(messages).total, 200)
  assert.equal(lastPreview([{ role: 'user', text: 'a' }]), null)
})

test('applyToLast changes only the last assistant message', () => {
  const list = [{ role: 'user', text: 'a' }, newAssistant()]
  const next = applyToLast(list, 'text', { text: 'hi' })
  assert.equal(next[1].parts[0].text, 'hi')
  assert.equal(list[1].parts.length, 0)
})

test('applyToLast never crashes on an empty list or a user message last', () => {
  assert.deepEqual(applyToLast([], 'text', { text: 'x' }), [])
  const only = [{ role: 'user', text: 'a' }]
  assert.equal(applyToLast(only, 'text', { text: 'x' }), only)
})
