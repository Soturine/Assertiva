"""What a C# test proves, read without .NET. Every expectation was written from the language and the libraries' documentation."""

import pytest

from assertiva.adapters.csharp_tests import csharp_facts
from conftest import write

PROJECT = '<Project Sdk="Microsoft.NET.Sdk"><ItemGroup><PackageReference Include="Microsoft.NET.Test.Sdk" Version="18.13.0" /></ItemGroup></Project>'


def facts(tmp_path, body, using="Xunit", extra=None):
    write(tmp_path / "T/T.csproj", PROJECT)
    write(tmp_path / "T/CartTests.cs", f"using {using};\nnamespace Shop.Tests;\npublic class CartTests\n{{\n{body}\n}}\n")
    for name, text in (extra or {}).items():
        write(tmp_path / "T" / name, text)
    return {f.test_id.rpartition(".")[2]: f for f in csharp_facts(tmp_path)}


def one(tmp_path, statement, using="Xunit", attribute="Fact", kind="public void"):
    return facts(tmp_path, f"    [{attribute}]\n    {kind} Case()\n    {{\n        {statement}\n    }}", using)["Case"]


def test_the_id_is_the_file_the_class_and_the_method(tmp_path):
    found = facts(tmp_path, "[Fact] public void Adds() => Assert.Equal(2, Cart.Add(1));\n public class Nested { [Fact] public void Inner() { Assert.Equal(1, Cart.Add(0)); } }")
    assert {f.test_id for f in found.values()} == {"T/CartTests.cs::CartTests.Adds", "T/CartTests.cs::CartTests+Nested.Inner"}
    assert found["Adds"].oracles == ("VALUE",) and found["Adds"].language == "csharp"


@pytest.mark.parametrize("statement, oracle", [
    ("Assert.Equal(990, Shipping.Fee(1));", "VALUE"),
    ("Assert.NotNull(cart.Find(1));", "EXISTENCE"),
    ("Assert.True(cart.Ready);", "TRUTHY"),
    ("Assert.True(cart.Total > 3);", "VALUE"),
    ("Assert.True(cart.Items.Contains(3));", "VALUE"),
    ("Assert.IsType<Cart>(made);", "EXISTENCE"),
    ("Assert.Throws<ArgumentException>(() => cart.Add(-1));", "SPECIFIC_ERROR"),
    ("Assert.ThrowsAny<Exception>(() => cart.Add(-1));", "BROAD_ERROR"),
    ("Assert.Equal(HttpStatusCode.OK, response.StatusCode);", "STATUS_ONLY"),
    ("response.EnsureSuccessStatusCode();", "STATUS_ONLY"),
    ("Assert.Equal(cart.Total(), cart.Total());", "DETERMINISM"),
    ("cart.Total.Should().Be(3);", "VALUE"),
    ("cart.Should().NotBeNull();", "EXISTENCE"),
    ("(cart.Total > 3).Should().BeTrue();", "VALUE"),
    ("cart.Ready.Should().BeTrue();", "TRUTHY"),
    ("act.Should().Throw<InvalidOperationException>();", "SPECIFIC_ERROR"),
    ("act.Should().NotThrow();", "NO_ERROR"),
    ("cart.Total.ShouldBe(3);", "VALUE"),
    ("cart.ShouldNotBeNull();", "EXISTENCE"),
    ("Should.Throw<InvalidOperationException>(() => cart.Pay());", "SPECIFIC_ERROR"),
    ("mail.Verify(m => m.Send(1), Times.Once());", "INTERACTION"),
    ("mail.Received(1).Send(3);", "INTERACTION"),
])
def test_what_a_check_proves(tmp_path, statement, oracle):
    assert one(tmp_path, statement).oracles == (oracle,)


