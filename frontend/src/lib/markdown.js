// A tiny Markdown reader for Genie's replies: **bold**, bullet and numbered lists, tables, paragraphs.
// It returns plain objects. The page turns them into React elements (never raw HTML), so a reply
// cannot add markup or scripts to the page.

export function parseInline(text) {
  const parts = []
  const pattern = /\*\*(.+?)\*\*/g
  let last = 0
  for (const match of text.matchAll(pattern)) {
    if (match.index > last) parts.push({ t: 'text', v: text.slice(last, match.index) })
    parts.push({ t: 'bold', v: match[1] })
    last = match.index + match[0].length
  }
  if (last < text.length) parts.push({ t: 'text', v: text.slice(last) })
  return parts
}

const isTableRow = (line) => /^\s*\|.*\|\s*$/.test(line)
const isDivider = (line) => /^\s*\|[\s:|-]+\|\s*$/.test(line) && line.includes('-')
const cells = (line) => line.trim().replace(/^\||\|$/g, '').split('|').map((c) => parseInline(c.trim()))

export function parseMarkdown(text) {
  const lines = String(text ?? '').replaceAll('\r\n', '\n').split('\n')
  const blocks = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i]
    if (!line.trim()) { i++; continue }
    if (isTableRow(line)) {
      const rows = []
      while (i < lines.length && isTableRow(lines[i])) { if (!isDivider(lines[i])) rows.push(cells(lines[i])); i++ }
      blocks.push({ type: 'table', header: rows[0], rows: rows.slice(1) })
    } else if (/^\s*[-*•]\s+/.test(line)) {
      const items = []
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) { items.push(parseInline(lines[i].replace(/^\s*[-*•]\s+/, ''))); i++ }
      blocks.push({ type: 'ul', items })
    } else if (/^\s*\d+[.)]\s+/.test(line)) {
      const items = []
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) { items.push(parseInline(lines[i].replace(/^\s*\d+[.)]\s+/, ''))); i++ }
      blocks.push({ type: 'ol', items })
    } else {
      const para = []
      while (i < lines.length && lines[i].trim() && !isTableRow(lines[i]) && !/^\s*([-*•]|\d+[.)])\s+/.test(lines[i])) { para.push(lines[i].trim()); i++ }
      blocks.push({ type: 'p', inline: parseInline(para.join(' ')) })
    }
  }
  return blocks
}
