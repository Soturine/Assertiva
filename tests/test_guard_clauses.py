"""A fake that asserts what it was given (`def advance(self, t): assert t >= 0; self.now += t`) states what it needs: calling
it checks nothing about the product. A helper that asserts the size of a result and hands it back still checks it.
Synthetic sources."""

from __future__ import annotations

from conftest import write

from assertiva.adapters.test_facts import _javascript_facts, _jvm_facts, _python_facts


def _checked(reader, tmp_path):
    facts = reader(tmp_path)
    return {f.test_id.replace(" › ", "::").split("::")[-1]: f.oracles == ("HELPER",) for f in facts}


def test_python(tmp_path):
    write(tmp_path / "tests" / "test_a.py", '''
class FakeClock:
    def advance(self, t):
        """Moves on."""
        assert t >= 0
        self.now += t
    def set(self, now, zone=None):
        assert isinstance(now, int) and zone is None, "a number"
        self.now = now
    def send(self, message):
        assert message.to == "a"
    def check_now(self, now):
        assert now == 3
    def seen(self, now):
        assert self.now == now
        return self

class Steps:
    def advance(self, t):
        assert t >= 0
        self.now += t
    def total(self, n):
        assert n == 3
    def same(self, n):
        assert n == 3
        return self
    def ended(self, t):
        assert t >= 0
        self.now += t
        assert self.now == 3
    def keep(self, items):
        assert len(items) == 1
        self.items = items
    def load(self, n):
        assert n == 3
        self.now = n

    def wait(self, t):
        assert t >= 0
        with self.lock:
            self.now += t

def only(items):
    assert len(items) == 1
    return items[0]

def positive(n):
    assert n > 0
    return [n]

def read(response):
    assert response.status == 200
    return response.json()

def advance_all(clock):
    clock.advance(3)

def check_and_go(n):
    assert n == 3
    go(n)

def test_no_fake(): FakeClock().advance(3)
def test_no_fake_instance(): FakeClock().set(3)
def test_no_fake_message(): FakeClock().send(message)
def test_no_steps(): Steps().advance(3)
def test_no_block(): Steps().wait(3)
def test_only(): only(rows())
def test_positive(): positive(n())
def test_keep(): Steps().keep(rows())
def test_load(): Steps().load(n())
def test_no_through_another(): advance_all(c)
def test_fake_check(): FakeClock().check_now(n())
def test_fake_state(): FakeClock().seen(3)
def test_total(): Steps().total(n())
def test_same(): Steps().same(n())
def test_ended(): Steps().ended(3)
def test_read(): read(get("/x"))
def test_named_check(): check_and_go(n())
''')
    seen = _checked(_python_facts, tmp_path)
    assert len(seen) == 17 and seen == {name: not name.startswith("test_no_") for name in seen}


