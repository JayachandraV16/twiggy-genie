// Server-Sent Events parser. The server sends blocks like:  event: text\ndata: {"text": "hi"}\n\n
// A network chunk can end in the middle of a block, so we keep the unfinished part for the next chunk.

export function parseSSE(buffer) {
  const blocks = buffer.replaceAll('\r\n', '\n').split('\n\n')
  const rest = blocks.pop() // the last piece is not finished yet (or empty)
  const events = []
  for (const block of blocks) {
    let kind = 'message'
    const data = []
    for (const line of block.split('\n')) {
      if (line.startsWith('event:')) kind = line.slice(6).trim()
      else if (line.startsWith('data:')) data.push(line.slice(5).trimStart())
    }
    if (!data.length) continue
    try {
      events.push({ kind, data: JSON.parse(data.join('\n')) })
    } catch {
      // a damaged block is skipped; the rest of the stream still works
    }
  }
  return { events, rest }
}
