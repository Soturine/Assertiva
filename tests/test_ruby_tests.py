"""What a Ruby test checks: RSpec, Minitest (tests and specs), test-unit and Rails."""

import pytest

from assertiva.adapters.ruby_tests import parse, ruby_facts


def facts(tmp_path, code, name="spec/cart_spec.rb", **others):
    for path, text in {name: code, **{k.replace("__", "/") + ".rb": v for k, v in others.items()}}.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text, encoding="utf-8")
    return {f.test_id.partition("::")[2]: f for f in ruby_facts(tmp_path)}


def spec(tmp_path, body):
    return facts(tmp_path, f"RSpec.describe Cart do\n  it 'is' do\n    {body}\n  end\nend\n")["Cart is"]


def unit(tmp_path, body):
    return facts(tmp_path, f"class CartTest < Minitest::Test\n  def test_it\n    {body}\n  end\nend\n", "test/cart_test.rb")["CartTest#test_it"]


# --- names -----------------------------------------------------------------------------------------------------------

def test_an_example_has_the_name_rspec_gives_it(tmp_path):
    found = facts(tmp_path, """
require 'spec_helper'
describe Shop::Cart, type: :model do
  describe '#pay' do
    context "when it's empty", :slow do
      it("refuses") { expect(1).to eq(1) }
      specify 'says "no"', :focus do
        expect(1).to eq(1)
      end
    end
  end
  describe 'a list' do
    describe '#size' do
      it 'counts' do expect(1).to eq 1 end
    end
  end
  it 'waits'
  xit('is off') { expect(1).to eq 1 }
end
""")
    assert list(found) == ["Shop::Cart#pay when it's empty refuses", 'Shop::Cart#pay when it\'s empty says "no"', "Shop::Cart a list #size counts"]


def test_an_example_without_a_name_is_shown_by_its_line_and_shared_ones_by_their_group(tmp_path):
    found = facts(tmp_path, "describe Cart do\n  it { is_expected.to be_valid }\n  shared_examples 'a list' do\n    it('counts') { expect(1).to eq 1 }\n  end\nend\n")
    assert list(found) == ["Cart (line 2)", "Cart a list counts"]


def test_a_name_that_is_computed_says_so(tmp_path):
    found = facts(tmp_path, "describe Cart do\n  describe kind.to_s do\n    it \"pays #{fee}\" do\n      expect(1).to eq 1\n    end\n  end\nend\n")
    assert list(found) == ["Cart #{kind.to_s} pays #{fee}"]


def test_minitest_and_rails_names(tmp_path):
    found = facts(tmp_path, """
module Shop
  class CartTest < ActiveSupport::TestCase
    test "pays the fee" do
      assert_equal 1, fee
    end
    def test_free; assert_equal 0, fee; end
    def helper = 3
    class Inner < CartTest
      def test_in() = assert_equal(1, 1)
    end
  end
end
class Plain
  def test_no; end
end
""", "test/cart_test.rb")
    assert list(found) == ["Shop::CartTest#test_pays_the_fee", "Shop::CartTest#test_free", "Shop::CartTest::Inner#test_in"]


def test_the_specs_of_minitest_are_numbered_in_their_block(tmp_path):
    found = facts(tmp_path, """
require 'minitest/autorun'
describe Cart do
  it 'pays' do _(fee).must_equal 1 end
  describe 'empty' do
    it('is free') { assert_equal 0, fee }
  end
  it 'counts' do
    value(1).must_equal 1
  end
end
""", "test/cart_test.rb")
    assert list(found) == ["Cart#test_0001_pays", "Cart::empty#test_0001_is free", "Cart#test_0002_counts"]