@pytest.mark.parametrize("statement, oracle", [
    ("Assert.That(Shipping.Fee(1), Is.EqualTo(990));", "VALUE"),
    ("Assert.That(cart, Is.Not.Null);", "EXISTENCE"),
    ("Assert.That(cart.Ready, Is.True);", "TRUTHY"),
    ("Assert.That(cart.Ready);", "TRUTHY"),
    ("Assert.That(cart.Total == 3);", "VALUE"),
    ("Assert.That(() => cart.Add(-1), Throws.TypeOf<ArgumentException>());", "SPECIFIC_ERROR"),
    ("Assert.That(() => cart.Add(-1), Throws.Exception);", "BROAD_ERROR"),
    ("Assert.That(() => cart.Add(1), Throws.Nothing);", "NO_ERROR"),
    ("Assert.DoesNotThrow(() => cart.Add(1));", "NO_ERROR"),
    ("Assert.Multiple(() => { Assert.That(cart.Total, Is.EqualTo(3)); });", "VALUE"),
])
def test_what_an_nunit_check_proves(tmp_path, statement, oracle):
    assert one(tmp_path, statement, "NUnit.Framework", "Test").oracles == (oracle,)


def test_a_test_without_a_check_has_no_oracle(tmp_path):
    assert one(tmp_path, "cart.Add(1);").oracles == ()


def test_text_and_comments_are_not_checks(tmp_path):
    assert one(tmp_path, 'var s = "Assert.Equal(1, 1);"; // Assert.Equal(1, 2);\n var v = @"a "" Assert.True(true) "; var r = """ Assert.Equal(1, 3) """;').oracles == ()


@pytest.mark.parametrize("statement, smell", [
    ("Assert.True(true);", "TAUTOLOGY"),
    ("Assert.Equal(expected, expected);", "TAUTOLOGY"),
    ("if (cart.Ready) { Assert.Equal(3, cart.Total); }", "CONDITIONAL_ASSERTION"),
    ("try { Assert.Equal(3, cart.Total); } catch { }", "SWALLOWED_EXCEPTION"),
    ("Assert.ThrowsAsync<InvalidOperationException>(() => cart.PayAsync());", "UNAWAITED_ASYNC"),
    ("act.Should().ThrowAsync<InvalidOperationException>();", "UNAWAITED_ASYNC"),
    ("Thread.Sleep(500); Assert.Equal(3, cart.Total);", "SLEEP"),
])
def test_a_check_that_may_prove_nothing_is_said(tmp_path, statement, smell):
    assert smell in one(tmp_path, statement).smells


@pytest.mark.parametrize("statement, kind, using", [
    ("await Assert.ThrowsAsync<InvalidOperationException>(() => cart.PayAsync());", "public async Task", "Xunit"),
    ("return Assert.ThrowsAsync<InvalidOperationException>(() => cart.PayAsync());", "public Task", "Xunit"),
    ("var error = await Assert.ThrowsAsync<InvalidOperationException>(() => cart.PayAsync());", "public async Task", "Xunit"),
    ("await act.Should().ThrowAsync<InvalidOperationException>();", "public async Task", "Xunit"),
    ("Assert.ThrowsAsync<InvalidOperationException>(() => cart.PayAsync());", "public void", "NUnit.Framework"),  # NUnit waits for it itself
    ("if (cart.Ready) { Assert.Equal(3, cart.Total); } else { Assert.Equal(0, cart.Total); }", "public void", "Xunit"),
])
def test_a_check_that_runs_has_no_smell(tmp_path, statement, kind, using):
    assert one(tmp_path, statement, using, kind=kind).smells == ()


def test_an_expression_body_returns_its_task(tmp_path):
    found = facts(tmp_path, "[Fact] public Task Case() => Assert.ThrowsAsync<InvalidOperationException>(() => cart.PayAsync());")["Case"]
    assert found.smells == () and found.oracles == ("SPECIFIC_ERROR",)


def test_helpers_of_the_test_project_are_followed(tmp_path):
    helper = "namespace Shop.Tests;\npublic static class Expect\n{\n    public static void Order(int total) { Total(total); }\n    private static void Total(int t) { Xunit.Assert.Equal(3, t); }\n    public static int Load() { return 3; }\n}\n"
    found = facts(tmp_path, "[Fact] public void Checked() { Expect.Order(3); }\n [Fact] public void Unchecked() { Expect.Load(); }", extra={"Expect.cs": helper})
    assert found["Checked"].oracles == ("HELPER",) and found["Unchecked"].oracles == ()


