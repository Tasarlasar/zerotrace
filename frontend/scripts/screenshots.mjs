// Captures the four main pages (plus two detail views) of the running UI as PNGs.
// Needs the API on :8000 and the web UI on :5173 with scenario data loaded (see docs/VERIFICATION_G4.md).
// Usage: node scripts/screenshots.mjs [outDir]
import { chromium } from 'playwright'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'

const BASE = process.env.ZT_WEB ?? 'http://localhost:5173'
const API = process.env.ZT_API ?? 'http://localhost:8000/api/v1'
const OUT = resolve(process.argv[2] ?? '../docs/screenshots')
const PASSWORD = 'ChangeMe-demo1'
mkdirSync(OUT, { recursive: true })

async function login(page, username) {
  await page.goto(`${BASE}/login`)
  await page.selectOption('select', username)
  await page.fill('input[type=password]', PASSWORD)
  await page.click('button[type=submit]')
  await page.waitForURL(`${BASE}/`)
}

async function scenarioIncidentId() {
  const r = await fetch(`${API}/auth/login`, { method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ username: 'qm', password: PASSWORD }) })
  const { token } = await r.json()
  const list = await (await fetch(`${API}/incidents`, { headers: { authorization: `Bearer ${token}` } })).json()
  const inc = list.items.find((i) => i.n_complaints === 5 && i.novel)
  if (!inc) throw new Error('scenario 1 incident not found; run demo-replay first')
  return inc.id
}

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } })
const failures = []
const shot = async (name, ready) => {
  try {
    await ready()
    await page.waitForTimeout(700)
    await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: true })
    console.log(`saved ${name}.png`)
  } catch (e) {
    failures.push(`${name}: ${e.message}`)
    console.error(`FAILED ${name}: ${e.message}`)
  }
}

const id = await scenarioIncidentId()
await login(page, 'qm')
await shot('01-incident-command-centre', async () => {
  await page.goto(`${BASE}/`)
  await page.waitForSelector('table[aria-label=Incidents] tbody tr')
})
await shot('02-incident-overview-explanation', async () => {
  await page.goto(`${BASE}/incidents/${id}`)
  await page.waitForSelector('text=Why these complaints are linked')
})
await shot('03-incident-scope', async () => {
  await page.goto(`${BASE}/incidents/${id}/scope`)
  await page.waitForSelector('text=Batches')
  await page.waitForSelector('text=B380')
})
await shot('04-investigation-workspace', async () => {
  await page.goto(`${BASE}/incidents/${id}/investigation`)
  await page.waitForSelector('table[aria-label="Check plan"]')
  await page.waitForSelector('text=Hypotheses (unproven)')
})
await shot('05-customer-resolution', async () => {
  await page.goto(`${BASE}/incidents/${id}/resolution`)
  await page.waitForSelector('text=Blocked:')
})
await shot('06-quality-overview', async () => {
  await page.goto(`${BASE}/quality`)
  await page.waitForSelector('text=Recurring issues (chronic list)')
  await page.waitForSelector('[data-testid=kpi-K1]')
  await page.waitForSelector('.recharts-bar-rectangle')
})
await browser.close()
if (failures.length) {
  console.error(failures.join('\n'))
  process.exit(1)
}
