// Everything on the page reads without this file. It plays the measured scenarios, and answers the visitor's hands.
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)]
const still = matchMedia('(prefers-reduced-motion: reduce)')
const pt = document.documentElement.lang.startsWith('pt'), L = pair => pair[pt ? 0 : 1]
const wait = ms => new Promise(r => setTimeout(r, still.matches ? 0 : ms))

// --- the bank: each scenario was run by the build; here it is only replayed ---
const demo = JSON.parse($('#demo').textContent), bench = $('.bench'), track = $('.track'), coin = $('.coin'), strong = $('.strong')
const outputs = [$('#bal-a'), $('#bal-b')], expected = [$('#exp-a'), $('#exp-b')], OPENING = [100, 0]
let turn = 0

function count(el, to, ms = 520) {
  const from = +el.textContent.replace('−', '-'), start = performance.now()
  if (still.matches || from === to) { el.textContent = String(to).replace('-', '−'); return }
  const mine = el.turn = (el.turn || 0) + 1
  requestAnimationFrame(function step(now) {
    if (el.turn !== mine) return
    const t = Math.min(1, Math.max(0, (now - start) / ms)), v = Math.round(from + (to - from) * (1 - (1 - t) ** 3))
    el.textContent = String(v).replace('-', '−')
    if (t < 1) requestAnimationFrame(step)
  })
}

async function travel(kind) {
  if (still.matches) return
  const end = track.clientWidth - coin.offsetWidth, at = (x, more = {}) => ({ transform: `translateX(${x}px) ${more.t || ''}`, opacity: more.o ?? 1 })
  const frames = {
    persistence: [at(0, { t: 'scale(.4)', o: 0 }), at(0), at(end * .55), at(end * .55, { t: 'scale(1.5)', o: 0 })],
    amount: [at(0, { t: 'scale(.4)', o: 0 }), at(0), at(end * .5), at(end, { t: 'scale(1.45)' }), at(end, { t: 'scale(1.45)', o: 0 })],
    rejection_state: [at(0, { t: 'scale(.4)', o: 0 }), at(0), at(end * .3), at(end * .3, { t: 'translateY(120px) rotate(70deg)', o: 0 })],
  }[kind] || [at(0, { t: 'scale(.4)', o: 0 }), at(0), at(end), at(end, { t: 'scale(.5)', o: 0 })]
  await coin.animate(frames, { duration: kind === 'idempotency' ? 620 : 950, easing: 'cubic-bezier(.6,0,.2,1)' }).finished.catch(() => {})
}

async function play(id) {
  const s = demo.find(d => d.id === id), mine = ++turn, stale = () => mine !== turn
  coin.getAnimations().forEach(a => a.cancel())
  coin.textContent = s.amount
  bench.classList.add('waiting')
  $$('.acct').forEach(a => a.classList.remove('wrong'))
  $$('.judge').forEach(j => j.classList.remove('stamp'))
  $('#story').textContent = L(s.story)
  $('#weak-check').textContent = s.weak.check
  $('#strong-check').textContent = s.strong.check
  outputs.forEach((o, i) => count(o, OPENING[i], 260))
  strong.dataset.pass = 'true'
  bench.dataset.state = 'ok'
  await wait(420); if (stale()) return
  await travel(id); if (stale()) return
  if (id === 'idempotency') { await travel(id); if (stale()) return }
  outputs.forEach((o, i) => count(o, s.seen[i]))
  await wait(480); if (stale()) return
  bench.classList.remove('waiting')
  $('.weak').classList.add('stamp')
  await wait(420); if (stale()) return
  strong.dataset.pass = String(s.strong.passed)
  strong.classList.add('stamp')
  bench.dataset.state = s.strong.passed ? 'ok' : 'broken'
  $('.bar').classList.toggle('on-ink', !s.strong.passed)
  $$('.acct').forEach((a, i) => {
    a.classList.toggle('wrong', s.seen[i] !== s.expected[i])
    expected[i].textContent = (pt ? 'deveria ter ' : 'should be ') + s.expected[i]
  })
  $('#end').textContent = L(s.end)
}
$$('.fault input').forEach(i => i.addEventListener('change', () => play(i.value)))
$('#again').addEventListener('click', () => play($('.fault input:checked').value))
// one opening move: the code breaks, the weak test does not notice
const first = $('.fault input[value=persistence]')
first.checked = true
play('persistence')

// --- header, sections ---
const bar = $('.bar'), hero = $('.hero')
new IntersectionObserver(([x]) => bar.classList.toggle('away', !x.isIntersecting), { rootMargin: '-72px 0px 0px' }).observe(hero)
const links = new Map($$('.bar nav a').map(a => [a.hash.slice(1), a]))
const spy = new IntersectionObserver(all => all.forEach(x => x.isIntersecting ? links.get(x.target.id).setAttribute('aria-current', 'true') : links.get(x.target.id).removeAttribute('aria-current')), { rootMargin: '-45% 0px -50%' })
links.forEach((_, id) => spy.observe(document.getElementById(id)))

