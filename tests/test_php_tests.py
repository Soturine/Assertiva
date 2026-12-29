"""What a PHP test proves, read without PHP. Expectations written from the PHPUnit, Pest, Laravel and Mockery documentation."""

import pytest

from assertiva.adapters.php_tests import php_facts
from conftest import write


def facts(tmp_path, code, path="tests/CartTest.php", **others):
    write(tmp_path / path, "<?php\n" + code)
    for name, text in others.items():
        write(tmp_path / (name.replace("__", "/") + ".php"), "<?php\n" + text)
    return {f.test_id.partition("::")[2]: f for f in php_facts(tmp_path)}


def one(tmp_path, statements, header="", extra="", **others):
    found = facts(tmp_path, f"namespace Shop;\n\nfinal class CartTest extends TestCase\n{{\n    {header}\n    public function testIt(): void\n    {{\n        {statements}\n    }}\n{extra}}}\n", **others)
    return found["CartTest::testIt"]


def pest(tmp_path, statement):
    [found] = facts(tmp_path, statement).values()
    return found


@pytest.mark.parametrize("statement, oracle", [
    ("$this->assertSame(990, fee(1));", "VALUE"), ("self::assertEquals(990, fee(1));", "VALUE"), ("Assert::assertCount(2, $items);", "VALUE"),
    ("assertSame(990, fee(1));", "VALUE"), ("static::assertNull($cart->owner());", "VALUE"), ("$this->assertThat($x, $this->equalTo(3));", "VALUE"),
    # `assertTrue` is `=== true`: an exact value, unless the condition only asks whether something is there
    ("$this->assertTrue($cart->isEmpty());", "VALUE"), ("$this->assertFalse($cart->paid);", "VALUE"), ("$this->assertTrue(isset($cart->id));", "EXISTENCE"),
    ("$this->assertTrue(is_array($items));", "EXISTENCE"), ("$this->assertTrue($cart !== null);", "EXISTENCE"), ("$this->assertTrue($x instanceof Cart);", "EXISTENCE"),
    ("$this->assertFalse(isset($cart->id));", "VALUE"), ("$this->assertFalse(is_null($cart));", "EXISTENCE"), ("$this->assertTrue(is_null($cart));", "VALUE"),
    ("$this->assertTrue($total === 3);", "VALUE"), ("$this->assertFalse(empty($items));", "EXISTENCE"), ("$this->assertTrue(file_exists($path));", "EXISTENCE"),
    ("$this->assertNotNull($cart);", "EXISTENCE"), ("$this->assertNotEmpty($items);", "EXISTENCE"), ("$this->assertInstanceOf(Cart::class, $cart);", "EXISTENCE"),
    ("$this->assertIsArray($items);", "EXISTENCE"), ("$this->assertArrayHasKey('id', $row);", "EXISTENCE"), ("$this->assertNotFalse($found);", "EXISTENCE"),
    ("$this->assertNotSame(null, $cart);", "EXISTENCE"), ("$this->assertArrayNotHasKey('id', $row);", "VALUE"), ("$this->assertIsNotArray($items);", "EXISTENCE"),
    ("$this->expectException(Refused::class);\n$cart->pay();", "SPECIFIC_ERROR"), ("$this->expectException(\\Exception::class);\n$cart->pay();", "BROAD_ERROR"),
    ("$this->expectException(\\Exception::class);\n$this->expectExceptionMessage('refused');\n$cart->pay();", "SPECIFIC_ERROR"),
    ("$this->expectNotToPerformAssertions();\n$cart->pay();", "NO_ERROR"), ("$cart->pay();\n$this->addToAssertionCount(1);", "NO_ERROR"),
    ("$this->assertSame(200, $response->getStatusCode());", "STATUS_ONLY"), ("$this->assertEquals(Response::HTTP_OK, $client->getResponse()->getStatusCode());", "STATUS_ONLY"),
    ("$this->assertResponseIsSuccessful();", "STATUS_ONLY"), ("$this->get('/cart')->assertOk();", "STATUS_ONLY"), ("$response->assertStatus(200);", "STATUS_ONLY"),
    ("$response->assertJson(['total' => 3]);", "VALUE"), ("$response->assertSee('Total');", "VALUE"),
    ("$this->assertSame($cart->total(), $cart->total());", "DETERMINISM"), ("$this->assertMatchesSnapshot($page);", "SNAPSHOT"),
    ("$mail->expects($this->once())->method('send');", "INTERACTION"), ("$mail->shouldReceive('send')->once();", "INTERACTION"),
    ("$mail->shouldHaveReceived('send');", "INTERACTION"), ("$mail->send('a')->shouldBeCalled();", "INTERACTION"), ("Queue::assertPushed(SendMail::class);", "INTERACTION"),
    ("OrderAssert::assertPaid($order);", "HELPER"),
])
def test_what_a_phpunit_check_proves(tmp_path, statement, oracle):
    assert one(tmp_path, statement).oracles[-1:] == (oracle,)


