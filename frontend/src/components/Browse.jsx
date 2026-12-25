import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'
import { CUISINES, EMPTY_FILTERS, addState, buildBrowseQuery, groupByRestaurant } from '../lib/browse.js'
import { rupees } from '../lib/format.js'

const VEG = { veg: 'Veg', egg: 'Egg', nonveg: 'Non-veg' }

function DishRow({ dish, cart, onAdd, busy, blocked }) {
  const state = blocked ? { ok: false, why: blocked } : addState(dish, cart)
  return (
    <li className={state.ok ? 'dish' : 'dish off'}>
      <div className="dish-main">
        <div><strong>{dish.name}</strong> <span className={`vt ${dish.veg_type}`}>{VEG[dish.veg_type] ?? dish.veg_type}</span></div>
        <div className="muted small">
          ★ {dish.rating} · {'🌶'.repeat(Math.min(dish.spice_level, 5)) || 'mild'}
          {dish.eta_minutes != null && <> · about {dish.eta_minutes} min</>}
          {dish.allergens?.length > 0 && <> · contains {dish.allergens.join(', ').replaceAll('_', ' ')}</>}
        </div>
        {!state.ok && <div className="small why">{state.why}</div>}
      </div>
      <div className="dish-side">
        <strong>{rupees(dish.price)}</strong>
        <button disabled={!state.ok || busy} onClick={() => onAdd(dish.dish_id)}>Add</button>
      </div>
    </li>
  )
}

// Find dishes and add them to the cart yourself. The server hides or blocks what does not fit your diet and allergies.
export default function Browse({ cart, onAdd, busy }) {
  const [filters, setFilters] = useState(EMPTY_FILTERS)
  const [results, setResults] = useState(null)
  const [menu, setMenu] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const set = (k, v) => setFilters((f) => ({ ...f, [k]: v }))

  const search = useCallback(async (f) => {
    setLoading(true)
    setError('')
    try {
      const q = buildBrowseQuery(f)
      setResults(await api('GET', '/api/browse' + (q ? `?${q}` : '')))
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { search(EMPTY_FILTERS) }, [search])

  async function openMenu(id) {
    setError('')
    try {
      setMenu(await api('GET', `/api/browse/menu/${id}`))
    } catch (e) {
      setError(e.message)
    }
  }

  if (menu) {
    return (
      <section className="card browse" aria-label="Menu">
        <div className="chat-head">
          <button className="link" onClick={() => setMenu(null)}>← Back to results</button>
          <span className="muted">{menu.open_hours}{menu.open_now ? '' : ' · closed now'}</span>
        </div>
        <div className="browse-body">
          <h2>{menu.name}</h2>
          <p className="muted">{menu.cuisine} · {menu.city} · ★ {menu.rating}</p>
          {error && <div className="alert" role="alert">{error}</div>}
          <ul className="dishes">
            {menu.dishes.map((d) => (
              <DishRow key={d.dish_id} dish={{ ...d, restaurant_id: menu.restaurant_id, restaurant_name: menu.name, open_now: menu.open_now }}
                cart={cart} onAdd={onAdd} busy={busy} blocked={d.allowed ? '' : d.blocked_reason ?? 'Not allowed for you'} />
            ))}
          </ul>
        </div>
      </section>
    )
  }

  const groups = groupByRestaurant(results?.dishes)
  return (
    <section className="card browse" aria-label="Browse dishes">
      <form className="filters" onSubmit={(e) => { e.preventDefault(); search(filters) }}>
        <input aria-label="Search" placeholder="Search a dish, a restaurant or a cuisine" value={filters.query} onChange={(e) => set('query', e.target.value)} />
        <select aria-label="Cuisine" value={filters.cuisine} onChange={(e) => set('cuisine', e.target.value)}>
          <option value="">Any cuisine</option>
          {CUISINES.map((c) => <option key={c}>{c}</option>)}
        </select>
        <input aria-label="Highest price in rupees" inputMode="numeric" placeholder="Max ₹" value={filters.max_price} onChange={(e) => set('max_price', e.target.value)} />
        <select aria-label="Lowest rating" value={filters.min_rating} onChange={(e) => set('min_rating', e.target.value)}>
          <option value="">Any rating</option>
          {['3', '3.5', '4', '4.5'].map((r) => <option key={r} value={r}>★ {r}+</option>)}
        </select>
        <input aria-label="Longest delivery time in minutes" inputMode="numeric" placeholder="Max min" value={filters.max_eta_minutes} onChange={(e) => set('max_eta_minutes', e.target.value)} />
        <label className="check"><input type="checkbox" checked={filters.veg_only} onChange={(e) => set('veg_only', e.target.checked)} /> Veg only</label>
        <label className="check"><input type="checkbox" checked={filters.spicy} onChange={(e) => set('spicy', e.target.checked)} /> Spicy</label>
        <button className="primary" disabled={loading}>{loading ? 'Searching…' : 'Search'}</button>
      </form>
      <div className="browse-body">
        {error && <div className="alert" role="alert">{error}</div>}
        {results && <p className="muted">{results.count} dishes that fit your diet and allergies, open now in your city. Showing the first {results.dishes.length}.</p>}
        {groups.map((g) => (
          <div className="rest" key={g.id}>
            <h3><button className="link" onClick={() => openMenu(g.id)}>{g.name}</button> <span className="muted small">{g.cuisine} · ★ {g.rating}</span></h3>
            <ul className="dishes">{g.dishes.map((d) => <DishRow key={d.dish_id} dish={d} cart={cart} onAdd={onAdd} busy={busy} />)}</ul>
          </div>
        ))}
        {results && results.count === 0 && <p>No dish matches. Try fewer filters.</p>}
      </div>
    </section>
  )
}
