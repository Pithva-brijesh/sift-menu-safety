import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

const NAV = [
  ['overview', 'Overview', '⌂'], ['dishes', 'All dishes', '◫'],
  ['review', 'Review queue', '◎'], ['customer', 'Customer preview', '◌'], ['reports', 'Reports', '↗'],
]
const ALLERGENS = ['nuts', 'dairy', 'gluten']
const title = (s) => s?.replaceAll('_', ' ').toLowerCase().replace(/\b\w/g, (x) => x.toUpperCase()) || '—'

async function request(url, options) {
  const response = await fetch(url, options)
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw new Error(body.detail || `Request failed (${response.status})`)
  }
  return response.json()
}

function Badge({ value }) {
  const key = (value || 'UNKNOWN').toLowerCase().replaceAll('_', '-')
  return <span className={`badge ${key}`}>{title(value)}</span>
}

function App() {
  const [page, setPage] = useState('overview')
  const [mode, setMode] = useState('rules-only')
  const [dashboard, setDashboard] = useState(null)
  const [dishes, setDishes] = useState([])
  const [review, setReview] = useState([])
  const [audit, setAudit] = useState([])
  const [query, setQuery] = useState('')
  const [dietFilter, setDietFilter] = useState('ALL')
  const [allergenFilter, setAllergenFilter] = useState('ALL')
  const [customer, setCustomer] = useState({ items: [], notice: '' })
  const [selected, setSelected] = useState(null)
  const [checked, setChecked] = useState([])
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const booted = useRef(false)

  const refresh = useCallback(async () => {
    const [summary, menu, queue, log] = await Promise.all([
      request('/api/dashboard'), request('/api/dishes?limit=500'), request('/api/review'), request('/api/audit'),
    ])
    setDashboard(summary); setMode(summary.mode || 'rules-only'); setDishes(menu.items); setReview(queue.items); setAudit(log.items)
    return summary
  }, [])

  useEffect(() => {
    refresh().then((summary) => {
      if (!summary.total && !booted.current) { booted.current = true; runTagging('rules-only') }
    }).catch((e) => setError(e.message))
  }, [refresh])

  const runTagging = async (chosenMode = mode, csvText = null) => {
    setBusy(true); setError(''); setMessage('Reading menu and checking ingredient signals…')
    try {
      const result = await request('/api/run', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode: chosenMode, csv_text: csvText }) })
      await refresh()
      setMessage(`${result.total} dishes tagged · ${result.needs_review} need a human check`)
      setPage('overview')
    } catch (e) { setError(e.message); setMessage('') }
    finally { setBusy(false) }
  }

  const filteredDishes = useMemo(() => dishes.filter((dish) => {
    const matches = `${dish.dish_name} ${dish.restaurant} ${dish.description}`.toLowerCase().includes(query.toLowerCase())
    return matches && (dietFilter === 'ALL' || dish.diet === dietFilter)
  }), [dishes, query, dietFilter])

  useEffect(() => {
    if (page !== 'customer') return
    const params = new URLSearchParams()
    if (dietFilter !== 'ALL') params.set('diet', dietFilter)
    if (allergenFilter !== 'ALL') params.set('allergen', allergenFilter)
    request(`/api/customer?${params}`).then(setCustomer).catch((e) => setError(e.message))
  }, [page, dietFilter, allergenFilter, dashboard])

  const decide = async (dish, action, edit = null) => {
    try {
      await request(`/api/review/${dish.dish_id}/decision`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action, ...(edit || {}) }) })
      setSelected(null); setChecked([]); setMessage('Human decision saved to the audit log.'); await refresh()
    } catch (e) { setError(e.message) }
  }

  const bulkApprove = async () => {
    try {
      await request('/api/review/bulk', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'approve', dish_ids: checked }) })
      setChecked([]); setMessage('Identical dishes approved and logged.'); await refresh()
    } catch (e) { setError(e.message) }
  }

  const upload = async (event) => {
    const file = event.target.files?.[0]
    if (!file) return
    try { await runTagging(mode, await file.text()) } catch (e) { setError(e.message) }
    event.target.value = ''
  }

  const checkRow = (item, on) => setChecked((current) => on ? [...current, item.dish_id] : current.filter((id) => id !== item.dish_id))
  const allCheckedRows = review.filter((item) => checked.includes(item.dish_id))
  const canBulk = checked.length > 1 && new Set(allCheckedRows.map((row) => row.text_hash)).size === 1

  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><span className="brand-mark"><i /></span><span>sift<span className="brand-period">.</span></span></div>
      <div className="side-caption">MENU SAFETY WORKSPACE</div>
      <nav>{NAV.map(([id, label, icon]) => <button className={`nav-item ${page === id ? 'active' : ''}`} key={id} onClick={() => { setPage(id); setError('') }}>
        <span className="nav-icon">{icon}</span><span>{label}</span>{id === 'review' && <b className="nav-count">{review.length}</b>}
      </button>)}</nav>
      <div className="sidebar-bottom"><div className="mode-dot" /><div><span className="tiny">ACTIVE ENGINE</span><strong>{mode === 'combined' ? 'Rules + model' : 'Rules only'}</strong></div><span className="tiny-pill">LOCAL</span></div>
    </aside>

    <main className="main-area">
      <header className="topbar"><div className="breadcrumb">WORKSPACE <span>/</span> {NAV.find((n) => n[0] === page)?.[1].toUpperCase()}</div><div className="top-actions">
        <label className="mode-select"><span>MODE</span><select value={mode} onChange={(e) => setMode(e.target.value)}><option value="rules-only">Rules only</option><option value="combined">Rules + LLM</option></select></label>
        <div className="avatar">S</div>
      </div></header>

      <div className="content">
        {error && <div className="notice error"><span>!</span>{error}<button onClick={() => setError('')}>Dismiss</button></div>}
        {message && !error && <div className="notice"><span>✓</span>{message}<button onClick={() => setMessage('')}>Dismiss</button></div>}
        {page === 'overview' && <Overview dashboard={dashboard} review={review} dishes={dishes} busy={busy} mode={mode} run={runTagging} upload={upload} openDish={setSelected} go={setPage} />}
        {page === 'dishes' && <DishesPage rows={filteredDishes} query={query} setQuery={setQuery} diet={dietFilter} setDiet={setDietFilter} openDish={setSelected} />}
        {page === 'review' && <ReviewPage rows={review} checked={checked} checkRow={checkRow} bulk={bulkApprove} canBulk={canBulk} openDish={setSelected} />}
        {page === 'customer' && <CustomerPage data={customer} diet={dietFilter} setDiet={setDietFilter} allergen={allergenFilter} setAllergen={setAllergenFilter} />}
        {page === 'reports' && <ReportsPage dashboard={dashboard} audit={audit} />}
      </div>
    </main>
    {selected && <DetailPanel dish={selected} close={() => setSelected(null)} decide={decide} />}
  </div>
}