def test_what_is_not_a_check(tmp_path):
    for statement in ("$cart->pay();", "// $this->assertSame(1, 2);", "$x = '$this->assertSame(1, 2);';", "$mail->expects($this->any())->method('send');", "# $this->assertTrue(false);",
                      "$sql = <<<SQL\n  $this->assertSame(1, 2);\n  SQL;", "$assertions = $cart->expectations();"):
        found = one(tmp_path, statement)
        assert (found.oracles, found.assertions) == ((), 0), statement


def test_which_methods_are_tests(tmp_path):
    code = """class CartTest extends TestCase
{
    public function testAdds() { $this->assertSame(1, add(0)); }
    /** @test */
    public function it_removes() { $this->assertSame(0, remove(1)); }
    #[Test]
    #[DataProvider('rows')]
    public function empties(int $n): void { $this->assertSame(0, $n); }
    public static function rows(): array { return [[0], [1]]; }
    protected function testing() { return 1; }
    private function helper() {}
    /** The words "@testdox" and "@tests" are not the mark. */
    public function other() {}
}

class Stock
{
    public function testMode() { return true; }
}
"""
    found = facts(tmp_path, code)
    assert set(found) == {"CartTest::testAdds", "CartTest::it_removes", "CartTest::empties"}
    assert {f.path for f in found.values()} == {"tests/CartTest.php"} and {f.language for f in found.values()} == {"php"}


def test_helpers_are_followed_in_the_class_and_in_the_test_folders(tmp_path):
    base = "abstract class ShopTestCase extends TestCase\n{\n    protected function seePaid($order) { $this->assertSame('paid', $order->state); }\n    protected function open() { return new Order(); }\n}\n"
    trait = "trait ReadsMail\n{\n    public function readMail() { $this->checkMail(); }\n    private function checkMail() { self::assertCount(1, $this->mails); }\n}\n"
    extra = "    private function verifyTotal($n) { $this->assertSame($n, total()); }\n"
    others = {"tests__ShopTestCase": base, "tests__ReadsMail": trait}
    for statement, oracles in (("$this->seePaid($order);", ("HELPER",)), ("$this->readMail();", ("HELPER",)), ("$this->verifyTotal(3);", ("HELPER",)), ("$this->open();", ())):
        assert one(tmp_path, statement, extra=extra, **others).oracles == oracles, statement


def test_smells(tmp_path):
    assert one(tmp_path, "$this->assertTrue(true);").smells == ("TAUTOLOGY",)
    assert one(tmp_path, "$this->assertSame($total, $total);").smells == ("TAUTOLOGY",)
    assert "CONDITIONAL_ASSERTION" in one(tmp_path, "if ($cart->ready()) {\n $this->assertSame(1, $n);\n}").smells
    assert "CONDITIONAL_ASSERTION" not in one(tmp_path, "if ($cart->ready()) {\n $this->assertSame(1, $n);\n} else {\n $this->assertSame(2, $n);\n}").smells
    assert "CONDITIONAL_ASSERTION" in one(tmp_path, "try {\n $cart->pay();\n} catch (Refused $e) {\n $this->assertSame('no', $e->getMessage());\n}").smells
    assert "CONDITIONAL_ASSERTION" not in one(tmp_path, "try {\n $cart->pay();\n $this->fail('paid');\n} catch (Refused $e) {\n $this->assertSame('no', $e->getMessage());\n}").smells
    assert "SWALLOWED_EXCEPTION" in one(tmp_path, "try {\n $cart->pay();\n $this->assertSame(1, $n);\n} catch (\\Throwable $e) {\n}").smells
    assert "SLEEP" in one(tmp_path, "sleep(2);\n$this->assertSame(1, $n);").smells


def test_doubles_boundaries_and_rows(tmp_path):
    found = one(tmp_path, "$api = $this->createMock(PaymentApi::class);\n$repo = Mockery::mock(OrderRepository::class);\n$this->assertSame(1, $n);", "#[TestWith([1, 2])]\n    #[TestWith([3, 4])]")
    assert found.doubles == ("PaymentApi", "OrderRepository") and set(found.simulated) == {"HTTP", "DATABASE"} and found.parameters == ("[1, 2]", "[3, 4]")
    assert one(tmp_path, "$this->postJson('/orders', [])->assertCreated();").boundaries == ("HTTP",)
    assert one(tmp_path, "Http::fake();\n$this->assertSame(1, $n);").simulated == ("HTTP",)


