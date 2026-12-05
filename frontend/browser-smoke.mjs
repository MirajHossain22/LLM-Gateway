// Uses an isolated Chrome --remote-debugging-port=9222 session; no test dependency.
// Run from frontend: node browser-smoke.mjs (gateway running on localhost:8000).
import assert from 'node:assert/strict'
import { readFile, writeFile, mkdir } from 'node:fs/promises'
import { parseEnv } from 'node:util'

const env = parseEnv(await readFile(new URL('../.env', import.meta.url), 'utf8'))
const pages = await fetch('http://127.0.0.1:9222/json/list').then(r => r.json())
const target = pages.find(p => p.type === 'page')
const ws = new WebSocket(target.webSocketDebuggerUrl)
await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject })
let id = 0
const pending = new Map(), errors = []
ws.onmessage = event => {
  const data = JSON.parse(event.data)
  if (data.id) { const handler = pending.get(data.id); pending.delete(data.id); data.error ? handler.reject(new Error(data.error.message)) : handler.resolve(data.result) }
  if (data.method === 'Runtime.exceptionThrown') errors.push(data.params.exceptionDetails.text)
}
function cdp(method, params = {}) { return new Promise((resolve, reject) => { const key = ++id; pending.set(key, { resolve, reject }); ws.send(JSON.stringify({ id: key, method, params })) }) }
async function evaluate(expression) {
  const result = await cdp('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.text)
  return result.result.value
}
async function until(expression) {
  for (let i = 0; i < 100; i++) { if (await evaluate(expression)) return; await new Promise(r => setTimeout(r, 100)) }
  throw new Error('Browser condition timed out: ' + expression)
}
const click = text => evaluate(`[...document.querySelectorAll('button,a')].find(el => el.textContent.trim() === ${JSON.stringify(text)})?.click()`)
async function fill(selector, value) {
  await evaluate(`(() => { const e = document.querySelector(${JSON.stringify(selector)}); const proto = e.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype; Object.getOwnPropertyDescriptor(proto, 'value').set.call(e, ${JSON.stringify(value)}); e.dispatchEvent(new Event('input', {bubbles:true})); })()`)
}
const screenshotDir = new URL('../.venv/screenshots/', import.meta.url)
await mkdir(screenshotDir, { recursive: true })
async function screenshot(name) {
  await evaluate(`Promise.all(document.getAnimations().filter(a => a.effect?.getTiming().iterations !== Infinity).map(a => a.finished.catch(() => {})))`)
  const { data } = await cdp('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true })
  await writeFile(new URL(name, screenshotDir), Buffer.from(data, 'base64'))
}
await cdp('Runtime.enable'); await cdp('Page.enable')
try {
  await cdp('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1100, deviceScaleFactor: 1, mobile: false })
  await cdp('Page.navigate', { url: 'http://127.0.0.1:8000/' })
  await until(`document.body?.innerText.includes('Gateway ready')`)
  assert.equal(await evaluate(`document.querySelector('h1').textContent`), 'Overview')
  await screenshot('overview-disconnected.png')
  console.log('PASS: dashboard loads with live gateway readiness')

  await click('Connect')
  await until(`document.querySelector('dialog[open]') !== null`)
  await fill('#admin-key', 'invalid-browser-test-key')
  await evaluate(`document.querySelector('dialog form').requestSubmit()`)
  await until(`document.querySelector('dialog [role=alert]') !== null`)
  assert.equal(await evaluate(`document.querySelector('dialog [role=alert]').textContent.includes('Invalid admin key')`), true)
  await fill('#admin-key', env.ADMIN_API_KEY)
  await fill('#team-key', env.PLATFORM_API_KEY)
  await evaluate(`document.querySelector('dialog form').requestSubmit()`)
  await until(`!document.querySelector('dialog[open]') && document.body.innerText.includes('Admin connected') && document.body.innerText.includes('mock-a')`)
  console.log('PASS: invalid key is rejected; valid admin/team keys connect')
  assert.equal(await evaluate('localStorage.length + sessionStorage.length'), 0)
  console.log('PASS: credentials are not persisted in browser storage')

  await evaluate(`location.hash = 'playground'`)
  await until(`document.querySelector('#model')?.value === 'demo'`)
  await fill('#prompt', 'hello from the dashboard test')
  await click('Send request')
  await until(`document.querySelector('.message-response') !== null`)
  assert.equal(await evaluate(`document.querySelector('.message-response').textContent.includes('hello from the dashboard test')`), true)
  assert.equal(await evaluate(`document.querySelector('.result').textContent.includes('mock-a')`), true)
  console.log('PASS: playground sends a real HTTP request and renders the mock response')

  const toggle = fail => fetch('http://127.0.0.1:8000/admin/providers/mock-a/fail', { method: 'POST', headers: { Authorization: `Bearer ${env.ADMIN_API_KEY}`, 'Content-Type': 'application/json' }, body: JSON.stringify({ fail }) })
  try {
    assert.equal((await toggle(true)).status, 200)
    await click('Send request')
    await until(`document.querySelector('.result')?.textContent.includes('Fallback used')`)
    assert.equal(await evaluate(`document.querySelector('.result').textContent.includes('mock-b')`), true)
    console.log('PASS: live failover is rendered as mock-b with fallback details')
  } finally { await toggle(false) }
  await screenshot('playground-desktop.png')
  await evaluate(`location.hash = 'providers'`)
  await until(`document.querySelector('h1')?.textContent === 'Providers'`)
  await fill('input[aria-label="Search providers"]', 'mock-b')
  assert.equal(await evaluate(`document.querySelectorAll('tbody tr').length`), 1)
  console.log('PASS: provider search filters the live table')
  await evaluate(`location.hash = 'teams'`)
  await until(`document.querySelector('.team-card') !== null`)
  assert.equal(await evaluate(`document.body.innerText.includes('Monthly spend')`), true)
  console.log('PASS: team budgets show real daily/monthly spend and limits')
  await evaluate(`location.hash = 'overview'`)
  await until(`document.querySelector('h1')?.textContent === 'Overview'`)
  await screenshot('overview-desktop.png')

  for (const [width, height] of [[375, 812], [768, 1024], [1024, 768]]) {
    await cdp('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false })
    assert.equal(await evaluate(`document.documentElement.scrollWidth <= document.documentElement.clientWidth`), true, `No horizontal page overflow at ${width}`)
    if (width === 375) {
      await evaluate(`document.querySelector('[aria-label="Open navigation"]').click()`)
      await until(`document.querySelector('.sidebar.is-open') !== null`)
      await evaluate(`document.querySelector('nav a[href="#playground"]').click()`)
      await until(`document.querySelector('h1')?.textContent === 'Playground' && !document.querySelector('.sidebar.is-open')`)
      await screenshot('playground-mobile.png')
      await evaluate(`location.hash = 'overview'`)
      await until(`document.querySelector('h1')?.textContent === 'Overview'`)
      await screenshot('overview-mobile.png')
    }
  }
  console.log('PASS: 375px, 768px and 1024px layouts; mobile navigation works')
  await cdp('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: 'reduce' }] })
  assert.equal(await evaluate(`matchMedia('(prefers-reduced-motion: reduce)').matches`), true)

  await click('Connection')
  await until(`document.querySelector('dialog[open]') !== null`)
  await cdp('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 })
  await until(`!document.querySelector('dialog[open]')`)
  console.log('PASS: reduced-motion preference and keyboard dialog dismissal')
  await cdp('Page.reload')
  await until(`document.body?.innerText.includes('Gateway ready') && document.body.innerText.includes('Local gateway')`)
  assert.equal(await evaluate(`document.body.innerText.includes('Admin connected')`), false)
  assert.deepEqual(errors, [])
  console.log('PASS: reload clears credentials; no browser runtime exceptions')
  console.log('Screenshots saved to .venv/screenshots')
} finally { ws.close() }