def test_the_rows_of_a_theory_are_its_parameters(tmp_path):
    found = facts(tmp_path, "[Theory]\n[InlineData(1, 990)]\n[InlineData(2, 990)]\n[Trait(\"Category\", \"Integration\")]\npublic void Fee(int a, int b) { Assert.Equal(b, Shipping.Fee(a)); }")["Fee"]
    assert found.parameters == ("1, 990", "2, 990") and found.declared_level == "INTEGRATION"


def test_the_expected_exception_of_mstest_is_a_check(tmp_path):
    found = facts(tmp_path, "[TestMethod]\n[ExpectedException(typeof(ArgumentException))]\npublic void Refused() { cart.Add(-1); }", "Microsoft.VisualStudio.TestTools.UnitTesting")["Refused"]
    assert found.oracles == ("SPECIFIC_ERROR",)


def test_doubles_and_boundaries_are_said(tmp_path):
    found = one(tmp_path, "var mail = new Mock<IMailClient>(); var db = Substitute.For<IOrderRepository>(); Assert.Equal(1, new Cart(mail.Object, db).Count);")
    assert found.doubles == ("IMailClient", "IOrderRepository") and set(found.simulated) == {"HTTP", "DATABASE"}


def test_code_without_tests_gives_nothing(tmp_path):
    write(tmp_path / "App/App.csproj", PROJECT)
    write(tmp_path / "App/Test.cs", "namespace App; public class Test { public int[] Values = [1, 2]; public int this[int i] => Values[i]; }")
    assert csharp_facts(tmp_path) == []


def test_directives_do_not_break_the_reading(tmp_path):
    body = ("[Theory]\n#pragma warning disable xUnit1044\n[InlineData(1)]\n#if NET8_0\n[InlineData(2)]\n#endif\npublic void Fee(int a) { Assert.Equal(990, Shipping.Fee(a)); }\n"
            "#if OLD\n[Fact] public void A() { Assert.Equal(1, 2); }\n#else\n[Fact] public void B() { Assert.Equal(1, 3); }\n#endif\n#if NEW\n[Fact] public void Next() {\n#else\n[Fact] public void Next2() {\n#endif\nAssert.Equal(1, Cart.Next()); }\n[Fact] public void Last() { Assert.Equal(1, Cart.Last()); }")
    found = facts(tmp_path, body)
    assert set(found) == {"Fee", "Next", "Last", "A", "B"} and found["Fee"].parameters == ("1", "2")


@pytest.mark.parametrize("statement, oracles, smells", [
    ("if (!file.Exists) { log.Write(3); Assert.Fail(\"no file\"); }", ("GUARD",), ()),  # the condition is the check
    ("try { cart.Add(-1); throw new InvalidOperationException(\"accepted\"); } catch (ArgumentException) { }", ("SPECIFIC_ERROR",), ()),
    ("try { cart.Add(-1); Assert.Fail(\"accepted\"); } catch (ArgumentException) { }", ("SPECIFIC_ERROR",), ()),
    ("try { cart.Add(-1); } catch (ArgumentException) { }", (), ("SWALLOWED_EXCEPTION",)),
    ("try { cart.Add(1); } catch (IOException) { }\nAssert.Equal(3, cart.Total);", ("VALUE",), ()),
    ("try { cart.Add(-1); Assert.Fail(\"accepted\"); } catch (Exception e) when (e.Message == \"negative\") { }", ("SPECIFIC_ERROR",), ()),
    ("RoslynAssert.Valid(analyzer, code);", ("HELPER",), ()),
    ("await VerifyCS.VerifyAnalyzerAsync(code);", ("HELPER",), ()),
])
def test_other_ways_to_check(tmp_path, statement, oracles, smells):
    found = one(tmp_path, statement)
    assert (found.oracles, found.smells) == (oracles, smells)


def test_a_condition_on_the_row_is_a_choice_of_the_case(tmp_path):
    found = facts(tmp_path, "[Theory]\n[InlineData(true)]\npublic void Fee(bool member) { if (member) { Assert.Equal(0, Fee()); } }")["Fee"]
    assert found.smells == ()