// --- compare: the first time it is seen, the green moves aside once ---
const compare = $('.compare'), range = $('input', compare), put = v => { range.value = v; compare.style.setProperty('--x', v + '%') }
let touched = false
range.addEventListener('input', () => { touched = true; put(range.value) })
new IntersectionObserver(([x], self) => {
  if (!x.isIntersecting) return
  self.disconnect()
  // on a phone the findings need the width: the green moves almost all the way
  const rest = innerWidth < 560 ? 22 : 46
  if (touched) return
  if (still.matches) return put(rest)
  const start = performance.now()
  requestAnimationFrame(function step(now) {
    if (touched) return
    const t = Math.min(1, (now - start) / 1500), ease = t < .5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2
    put(96 - (96 - rest) * ease)
    if (t < 1) requestAnimationFrame(step)
  })
}, { threshold: .55 }).observe(compare)

// --- steps: the terminal follows the step being read, or the one clicked ---
const steps = $$('.step-list li'), pages = $$('.term-page')
let current = ''
async function show(name) {
  if (name === current) return
  current = name
  const at = steps.findIndex(s => s.dataset.for === name)
  steps.forEach((s, i) => { s.classList.toggle('on', i === at); s.classList.toggle('was', i < at) })
  pages.forEach(p => p.classList.toggle('on', p.dataset.step === name))
  const page = pages.find(p => p.dataset.step === name), typed = $('.typed', page), text = page.text ??= typed.textContent
  if (still.matches) return
  page.classList.add('typing')
  for (let i = 1; i <= text.length; i++) { typed.textContent = text.slice(0, i); await wait(16); if (current !== name) break }
  typed.textContent = text
  page.classList.remove('typing')
}
const reader = new IntersectionObserver(all => all.forEach(x => x.isIntersecting && show(x.target.dataset.for)), { rootMargin: '-38% 0px -56%' })
steps.forEach(s => reader.observe(s))
show(steps[0].dataset.for)

// --- stacks: names match from the first letters; "js" means JavaScript ---
const find = $('#find'), stacks = $$('.stack'), alias = { javascript: 'js/ts', typescript: 'js/ts', java: 'jvm', kotlin: 'kotlin', android: 'android', 'c#': '.net', csharp: '.net', dotnet: '.net', github: 'github', selenium: 'selenium' }
find.addEventListener('input', () => {
  const q = find.value.trim().toLowerCase(), words = [q, alias[q]].filter(Boolean)
  let hits = 0
  stacks.forEach(s => {
    const parts = s.dataset.find.split(/[\s,;:()]+/), hit = !!q && words.some(w => parts.some(p => p.startsWith(w)) || s.dataset.find.includes(w) && w.length > 3)
    s.classList.toggle('hit', hit); s.classList.toggle('off', !!q && !hit); hits += hit
  })
  $('#none').hidden = !q || hits > 0
})

// --- numbers count once, when read ---
const numbers = new IntersectionObserver(all => all.forEach(x => {
  if (!x.isIntersecting) return
  numbers.unobserve(x.target)
  const to = +x.target.dataset.n
  if (still.matches || to < 10) return
  x.target.textContent = '0'
  count(x.target, to, 1100)
}), { threshold: 1 })
$$('.facts b').forEach(b => { b.style.minWidth = b.offsetWidth + 'px'; b.style.display = 'inline-block'; b.style.textAlign = 'right'; numbers.observe(b) })

// --- releases: drag with the mouse ---
const line = $('.line')
let grab = null
line.addEventListener('pointerdown', e => { if (e.pointerType === 'mouse' && e.button === 0) grab = { x: e.clientX, left: line.scrollLeft, moved: false } })
addEventListener('pointermove', e => {
  if (!grab) return
  if (Math.abs(e.clientX - grab.x) > 5) { grab.moved = true; line.classList.add('drag') }
  if (grab.moved) line.scrollLeft = grab.left - (e.clientX - grab.x)
})
addEventListener('pointerup', () => { if (grab?.moved) line.addEventListener('click', e => e.preventDefault(), { once: true, capture: true }); grab = null; line.classList.remove('drag') })
line.addEventListener('dragstart', e => e.preventDefault())

// --- copy ---
$$('.copy button').forEach(b => {
  const label = b.textContent
  b.addEventListener('click', async () => {
    try { await navigator.clipboard.writeText($('pre', b.parentElement).textContent.trim()) } catch { getSelection().selectAllChildren($('pre', b.parentElement)); return }
    b.textContent = b.dataset.done; b.classList.add('done')
    setTimeout(() => { b.textContent = label; b.classList.remove('done') }, 1800)
  })
})
