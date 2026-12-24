import { parseMarkdown } from '../lib/markdown.js'

// Turns the parsed blocks into React elements. Text goes in as text, never as HTML.
function Inline({ parts }) {
  return parts.map((p, i) => (p.t === 'bold' ? <strong key={i}>{p.v}</strong> : <span key={i}>{p.v}</span>))
}

export default function Markdown({ text }) {
  return parseMarkdown(text).map((b, i) => {
    if (b.type === 'ul') return <ul key={i}>{b.items.map((it, j) => <li key={j}><Inline parts={it} /></li>)}</ul>
    if (b.type === 'ol') return <ol key={i}>{b.items.map((it, j) => <li key={j}><Inline parts={it} /></li>)}</ol>
    if (b.type === 'table') {
      return (
        <div className="table-wrap" key={i}>
          <table>
            <thead><tr>{b.header.map((c, j) => <th key={j}><Inline parts={c} /></th>)}</tr></thead>
            <tbody>{b.rows.map((r, j) => <tr key={j}>{r.map((c, k) => <td key={k}><Inline parts={c} /></td>)}</tr>)}</tbody>
          </table>
        </div>
      )
    }
    return <p key={i}><Inline parts={b.inline} /></p>
  })
}