@pytest.mark.parametrize("noise", [
    'x = "a #{h["k"]} end"', "x = 'do'", "x = %w[do end if]", "x = <<~TEXT\n  do\n  if {\n    TEXT", "x = <<-A + <<~'B'\n do\n  A\n if (\nB", "x = /end\\/ do (/", "x = a / 2 # do {",
    "x = 3 if y", "x = if y then 1 else 2 end", "while x do y end", "begin; x; rescue; y; end", "x.end; y.class", "h = { if: 1, end: 2, do: 3 }", "return unless x",
    "case x\nwhen 1 then 2\nend", "=begin\n do if\n=end", "x = ?{", "for a in b do c end", "puts(x) unless y do |z| z end", "x = :if", "foo x, if: y", "y = x ? 'a' : \"b\"",
    "def m(a) = a + 1", "x = %q(a (b) do)", "until x\n y\nend", "loop do break if x end", "x = $' + \"do\"", "x = `ls do`", "obj&.class&.end", "a = b ||\n  if c then d end",
])
def test_the_blocks_of_ruby_are_closed_where_they_end(tmp_path, noise):
    found = facts(tmp_path, f"describe Cart do\n  it 'one' do\n{noise}\n    expect(1).to eq 1\n  end\n  it('two') {{ expect(2).to eq 2 }}\nend\n")
    assert list(found) == ["Cart one", "Cart two"] and [f.assertions for f in found.values()] == [1, 1]


# --- RSpec -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("code, oracle", [
    ("expect(fee).to eq 3", "VALUE"), ("expect(fee).to(eq(3))", "VALUE"), ("expect(fee)\n  .to eq(3)", "VALUE"), ("expect(fee).to be > 3", "VALUE"), ("expect(fee).to be 3", "VALUE"),
    ("expect(cart).to be_empty", "VALUE"), ("expect(cart).not_to be_empty", "EXISTENCE"), ("expect(cart).to be_nil", "VALUE"), ("expect(cart).to_not be_nil", "EXISTENCE"),
    ("expect(cart).to eq nil", "VALUE"), ("expect(cart).not_to eq(nil)", "EXISTENCE"), ("expect(cart).to be_a(Cart)", "EXISTENCE"), ("expect(cart).to be_an_instance_of Cart", "EXISTENCE"),
    ("expect(cart).to respond_to(:pay)", "EXISTENCE"), ("expect(cart).to be_truthy", "TRUTHY"), ("expect(cart).to be", "TRUTHY"), ("expect(cart).to be_present", "EXISTENCE"),
    ("expect(cart).to be_paid", "VALUE"), ("expect(cart).to have_attributes(fee: 3)", "VALUE"), ("expect { pay }.to change { fee }.by(1)", "VALUE"),
    ("expect(page).to have_content 'Paid'", "VALUE"), ("expect(response).to have_http_status(:ok)", "STATUS_ONLY"), ("expect(response).to be_successful", "STATUS_ONLY"),
    ("expect(response.status).to eq(200)", "STATUS_ONLY"), ("expect(last_response.status).to eq 200", "STATUS_ONLY"), ("expect(last_response).to be_ok", "STATUS_ONLY"),
    ("expect { pay }.to raise_error", "BROAD_ERROR"), ("expect { pay }.to raise_error(StandardError)", "BROAD_ERROR"), ("expect { pay }.to raise_error(Refused)", "SPECIFIC_ERROR"),
    ("expect { pay }.to raise_error 'no money'", "SPECIFIC_ERROR"), ("expect { pay }.to raise_error(StandardError, /no/)", "SPECIFIC_ERROR"), ("expect { pay }.not_to raise_error", "NO_ERROR"),
    ("expect do\n  pay\nend.to raise_error(Refused)", "SPECIFIC_ERROR"), ("expect(mail).to receive(:send).with(1)", "INTERACTION"), ("expect(mail).to have_received(:send)", "INTERACTION"),
    ("expect(mail).not_to receive(:send)", "INTERACTION"), ("expect_any_instance_of(Mail).to receive(:send)", "INTERACTION"), ("is_expected.to eq 3", "VALUE"),
    ("fee.should eq(3)", "VALUE"), ("fee.should == 3", "VALUE"), ("cart.should_not be_nil", "EXISTENCE"), ("expect(html).to match_snapshot('x')", "SNAPSHOT"),
    ("expect(fee == 3).to be true", "VALUE"), ("expect(cart.nil?).to be false", "EXISTENCE"), ("expect(cart.is_a?(Cart)).to eq true", "EXISTENCE"),
    ("allow(mail).to receive(:send)", None), ("pay(3)", None), ("cart.expect", None), ("fail 'no'", "GUARD"), ("raise 'no'", None),
])
def test_what_rspec_checks(tmp_path, code, oracle):
    assert spec(tmp_path, code).oracles == ((oracle,) if oracle else ())


