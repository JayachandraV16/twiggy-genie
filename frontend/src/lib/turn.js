// How one assistant message grows while the server streams events. Pure functions, so they can be tested.
//   assistant message = { role: 'assistant', parts: [ {type:'tool', ...} | {type:'text', text, provider} ], error }

export const newAssistant = () => ({ role: 'assistant', parts: [], error: null })

export function applyEvent(message, kind, data) {
  const parts = [...message.parts]
  if (kind === 'tool_call') {
    parts.push({ type: 'tool', name: data.name, args: data.args ?? {}, status: 'running', data: null, text: '' })
  } else if (kind === 'tool_result') {
    let index = -1
    for (let i = parts.length - 1; i >= 0; i--) {
      if (parts[i].type === 'tool' && parts[i].name === data.name && parts[i].status === 'running') { index = i; break }
    }
    if (index >= 0) {
      const status = data.ok ? 'ok' : data.blocked ? 'blocked' : 'error'
      parts[index] = { ...parts[index], status, data: data.data ?? null, text: data.text ?? '' }
    }
  } else if (kind === 'text') {
    parts.push({ type: 'text', text: data.text ?? '', provider: data.provider ?? '' })
  } else if (kind === 'error') {
    return { ...message, parts, error: data.text ?? 'Something went wrong.' }
  }
  return { ...message, parts }
}

// Saved history from GET /api/chat only has text turns.
export function fromHistory(items) {
  return (items ?? []).map((m) =>
    m.role === 'user'
      ? { role: 'user', text: m.text }
      : { role: 'assistant', parts: [{ type: 'text', text: m.text, provider: '' }], error: null })
}

// The last successful preview_order in the conversation: it fills the confirmation card.
export function lastPreview(messages) {
  for (let i = messages.length - 1; i >= 0; i--) {
    const m = messages[i]
    if (m.role !== 'assistant') continue
    for (let j = m.parts.length - 1; j >= 0; j--) {
      const p = m.parts[j]
      if (p.type === 'tool' && p.name === 'preview_order' && p.status === 'ok') return p.data
    }
  }
  return null
}

export const CART_TOOLS = new Set(['add_to_cart', 'update_cart_item', 'place_order'])
