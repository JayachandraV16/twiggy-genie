import { ALLERGENS, CITIES, DIETS } from '../lib/format.js'

// The fields that sign-up and the profile page share. `value` is an object; `onChange` gets the new object.
export default function ProfileFields({ value, onChange }) {
  const set = (field, v) => onChange({ ...value, [field]: v })
  const toggle = (name) =>
    set('allergens', value.allergens.includes(name) ? value.allergens.filter((a) => a !== name) : [...value.allergens, name])

  return (
    <>
      <label>Name
        <input value={value.name} maxLength={100} onChange={(e) => set('name', e.target.value)} autoComplete="name" />
      </label>
      <div className="row">
        <label>City
          <select value={value.city} onChange={(e) => set('city', e.target.value)}>
            <option value="">Choose a city</option>
            {CITIES.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </label>
        <label>Diet
          <select value={value.diet} onChange={(e) => set('diet', e.target.value)}>
            {DIETS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
          </select>
        </label>
      </div>
      <label>Delivery address
        <input value={value.address} maxLength={300} onChange={(e) => set('address', e.target.value)} autoComplete="street-address" />
      </label>
      <label>Default budget per order (₹, optional)
        <input type="number" min="1" max="100000" inputMode="numeric" value={value.budget}
          onChange={(e) => set('budget', e.target.value)} />
      </label>
      <fieldset>
        <legend>Allergies. Genie never shows these dishes.</legend>
        <div className="chips">
          {ALLERGENS.map((a) => (
            <label key={a} className={value.allergens.includes(a) ? 'chip on' : 'chip'}>
              <input type="checkbox" checked={value.allergens.includes(a)} onChange={() => toggle(a)} />
              {a.replace('_', ' ')}
            </label>
          ))}
        </div>
      </fieldset>
    </>
  )
}

export const emptyProfile = { name: '', city: '', diet: 'veg', address: '', budget: '', allergens: [] }

export const fromUser = (u) => ({
  name: u.name ?? '', city: u.city ?? '', diet: u.diet ?? 'veg', address: u.address ?? '',
  budget: u.default_budget ?? '', allergens: u.allergens ?? [],
})

// What the server expects. A blank budget is "no default budget".
export const toBody = (p) => ({
  name: p.name, city: p.city, diet: p.diet, address: p.address, allergens: p.allergens,
  default_budget: p.budget === '' ? null : Number(p.budget),
})