function PageIntro({ eyebrow, title: heading, sub, action }) {
  return <div className="page-intro"><div><div className="eyebrow">{eyebrow}</div><h1>{heading}</h1><p>{sub}</p></div>{action}</div>
}

function Overview({ dashboard, review, dishes, busy, mode, run, upload, openDish, go }) {
  const total = dashboard?.total || 0
  const reviewed = dashboard?.auto_approved || 0
  const pending = dashboard?.needs_review || 0
  return <>
    <PageIntro eyebrow="THE MENU, MADE LEGIBLE" title={<>Good decisions<br /><em>start with good data.</em></>} sub="A careful first pass across every dish. Anything unclear lands with a person." action={<button className="button primary" disabled={busy} onClick={() => run(mode)}><span className={busy ? 'spin' : ''}>{busy ? '◌' : '↻'}</span>{busy ? 'Tagging menu' : 'Run tagging'}</button>} />
    <div className="run-strip"><div className="run-mark">✳</div><div><strong>{mode === 'combined' ? 'Rules + model mode' : 'Rules-only mode'}</strong><span>{mode === 'combined' ? 'Model disagreements and uncertainty go to review.' : 'Unclear descriptions stay out of customer-safe filters.'}</span></div><label className="upload-link">Upload a menu <input type="file" accept=".csv,text/csv" onChange={upload} /></label><span className="strip-sep" /><button className="text-button" onClick={() => run(mode)}>Use bundled sample ↗</button></div>
    <section className="stats-grid">
      <StatCard label="Dishes in this run" value={total} note="Across the current menu" icon="◫" />
      <StatCard label="Auto-approved" value={reviewed} note="Clear enough for the catalogue" icon="✓" tone="green" />
      <StatCard label="Needs a human" value={pending} note="Sorted by allergy risk" icon="◎" tone="orange" />
      <StatCard label="Restaurants" value={Object.keys(dashboard?.by_restaurant || {}).length} note="In the current dataset" icon="⌂" />
    </section>
    <div className="overview-grid">
      <section className="panel distribution"><div className="panel-heading"><div><div className="eyebrow">TAG DISTRIBUTION</div><h2>What we found</h2></div><button className="quiet-link" onClick={() => go('reports')}>Full report ↗</button></div>
        <div className="tag-bars">{['nuts', 'dairy', 'gluten'].map((key) => <Distribution key={key} name={key} counts={dashboard?.allergens?.[key] || {}} total={total} />)}</div>
        <div className="legend"><span><i className="dot contains" />Contains</span><span><i className="dot may" />May contain</span><span><i className="dot nd" />Not detected</span><span><i className="dot unknown" />Unknown</span></div>
        <div className="small-note">“Not detected” describes the menu text; confirm with the restaurant if you have an allergy.</div>
      </section>
      <section className="panel review-preview"><div className="panel-heading"><div><div className="eyebrow">NEXT UP</div><h2>Review queue <span className="counter">{review.length}</span></h2></div><button className="quiet-link" onClick={() => go('review')}>Open queue ↗</button></div>
        {review.slice(0, 4).map((item) => <button className="preview-item" key={item.dish_id} onClick={() => openDish(item)}><div className="dish-initial">{item.dish_name[0]}</div><div className="preview-copy"><strong>{item.dish_name}</strong><span>{item.restaurant}</span></div><span className="risk-pill">{item.allergens.nuts === 'MAY_CONTAIN' || item.allergens.nuts === 'CONTAINS' ? 'NUT RISK' : title(item.review_reasons[0])}</span><span className="arrow">↗</span></button>)}
        {!review.length && <div className="empty-state">Nothing waiting for review.</div>}
      </section>
    </div>
    <div className="footer-note"><span>01 / 04</span><span>Menu text is a signal, not a recipe declaration.</span><span>BUILT FOR CAREFUL REVIEW</span></div>
  </>
}