def test_javascript(tmp_path):
    write(tmp_path / "test" / "a.test.ts", """
import assert from 'node:assert'
class FakeClock {
  advance(ms: number) { assert(ms >= 0); this.now += ms }
  set(ms) { expect(ms).toBeGreaterThan(0)
    this.now = ms }
  send(message) { expect(message.to).toBe('a') }
  checkNow(ms) { expect(ms).toBe(3) }
  seen(ms) { expect(this.now).toBe(ms); return this }
}
class Steps {
  advance(ms) { assert.ok(ms >= 0, 'a number'); this.now += ms }
  total(n) { expect(n).toBe(3) }
  same(n) { expect(n).toBe(3); return this }
  ended(ms) { assert(ms >= 0); this.now += ms; expect(this.now).toBe(3) }
  wait(ms) { assert(ms >= 0); if (this.on) { this.now += ms } }
  keep(items) { expect(items).toHaveLength(1); this.items = items }
  load(n) { expect(n).toBe(3); this.now = n }
}
const only = (items) => { expect(items).toHaveLength(1); return items[0] }
function positive(n) { assert(n > 0); return [n] }
const read = (response) => { expect(response.status).toBe(200); return response.json() }
function advanceAll(clock: FakeClock) { clock.advance(3) }
function checkAndGo(n) { expect(n).toBe(3); go(n) }
test('no fake', () => { button.click(); new FakeClock().advance(3) })
test('no fake expect', () => { button.click(); new FakeClock().set(3) })
test('no fake message', () => { button.click(); new FakeClock().send(m) })
test('no steps', () => { button.click(); new Steps().advance(3) })
test('no block', () => { button.click(); new Steps().wait(3) })
test('only', () => { button.click(); only(rows()) })
test('positive', () => { button.click(); positive(n()) })
test('keep', () => { button.click(); new Steps().keep(rows()) })
test('load', () => { button.click(); new Steps().load(n()) })
test('no through another', () => { button.click(); advanceAll(c) })
test('fake check', () => { button.click(); new FakeClock().checkNow(n()) })
test('fake state', () => { button.click(); new FakeClock().seen(3) })
test('total', () => { button.click(); new Steps().total(n()) })
test('same', () => { button.click(); new Steps().same(n()) })
test('ended', () => { button.click(); new Steps().ended(3) })
test('read', () => { button.click(); read(r) })
test('named check', () => { button.click(); checkAndGo(n()) })
""")
    seen = _checked(_javascript_facts, tmp_path)
    assert len(seen) == 17 and seen == {name: not name.startswith("no ") for name in seen}


def test_kotlin(tmp_path):
    write(tmp_path / "src/test/kotlin/x/A.kt", """package x
class FakeClock {
  fun advance(ms: Long) { assertTrue(ms >= 0); now += ms }
  fun set(ms: Long) {
    assertThat(ms).isAtLeast(0)
    now = ms
  }
  fun send(message: Message) { assertEquals("a", message.to) }
  fun checkNow(ms: Long) { assertEquals(3, ms) }
  fun seen(ms: Long) { assertEquals(ms, now) }
}
class Steps {
  fun advance(ms: Long) { assertTrue("a number", ms >= 0); now += ms }
  fun total(n: Int) { assertEquals(3, n) }
  fun same(n: Int): Steps { assertEquals(3, n); return this }
  fun ended(ms: Long) { assertTrue(ms >= 0); now += ms; assertEquals(3, now) }
  fun wait(ms: Long) { assertTrue(ms >= 0); synchronized(lock) { now += ms } }
  fun keep(rows: List<Int>) { assertThat(rows).hasSize(1); items = rows }
  fun load(n: Int) { assertEquals(3, n); now = n }
}
fun only(items: List<Int>): Int { assertThat(items).hasSize(1); return items.first() }
fun positive(n: Int): List<Int> { assertTrue(n > 0); return listOf(n) }
fun read(response: Response): Json { assertEquals(200, response.status); return response.json() }
fun advanceAll(clock: FakeClock) { clock.advance(3) }
fun checkAndGo(n: Int) { assertEquals(3, n); go(n) }
class T {
  @Test fun noFake() { FakeClock().advance(3) }
  @Test fun noFakeMatcher() { FakeClock().set(3) }
  @Test fun noFakeMessage() { FakeClock().send(m) }
  @Test fun noSteps() { Steps().advance(3) }
  @Test fun noBlock() { Steps().wait(3) }
  @Test fun onlyOne() { only(rows()) }
  @Test fun aboveZero() { positive(n()) }
  @Test fun kept() { Steps().keep(rows()) }
  @Test fun loaded() { Steps().load(n()) }
  @Test fun noThroughAnother() { advanceAll(c) }
  @Test fun fakeCheck() { FakeClock().checkNow(n()) }
  @Test fun fakeState() { FakeClock().seen(3) }
  @Test fun total() { Steps().total(n()) }
  @Test fun same() { Steps().same(n()) }
  @Test fun ended() { Steps().ended(3) }
  @Test fun reads() { read(r) }
  @Test fun namedCheck() { checkAndGo(n()) }
}
""")
    seen = _checked(_jvm_facts, tmp_path)
    assert len(seen) == 17 and seen == {name: not name.startswith("no") for name in seen}
