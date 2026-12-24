import test from 'node:test'
import assert from 'node:assert/strict'
import { parseSSE } from './sse.js'

const block = (kind, data) => `event: ${kind}\ndata: ${JSON.stringify(data)}\n\n`

test('reads several events from one chunk', () => {
  const { events, rest } = parseSSE(block('tool_call', { name: 'view_cart' }) + block('text', { text: 'hi' }) + block('done', {}))
  assert.deepEqual(events.map((e) => e.kind), ['tool_call', 'text', 'done'])
  assert.equal(events[1].data.text, 'hi')
  assert.equal(rest, '')
})

test('keeps an unfinished event for the next chunk', () => {
  const whole = block('text', { text: 'hello' }) + block('done', {})
  const cut = 25
  const first = parseSSE(whole.slice(0, cut))
  assert.equal(first.events.length, 0)
  const second = parseSSE(first.rest + whole.slice(cut))
  assert.deepEqual(second.events.map((e) => e.kind), ['text', 'done'])
})

test('works when the chunk is cut at every possible place', () => {
  const whole = block('text', { text: 'Rs ₹343 – café' }) + block('done', {})
  for (let cut = 0; cut <= whole.length; cut++) {
    const a = parseSSE(whole.slice(0, cut))
    const b = parseSSE(a.rest + whole.slice(cut))
    assert.deepEqual([...a.events, ...b.events].map((e) => e.kind), ['text', 'done'], `cut at ${cut}`)
  }
})

test('skips a damaged event and keeps the others', () => {
  const { events } = parseSSE('event: text\ndata: {not json\n\n' + block('done', {}))
  assert.deepEqual(events.map((e) => e.kind), ['done'])
})

test('ignores a block with no data and understands Windows line ends', () => {
  const { events } = parseSSE('event: ping\n\nevent: text\r\ndata: {"text":"x"}\r\n\r\n')
  assert.deepEqual(events.map((e) => e.kind), ['text'])
})

test('an empty buffer gives nothing', () => {
  assert.deepEqual(parseSSE(''), { events: [], rest: '' })
})