@pytest.mark.parametrize("code, smells", [
    ("expect(true).to be true", ("TAUTOLOGY",)), ("expect(1).to eq(1)", ()), ("expect(total).to eq(total)", ()), ("sleep 1\nexpect(fee).to eq 3", ("SLEEP",)),
    ("if ready?\n expect(fee).to eq 3\nend", ("CONDITIONAL_ASSERTION",)), ("expect(fee).to eq 3 if ready?", ("CONDITIONAL_ASSERTION",)), ("expect(fee).to eq(3) unless ready?", ("CONDITIONAL_ASSERTION",)),
    ("if ready?\n expect(fee).to eq 3\nelse\n expect(fee).to eq 4\nend", ()), ("begin\n pay\nrescue Refused => e\n expect(e.message).to eq 'no'\nend", ("CONDITIONAL_ASSERTION",)),
    ("begin\n expect(pay).to eq 3\nrescue Exception\nend", ("SWALLOWED_EXCEPTION",)), ("begin\n expect(pay).to eq 3\nrescue Refused\nend", ()), ("begin\n pay\nrescue\nend", ("SWALLOWED_EXCEPTION",)),
    ("fee = 3 if ready?\nexpect(fee).to eq 3", ()), ("cart.each { |i| expect(i).to eq 3 }", ()),
])
def test_how_a_check_may_say_nothing(tmp_path, code, smells):
    assert spec(tmp_path, code).smells == smells


def test_the_case_of_a_loop_is_not_a_condition(tmp_path):
    found = facts(tmp_path, "describe Cart do\n  [1, 2].each do |n|\n    it \"is #{n}\" do\n      expect(n).to eq 1 if n == 1\n    end\n  end\nend\n")
    assert [f.smells for f in found.values()] == [()]


# --- Minitest, test-unit, Rails --------------------------------------------------------------------------------------

@pytest.mark.parametrize("code, oracle", [
    ("assert_equal 3, fee", "VALUE"), ("assert_equal(3, fee)", "VALUE"), ("assert_nil cart", "VALUE"), ("refute_nil cart", "EXISTENCE"), ("assert_not_nil cart", "EXISTENCE"),
    ("assert_empty cart", "VALUE"), ("refute_empty cart", "EXISTENCE"), ("assert_instance_of Cart, cart", "EXISTENCE"), ("assert_kind_of(Cart, cart)", "EXISTENCE"), ("assert_respond_to cart, :pay", "EXISTENCE"),
    ("assert cart", "TRUTHY"), ("assert cart.pay", "TRUTHY"), ("assert(cart.paid?, 'must pay')", "VALUE"), ("assert !cart.paid?", "VALUE"), ("refute cart.paid?", "VALUE"), ("assert fee == 3", "VALUE"),
    ("assert fee > 3 && fee < 5", "VALUE"), ("assert !cart.nil?", "EXISTENCE"), ("assert cart.nil?", "VALUE"), ("refute cart.nil?", "EXISTENCE"), ("assert cart.is_a?(Cart)", "EXISTENCE"), ("assert_not cart", "TRUTHY"),
    ("assert cart != nil", "EXISTENCE"), ("assert defined?(Cart)", "EXISTENCE"), ("assert_match(/a/, fee)", "VALUE"), ("assert_includes cart, 3", "VALUE"), ("assert_predicate cart, :paid?", "VALUE"),
    ("assert_raises(Refused) { pay }", "SPECIFIC_ERROR"), ("assert_raises { pay }", "BROAD_ERROR"), ("assert_raises(StandardError) { pay }", "BROAD_ERROR"), ("assert_raise Refused do\n pay\nend", "SPECIFIC_ERROR"),
    ("assert_raises Refused, Late do\n assert pay\nend", "SPECIFIC_ERROR"), ("assert_nothing_raised { pay }", "NO_ERROR"), ("assert_response :success", "STATUS_ONLY"), ("assert_response 200", "STATUS_ONLY"),
    ("assert_equal 200, response.status", "STATUS_ONLY"), ("assert_equal 200, last_response.status", "STATUS_ONLY"), ("assert last_response.ok?", "STATUS_ONLY"), ("assert_difference('Cart.count') { pay }", "VALUE"),
    ("assert_in_delta 1.0, fee, 0.1", "VALUE"), ("assert_output('x') { pay }", "VALUE"), ("assert_silent { pay }", "VALUE"), ("_(fee).must_equal 3", "VALUE"), ("expect(fee).must_equal 3", "VALUE"), ("fee.must_equal 3", "VALUE"),
    ("_(cart).wont_be_nil", "EXISTENCE"), ("_(cart).must_be_kind_of Cart", "EXISTENCE"), ("_ { pay }.must_raise Refused", "SPECIFIC_ERROR"), ("-> { pay }.must_raise StandardError", "BROAD_ERROR"),
    ("mail.expect(:send, true)", None), ("mail.expect(:send, true)\npay\nmail.verify", "INTERACTION"), ("assert_mock mail", "INTERACTION"), ("mail.expects(:send).once", "INTERACTION"), ("mail.expects(:send).never", "INTERACTION"),
    ("flunk 'no'", "GUARD"), ("skip 'later'", "GUARD"), ("pass", "NO_ERROR"), ("assert_enqueued_with(job: Pay) { pay }", "INTERACTION"), ("assert_paid cart", "HELPER"), ("pay", None),
])
def test_what_minitest_checks(tmp_path, code, oracle):
    assert unit(tmp_path, code).oracles == ((oracle,) if oracle else ())