function StatCard({ label, value, note, icon, tone = '' }) {
  return <div className={`stat-card ${tone}`}><div className="stat-top"><span>{label}</span><span className="stat-icon">{icon}</span></div><strong>{value}</strong><small>{note}</small></div>
}

function Distribution({ name, counts, total }) {
  const keys = [['CONTAINS', 'contains'], ['MAY_CONTAIN', 'may'], ['NOT_DETECTED', 'nd'], ['UNKNOWN', 'unknown']]
  return <div className="bar-row"><div className="bar-label">{title(name)}<span>{counts.CONTAINS || 0} contain</span></div><div className="stacked-bar">{keys.map(([key, cls]) => <div key={key} className={cls} style={{ width: `${total ? (counts[key] || 0) / total * 100 : 0}%` }} title={`${title(key)}: ${counts[key] || 0}`} />)}</div></div>
}

function DishesPage({ rows, query, setQuery, diet, setDiet, openDish }) {
  return <><PageIntro eyebrow="CATALOGUE / ALL ITEMS" title="Every dish, in context." sub="Search the menu text, inspect evidence, and see where each tag came from." action={<span className="row-count">{rows.length} dishes shown</span>} />
    <div className="toolbar"><div className="searchbox"><span>⌕</span><input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search dishes, restaurants, ingredients" /></div><select value={diet} onChange={(e) => setDiet(e.target.value)}><option value="ALL">All diet tags</option><option value="VEG">Veg</option><option value="EGG">Egg</option><option value="NON_VEG">Non-veg</option><option value="UNKNOWN">Unknown</option></select></div>
    <DishTable rows={rows} openDish={openDish} />
  </>
}

