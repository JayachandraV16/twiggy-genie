import test from 'node:test'
import assert from 'node:assert/strict'
import { parseInline, parseMarkdown } from './markdown.js'

test('bold and plain text', () => {
  assert.deepEqual(parseInline('Total: **₹343** today'), [
    { t: 'text', v: 'Total: ' }, { t: 'bold', v: '₹343' }, { t: 'text', v: ' today' }])
})

test('an unclosed bold marker stays as text', () => {
  assert.deepEqual(parseInline('a **b'), [{ t: 'text', v: 'a **b' }])
})

test('paragraphs, bullets and numbers', () => {
  const blocks = parseMarkdown('Here you go:\n\n- one\n- **two**\n\n1. first\n2. second')
  assert.deepEqual(blocks.map((b) => b.type), ['p', 'ul', 'ol'])
  assert.equal(blocks[1].items.length, 2)
  assert.deepEqual(blocks[1].items[1], [{ t: 'bold', v: 'two' }])
  assert.equal(blocks[2].items.length, 2)
})

test('a table has a header and rows, and the divider line is dropped', () => {
  const blocks = parseMarkdown('| Dish | Price |\n|---|---|\n| Dosa | ₹120 |\n| Idli | **₹60** |')
  assert.equal(blocks.length, 1)
  assert.equal(blocks[0].type, 'table')
  assert.deepEqual(blocks[0].header, [[{ t: 'text', v: 'Dish' }], [{ t: 'text', v: 'Price' }]])
  assert.equal(blocks[0].rows.length, 2)
  assert.deepEqual(blocks[0].rows[1][1], [{ t: 'bold', v: '₹60' }])
})

test('HTML in a reply stays as text. It is never turned into markup', () => {
  const blocks = parseMarkdown('<script>alert(1)</script> and <img src=x onerror=alert(1)>')
  assert.equal(blocks.length, 1)
  assert.equal(blocks[0].type, 'p')
  assert.equal(blocks[0].inline.every((p) => p.t === 'text' || p.t === 'bold'), true)
  assert.match(blocks[0].inline[0].v, /<script>/) // plain text: React will show the characters, not run them
})

test('empty or missing text gives no blocks', () => {
  assert.deepEqual(parseMarkdown(''), [])
  assert.deepEqual(parseMarkdown(null), [])
  assert.deepEqual(parseMarkdown('\n\n  \n'), [])
})

test('lines of one paragraph are joined, and a list ends the paragraph', () => {
  const blocks = parseMarkdown('line one\nline two\n- item')
  assert.equal(blocks[0].inline[0].v, 'line one line two')
  assert.equal(blocks[1].type, 'ul')
})