def test_the_same_call_twice_is_determinism_and_a_constant_is_a_tautology(tmp_path):
    assert unit(tmp_path, "assert_equal fee(1), fee(1)").oracles == ("DETERMINISM",)
    assert unit(tmp_path, "assert true").smells == ("TAUTOLOGY",)
    assert unit(tmp_path, "pay\nassert true # it did not raise").smells == ("TAUTOLOGY",)


# --- helpers ---------------------------------------------------------------------------------------------------------

def test_a_helper_of_the_project_that_checks_counts(tmp_path):
    helper = "module Checks\n  def check_fee(n)\n    expect(fee).to eq n\n  end\n  def twice(n) = check_fee(n)\n  def open_cart\n    Cart.new\n  end\nend\n"
    code = "describe Cart do\n  it('a') { check_fee 3 }\n  it('b') { twice(3) }\n  it('c') { open_cart }\n  it('d') { x = check_feed }\nend\n"
    found = facts(tmp_path, code, spec__support__checks=helper)
    assert [f.oracles for f in found.values()] == [("HELPER",), ("HELPER",), (), ()]


def test_a_test_class_is_one_through_the_classes_of_the_project(tmp_path):
    found = facts(tmp_path, "class CartTest < BaseCase\n  def test_it\n    assert_equal 1, fee\n  end\nend\n", "test/cart_test.rb",
                  test__helper="class BaseCase < Minitest::Test\nend\n")
    assert list(found) == ["CartTest#test_it"]


# --- what is around --------------------------------------------------------------------------------------------------

def test_doubles_boundaries_and_levels(tmp_path):
    found = spec(tmp_path, "mail = instance_double(MailClient, send: 1)\nstub_request(:get, 'x')\nTempfile.create('x')\nexpect(1).to eq 1")
    assert found.doubles == ("MailClient",) and {"HTTP", "FILESYSTEM"} <= set(found.boundaries) and "HTTP" in found.simulated
    assert facts(tmp_path / "a", "describe 'pay', type: :system do\n  it('is') { visit '/'\n expect(page).to have_text 'x' }\nend\n")["pay is"].boundaries == ("BROWSER",)


def test_only_the_files_of_tests_are_read(tmp_path):
    assert facts(tmp_path, "describe Cart do\n  it('is') { expect(1).to eq 1 }\nend\n", "lib/cart.rb") == {}
    assert facts(tmp_path, "describe Cart do\n  it('is') { expect(1).to eq 1 }\nend\n", "vendor/bundle/x/spec/cart_spec.rb") == {}


def test_a_broken_file_does_not_stop_the_reading():
    for code in ("describe Cart do\n it 'x' do", "it 'x' do expect(", "x = <<~A\n", "end end }", "expect(1).to", "class A < Minitest::Test\ndef test_", '"#{', "%w[", "assert_equal", "describe"):
        parse(code, "spec/a_spec.rb")


