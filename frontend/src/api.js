import { errorText } from './lib/format.js'
import { parseSSE } from './lib/sse.js'

export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.status = status
  }
}

// One place for every request. The login cookie is sent by the browser; the page never sees it.
export async function api(method, path, body) {
  let res
  try {
    res = await fetch(path, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: 'same-origin',
    })
  } catch {
    throw new ApiError('Cannot reach the server. Check your connection and try again.', 0)
  }
  if (res.status === 204) return null
  let data = null
  try {
    data = await res.json()
  } catch {
    // no JSON body: errorText() gives a general sentence
  }
  if (!res.ok) throw new ApiError(errorText(data, res.status), res.status)
  return data
}

// Sends one chat message and calls onEvent(kind, data) for each event as it arrives.
export async function streamChat(message, onEvent) {
  let res
  try {
    res = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message }),
      credentials: 'same-origin',
    })
  } catch {
    throw new ApiError('Cannot reach the server. Check your connection and try again.', 0)
  }
  if (!res.ok) {
    let data = null
    try {
      data = await res.json()
    } catch {
      // keep null
    }
    throw new ApiError(errorText(data, res.status), res.status)
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const parsed = parseSSE(buffer)
      buffer = parsed.rest
      parsed.events.forEach((e) => onEvent(e.kind, e.data))
    }
  } catch {
    throw new ApiError('The connection was lost. Your cart and history are safe. Please try again.', 0)
  }
  parseSSE(buffer + decoder.decode() + '\n\n').events.forEach((e) => onEvent(e.kind, e.data))
}
