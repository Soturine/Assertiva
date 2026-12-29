defmodule ShippingTest do
  use ExUnit.Case, async: true

  test "small orders pay" do
    assert Shipping.fee_in_cents(1) == 990
  end

  describe "big orders" do
    test "are free" do
      assert Shipping.fee_in_cents(20_000) == 0
    end
  end

  test "a negative total is refused" do
    assert_raise ArgumentError, fn -> Shipping.fee_in_cents(-1) end
  end

  test "old fee" do
    assert Shipping.fee_in_cents(1) == 890
  end

  @tag skip: "waiting for the new carrier"
  test "is faster by express" do
    assert false
  end

  @tag :slow
  test "every total" do
    assert false
  end

  test "checks nothing" do
    Shipping.fee_in_cents(1)
  end
end

defmodule BrokenSetupTest do
  use ExUnit.Case

  setup_all do
    raise "no database"
  end

  test "never starts" do
    assert true
  end
end