# --- found in public projects ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("code, oracle", [
    ("[1, 2].should =~ [2, 1]", "VALUE"), ("expect_loader.to receive(:require).with('x')", "INTERACTION"), ("shown.to match(/x/)", "VALUE"), ("stubs.verify_stubbed_calls", "INTERACTION"),
    ("token.verify(key)", None), ("res.must_be :not_found?", "STATUS_ONLY"), ("file.must_be :closed?", "VALUE"), ("file.wont_be :nil?", "EXISTENCE"), ("fee.must_be :>, 3", "VALUE"),
    ("assert_predicate cart, :nil?", "VALUE"), ("refute_predicate cart, :empty?", "EXISTENCE"), ("expect(cart.paid?).to be_truthy", "VALUE"), ("expect(cart.respond_to?(:pay)).to be_truthy", "EXISTENCE"),
    ("expect(cart.pay).to be_truthy", "TRUTHY"), ("wrap x.to(y)", None),
])
def test_other_ways_to_check(tmp_path, code, oracle):
    assert spec(tmp_path, code).oracles == ((oracle,) if oracle else ())


@pytest.mark.parametrize("code, smells", [
    ("pay\nraise 'must fail'\nrescue Refused => e\nexpect(e.fee).to eq 3", ()), ("begin\n pay\n flunk\nrescue Refused => e\n expect(e.fee).to eq 3\nend", ()),
    ("pay\nrescue Refused => e\nexpect(e.fee).to eq 3", ("CONDITIONAL_ASSERTION",)), ("expect { print 'x' if tty? }.to output('x').to_stdout", ()),
])
def test_a_rescue_after_a_failure_and_a_condition_inside_the_subject(tmp_path, code, smells):
    assert spec(tmp_path, code).smells == smells


def test_what_runs_after_each_example_checks_it(tmp_path):
    found = facts(tmp_path, "describe Cart do\n  context 'a' do\n    after { expect(cart.fee).to eq 3 }\n    it('pays') { cart.pay }\n  end\n  it('opens') { cart.open }\n  after(:all) { expect(1).to eq 1 }\nend\n")
    assert [f.oracles for f in found.values()] == [("VALUE",), ()]
    code = "class CartTest < Minitest::Test\n  def teardown\n    @mail.verify\n  end\n  def test_it\n    pay\n  end\nend\nclass OtherTest < Minitest::Test\n  def test_it\n    pay\n  end\nend\n"
    assert [f.oracles for f in facts(tmp_path / "m", code, "test/cart_test.rb").values()] == [("INTERACTION",), ()]


def test_a_shared_file_in_the_folder_of_specs_is_of_rspec(tmp_path):
    assert list(facts(tmp_path, "shared_examples 'a list' do\n  it('counts') { expect(1).to eq 1 }\nend\n", "spec/support/list.rb")) == ["a list counts"]


def test_a_helper_that_runs_a_block_does_not_hide_the_checks_inside_it(tmp_path):
    helpers = "module Around\n  def with_cart(n)\n    assert_equal n, 1\n    yield\n  end\n  def with_files(n)\n    loader.setup\n    yield\n  end\n  def setup\n    assert_equal 1, 1\n  end\nend\n"
    code = "class CartTest < Minitest::Test\n  def test_a\n    with_cart(1) do\n      assert cart\n    end\n  end\n  def test_b\n    with_files 2 do\n      assert cart\n    end\n  end\n" \
           "  def test_c\n    with_cart(1) { pay }\n  end\nend\n"
    assert [f.oracles for f in facts(tmp_path, code, "test/cart_test.rb", test__around=helpers).values()] == [("HELPER", "TRUTHY"), ("TRUTHY",), ("HELPER",)]


def test_a_helper_of_the_file_or_of_the_support_wins_over_one_with_its_name_elsewhere(tmp_path):
    other = "class OtherTest < Minitest::Test\n  def with_cart(n) = assert_equal(n, 1)\n  def open_cart = with_cart(2)\n  def test_o\n    open_cart\n  end\nend\n"
    support = "module Around\n  def with_cart(n)\n    Cart.new(n)\n  end\n  def close(n) = with_cart(n)\nend\n"
    code = "class CartTest < Minitest::Test\n  def open_cart = Cart.new\n  def test_a\n    with_cart(1)\n    open_cart\n    close(1)\n  end\nend\n"
    found = facts(tmp_path, code, "test/cart_test.rb", test__other_test=other, test__around=support)
    assert {n: f.oracles for n, f in found.items()} == {"CartTest#test_a": (), "OtherTest#test_o": ("HELPER",)}