function DishTable({ rows, openDish, reviewMode = false, checked = [], checkRow }) {
  return <div className="table-wrap"><table><thead><tr>{reviewMode && <th className="check-col" />}<th>Dish / restaurant</th><th>Diet</th><th>Nuts</th><th>Dairy</th><th>Gluten</th><th>Tag source</th><th /></tr></thead><tbody>
    {rows.map((row) => <tr key={row.dish_id} onClick={() => openDish(row)}>{reviewMode && <td onClick={(e) => e.stopPropagation()}><input type="checkbox" checked={checked.includes(row.dish_id)} onChange={(e) => checkRow(row, e.target.checked)} /></td>}<td><div className="table-dish"><strong>{row.dish_name}</strong><span>{row.restaurant}</span></div></td><td><Badge value={row.diet} /></td>{ALLERGENS.map((a) => <td key={a}><Badge value={row.allergens[a]} /></td>)}<td><span className="source-label"><i />{row.source === 'rule+llm' ? 'Rule + LLM' : title(row.source)}</span></td><td><span className="row-arrow">↗</span></td></tr>)}
    {!rows.length && <tr><td colSpan={reviewMode ? 8 : 7}><div className="empty-state">No dishes match these filters.</div></td></tr>}
  </tbody></table></div>
}

function ReviewPage({ rows, checked, checkRow, bulk, canBulk, openDish }) {
  return <><PageIntro eyebrow="HUMAN-IN-THE-LOOP" title="The careful second pass." sub="Possible nut exposure is surfaced first. Open a dish to approve it or correct the tags." action={<div className="review-total"><b>{rows.length}</b><span>awaiting review</span></div>} />
    <div className="review-toolbar"><div className="risk-key"><i />Higher allergy risk is shown first</div>{checked.length > 0 && <button className="button secondary" disabled={!canBulk} onClick={bulk}>Approve identical · {checked.length}</button>}</div>
    {!canBulk && checked.length > 1 && <div className="inline-hint">Bulk actions are available only when the selected dishes have identical restaurant and menu text.</div>}
    <DishTable rows={rows} openDish={openDish} reviewMode checked={checked} checkRow={checkRow} />
    <div className="small-note review-foot">Every decision is recorded with the previous value, new value, and timestamp.</div>
  </>
}

function CustomerPage({ data, diet, setDiet, allergen, setAllergen }) {
  return <><PageIntro eyebrow="CUSTOMER VIEW / SAFETY FILTERS" title="What a customer can see." sub="Only approved dishes with a “not detected” result appear for the chosen allergen." />
    <div className="customer-warning"><span>✳</span><div><strong>Menu text cannot confirm cross-contact.</strong><p>{data.notice || 'If you have an allergy, confirm ingredients and cross-contact with the restaurant.'}</p></div></div>
    <div className="filter-card"><div className="field"><label>DIET</label><select value={diet} onChange={(e) => setDiet(e.target.value)}><option value="ALL">Any diet</option><option value="VEG">Vegetarian</option><option value="EGG">Contains egg</option><option value="NON_VEG">Non-vegetarian</option></select></div><div className="field"><label>ALLERGEN</label><select value={allergen} onChange={(e) => setAllergen(e.target.value)}><option value="ALL">No allergen filter</option>{ALLERGENS.map((a) => <option key={a} value={a}>{title(a)} not detected</option>)}</select></div><span className="customer-count">{data.total || 0} dishes shown</span></div>
    <div className="customer-grid">{(data.items || []).map((item) => <article className="customer-card" key={item.dish_id}><div className="customer-card-top"><span className="dish-initial">{item.dish_name[0]}</span><Badge value={item.diet} /></div><h3>{item.dish_name}</h3><p>{item.restaurant}</p>{allergen !== 'ALL' && <span className="not-detected"><i />{title(allergen)} not detected</span>}<button onClick={() => alert('Please confirm ingredients and cross-contact with the restaurant if you have an allergy.')}>See details <span>↗</span></button></article>)}</div>
    {!data.items?.length && <div className="empty-state large">No approved dishes meet these filters. Unknown and pending dishes are kept out.</div>}
  </>
}