@pytest.mark.parametrize("statement, oracle", [
    ("test('adds', function () { expect(add(1))->toBe(2); });", "VALUE"), ("it('adds', fn () => expect(add(1))->toEqual(2));", "VALUE"),
    ("it('is', function () { expect($x)->toBeTrue(); });", "VALUE"), ("it('is', function () { expect($x)->toBeTruthy(); });", "TRUTHY"),
    ("it('is', function () { expect($x)->not->toBeNull(); });", "EXISTENCE"), ("it('is', function () { expect($x)->toBeNull(); });", "VALUE"),
    ("it('is', function () { expect($x)->toBeInstanceOf(Cart::class); });", "EXISTENCE"), ("it('is', function () { expect($x)->toBeArray(); });", "EXISTENCE"),
    ("it('is', function () { expect($x)->toBeArray()->toHaveCount(2); });", "VALUE"), ("it('is', function () { expect($x)->toHaveKey('id'); });", "EXISTENCE"),
    ("it('is', function () { expect($x)->toHaveKey('id', 3); });", "VALUE"), ("it('fails', function () { expect(fn () => pay())->toThrow(Refused::class); });", "SPECIFIC_ERROR"),
    ("it('fails', function () { expect(fn () => pay())->toThrow(Exception::class); });", "BROAD_ERROR"),
    ("it('fails', function () { expect(fn () => pay())->not->toThrow(Refused::class); });", "NO_ERROR"),
    ("it('fails', function () { pay(); })->throws(Refused::class);", "SPECIFIC_ERROR"), ("it('fails', function () { pay(); })->throws(Exception::class, 'refused');", "SPECIFIC_ERROR"),
    ("it('is', function () { $this->assertNotNull($x); });", "EXISTENCE"), ("it('is', function () { $this->get('/')->assertOk(); });", "STATUS_ONLY"),
    ("it('is', function () { expect($r->status())->toBe(200); });", "STATUS_ONLY"), ("it('is', function () { expect($x)->toMatchSnapshot(); });", "SNAPSHOT"),
    ("it('is', function () { expect($a)->toBe(1)->and($b)->not->toBeEmpty(); });", "EXISTENCE"),
])
def test_what_a_pest_check_proves(tmp_path, statement, oracle):
    assert pest(tmp_path, statement).oracles[-1:] == (oracle,)


def test_the_names_of_pest(tmp_path):
    code = """use function Pest\\Laravel\\get;
beforeEach(function () { $this->cart = new Cart(); });
test('a total', function () { expect(1)->toBe(1); });
it("adds an item's price", function (int $n) { expect(add($n))->toBe(2); })->with([1, 2]);
describe('refunds', function () {
    it('gives back', function () { expect(back())->toBe(2); });
    describe('late', function () { test('refuses', function () { pay(); }); });
});
it('waits')->todo();
"""
    found = facts(tmp_path, code)
    assert set(found) == {"a total", "it adds an item's price", "`refunds` → it gives back", "`refunds` → `late` → refuses"}
    assert found["`refunds` → `late` → refuses"].oracles == ()


def test_only_the_files_of_tests_are_read(tmp_path):
    code = "class CartTest extends TestCase { public function testIt() { $this->assertSame(1, 1 + $x); } }"
    assert facts(tmp_path, code, path="vendor/acme/tests/CartTest.php") == {}
    assert set(facts(tmp_path, code, path="src/Cart/CartTest.php")) == {"CartTest::testIt"}
    write(tmp_path / "tests/broken_Test.php", "<?php class A extends TestCase { public function testX( {")
    assert set(facts(tmp_path, code)) == {"CartTest::testIt"}


@pytest.mark.parametrize("code, oracle", [
    ("it('is')->expect(true)->toBeTrue();", "VALUE"), ("test('is')\n    ->expect(fn () => total())\n    ->not->toBeNull();", "EXISTENCE"),
    ("it('is', function () { expect($shop)->books()->sequence(function ($b) { $b->title->toEqual('Foo'); }); });", "VALUE"),
    ("it('is', function () { expect($shop)->name->toBe('x'); });", "VALUE"), ("it('is', function () { $x = $cart->toArray(); $y = $cart->toHtml(); });", None),
    ("beforeEach(function () { $this->same = function () { expect(1)->toBe(1); }; });\nit('is', function () { ($this->same)(); });", "HELPER"),
    ("it('is', function () { $this->markTestSkipped('later'); });", "GUARD"),
])
def test_other_forms_of_pest(tmp_path, code, oracle):
    assert pest(tmp_path, code).oracles[-1:] == ((oracle,) if oracle else ())


