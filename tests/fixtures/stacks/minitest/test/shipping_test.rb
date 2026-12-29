require "minitest/autorun"
require_relative "../shipping"

class ShippingTest < Minitest::Test
  def test_small_orders_pay
    assert_equal 990, Shipping.fee_in_cents(1)
  end

  def test_negative_is_refused
    assert_raises(ArgumentError) { Shipping.fee_in_cents(-1) }
  end

  def test_old_fee
    assert_equal 890, Shipping.fee_in_cents(1)
  end

  def test_express_is_faster
    skip "waiting for the new carrier"
  end

  def test_checks_nothing
    Shipping.fee_in_cents(1)
  end
end

describe "big orders" do
  it "are free" do
    _(Shipping.fee_in_cents(20_000)).must_equal 0
  end
end