function ReportsPage({ dashboard, audit }) {
  const report = dashboard || {}
  return <><PageIntro eyebrow="REPORT / CURRENT RUN" title="A record you can stand behind." sub="Counts from the current tagging run, with dish-level exports for follow-up." action={<div className="export-actions"><a className="button secondary" href="/api/report?format=csv">Export CSV ↓</a><a className="button primary" href="/api/report?format=json">Export JSON ↓</a></div>} />
    <div className="report-summary"><div><span>ACTIVE MODE</span><b>{report.mode === 'combined' ? 'Rules + LLM' : 'Rules only'}</b></div><div><span>TOTAL</span><b>{report.total || 0}</b></div><div><span>AUTO-APPROVED</span><b>{report.auto_approved || 0}</b></div><div><span>REVIEW QUEUE</span><b>{report.needs_review || 0}</b></div></div>
    <div className="report-grid"><section className="panel"><div className="panel-heading"><div><div className="eyebrow">BY RESTAURANT</div><h2>Where the work sits</h2></div></div><div className="restaurant-list">{Object.entries(report.by_restaurant || {}).map(([name, counts]) => <div className="restaurant-row" key={name}><span>{name}</span><div className="mini-meter"><i style={{ width: `${counts.total ? counts.review / counts.total * 100 : 0}%` }} /></div><b>{counts.review} <small>of {counts.total}</small></b></div>)}</div></section>
      <section className="panel"><div className="panel-heading"><div><div className="eyebrow">ROUTING REASONS</div><h2>Why a person was needed</h2></div></div>{Object.entries(report.review_reasons || {}).map(([reason, count]) => <div className="reason-row" key={reason}><span>{title(reason)}</span><b>{count}</b></div>)}{!Object.keys(report.review_reasons || {}).length && <div className="empty-state">No review reasons in this run.</div>}</section></div>
    <section className="panel audit-panel"><div className="panel-heading"><div><div className="eyebrow">HUMAN DECISIONS</div><h2>Audit trail <span className="counter">{audit.length}</span></h2></div></div>{audit.slice(0, 8).map((entry) => <div className="audit-row" key={entry.id}><div><strong>{entry.new_value.dish_name}</strong><span>{entry.dish_id} · {entry.created_at.replace('T', ' ').slice(0, 19)} UTC</span></div><span>{entry.old_value.diet} → <b>{entry.new_value.diet}</b></span></div>)}{!audit.length && <div className="empty-state">Human decisions will appear here with before and after values.</div>}</section>
    <p className="small-note">Allergen results describe what was detected in menu text. They are not a guarantee of ingredient composition or cross-contact.</p>
  </>
}

function DetailPanel({ dish, close, decide }) {
  const [diet, setDiet] = useState(dish.diet)
  const [allergens, setAllergens] = useState({ ...dish.allergens })
  const [saving, setSaving] = useState(false)
  const save = async (action, edit = null) => { setSaving(true); await decide(dish, action, edit); setSaving(false) }
  return <div className="drawer-backdrop" onMouseDown={(e) => e.target === e.currentTarget && close()}><aside className="drawer">
    <div className="drawer-top"><span className="eyebrow">DISH DETAIL / {dish.dish_id}</span><button className="close-button" onClick={close}>×</button></div>
    <div className="drawer-title"><div className="eyebrow">{dish.restaurant}</div><h2>{dish.dish_name}</h2><p>{dish.description || 'No description provided.'}</p></div>
    <div className="detail-section"><div className="section-label">CURRENT TAGS <span>{title(dish.source)}</span></div><div className="detail-diet"><label>DIET</label><Badge value={dish.diet} /></div>{ALLERGENS.map((a) => <div className="detail-allergen" key={a}><span>{title(a)}</span><Badge value={dish.allergens[a]} /><small>{(dish.evidence?.[a] || []).join(', ') || 'No matching evidence in text'}</small></div>)}</div>
    {!!dish.review_reasons?.length && <div className="reason-box"><span>REVIEW REASONS</span>{dish.review_reasons.map((r) => <b key={r}>{title(r)}</b>)}</div>}
    <div className="edit-section"><div className="section-label">HUMAN DECISION</div><label>Diet<select value={diet} onChange={(e) => setDiet(e.target.value)}><option>VEG</option><option>EGG</option><option>NON_VEG</option><option>UNKNOWN</option></select></label>{ALLERGENS.map((a) => <label key={a}>{title(a)}<select value={allergens[a]} onChange={(e) => setAllergens({ ...allergens, [a]: e.target.value })}><option>CONTAINS</option><option>MAY_CONTAIN</option><option>NOT_DETECTED</option><option>UNKNOWN</option></select></label>)}</div>
    <div className="drawer-actions"><button className="button secondary" disabled={saving} onClick={() => save('approve')}>Approve current tags</button><button className="button primary" disabled={saving} onClick={() => save('edit', { diet, allergens })}>{saving ? 'Saving…' : 'Save edited tags'}</button></div>
    <p className="drawer-foot">A human decision is saved and stays in place on reruns unless the dish text changes.</p>
  </aside></div>
}

export default App