def test_a_test_that_runs_the_one_of_its_base_class_checks_what_it_checks(tmp_path):
    base = "abstract class AdapterTestCase extends TestCase\n{\n    public function testReads() { $this->assertSame(1, $this->read()); }\n    public function testOpens() { $this->open(); }\n}\n"
    extra = "    public function testReads(): void { $this->use(2); parent::testReads(); }\n    public function testOpens(): void { parent::testOpens(); }\n"
    found = facts(tmp_path, "class CartTest extends AdapterTestCase\n{\n" + extra + "}\n", tests__AdapterTestCase=base)
    assert found["CartTest::testReads"].oracles == ("HELPER",) and found["CartTest::testOpens"].oracles == ()


def test_a_test_that_is_only_skipped_says_so_and_one_that_may_be_does_not(tmp_path):
    assert one(tmp_path, "$this->markTestIncomplete();").oracles == ("GUARD",)
    assert one(tmp_path, "if (!extension_loaded('intl')) {\n $this->markTestSkipped();\n}\n$cart->pay();").oracles == ()


def test_a_condition_on_the_row_of_a_provider_chooses_the_case(tmp_path):
    code = "class CartTest extends TestCase\n{\n    public function testIt(?int $fee): void\n    {\n        $none = $fee === null;\n        if (%s) { $this->expectException(Refused::class); }\n        $x = pay();\n        if (!(%s)) { $this->assertSame($fee, $x); }\n    }\n}\n"
    for condition, warned in (("$fee === null", False), ("$none", False), ("$this->closed()", True)):
        assert ("CONDITIONAL_ASSERTION" in facts(tmp_path, code % (condition, condition))["CartTest::testIt"].smells) is warned


def test_the_number_of_calls_can_be_kept_in_a_variable(tmp_path):
    assert one(tmp_path, "$twice = $this->exactly(2);\n$mail->expects($twice)->method('send');").oracles == ("INTERACTION",)


@pytest.mark.parametrize("wait, oracle", [
    ("waitForTextIn('@out', 'paid')", "VALUE"), ("waitForScript('window.location.search', '?page=2')", "VALUE"), ("waitForLocation('/cart')", "VALUE"),
    ("waitFor('@receipt')", "EXISTENCE"), ("waitUntilMissing('@spinner')", "EXISTENCE"), ("waitForLivewireToLoad()", None),
])
def test_a_browser_that_waits_for_something_fails_when_it_does_not_come(tmp_path, wait, oracle):
    assert one(tmp_path, f"$browser->visit('/pay')->{wait}->click('@go');").oracles == ((oracle,) if oracle else ())


def test_a_helper_of_the_file_wins_over_one_with_its_name_elsewhere(tmp_path):
    other = "class OtherTest extends TestCase\n{\n    private function open() { $this->assertSame(1, 1); }\n    public function testO() { $this->open(); }\n}\n"
    found = facts(tmp_path, "class CartTest extends TestCase\n{\n    private function open() { return new Cart(); }\n    public function testA() { $this->open(); }\n}\n", tests__OtherTest=other)
    assert {n: f.oracles for n, f in found.items()} == {"CartTest::testA": (), "OtherTest::testO": ("HELPER",)}


def test_a_file_whose_tests_other_classes_run_is_not_called_unexecuted(tmp_path):
    from assertiva.adapters.native_run import named
    from assertiva.audit import unexecuted_test_files
    from assertiva.models import Outcome, RunEvidence, StageStatus

    base = "abstract class StoreTestCase extends TestCase\n{\n    public function testReads() { $this->assertSame(1, $this->read()); }\n}\n"
    other = "class LateTest extends TestCase\n{\n    public function testIt() { $this->assertSame(1, pay()); }\n}\n"
    read = facts(tmp_path, "class CartTest extends StoreTestCase\n{\n    public function testIt() { $this->assertSame(1, pay()); }\n}\n", tests__StoreTestCase=base, tests__LateTest=other).values()
    assert {f.test_id.partition("::")[2]: f.shared for f in read} == {"CartTest::testIt": False, "LateTest::testIt": False, "StoreTestCase::testReads": True}
    run = RunEvidence(adapter_id="phpunit", mode="execute", status=StageStatus.PASS, invocations=[named("tests/CartTest.php::CartTest::testIt", Outcome.PASSED)])
    assert unexecuted_test_files(list(read), [run]) == ["tests/LateTest.php"]
