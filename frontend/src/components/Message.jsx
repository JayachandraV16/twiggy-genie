import { TOOL_LABELS, shorten } from '../lib/format.js'
import Markdown from './Markdown.jsx'

const ICON = { running: '…', ok: '✓', blocked: '⛔', error: '!' }
const WORDS = { running: 'working', ok: 'done', blocked: 'blocked by a safety rule', error: 'refused' }

// One tool call in the trace. Open it to see exactly what Genie asked and what the server answered.
function ToolStep({ part }) {
  return (
    <details className={`tool ${part.status}`}>
      <summary>
        <span className="icon" aria-hidden="true">{ICON[part.status]}</span>
        {TOOL_LABELS[part.name] ?? part.name}
        <span className="muted"> · {WORDS[part.status]}</span>
      </summary>
      <div className="tool-body">
        <div className="label">Asked</div>
        <pre>{shorten(part.args)}</pre>
        <div className="label">{part.status === 'ok' ? 'Answer' : 'Message'}</div>
        <pre>{part.status === 'running' ? 'Waiting for the server…' : shorten(part.status === 'ok' ? part.data : part.text)}</pre>
      </div>
    </details>
  )
}

export default function Message({ message, live }) {
  if (message.role === 'user') return <div className="msg user"><div className="bubble">{message.text}</div></div>
  const empty = message.parts.length === 0 && !message.error
  return (
    <div className="msg genie">
      <div className="avatar" aria-hidden="true">G</div>
      <div className="stack">
        {message.parts.map((p, i) =>
          p.type === 'tool'
            ? <ToolStep key={i} part={p} />
            : <div className="bubble" key={i}><Markdown text={p.text} /></div>)}
        {live && empty && <div className="bubble typing" aria-label="Genie is thinking"><span /><span /><span /></div>}
        {message.error && <div className="alert" role="alert">{message.error}</div>}
      </div>
    </div>
  )
}
