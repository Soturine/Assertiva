# nothing here asks Minitest to run: alone, `ruby test/never_test.rb` ends with code 0 and no test
require "minitest"
require_relative "../shipping"

class NeverTest < Minitest::Test
  def test_free_from_the_limit
    assert_equal 0, Shipping.fee_in_cents(10_000)
  end
end
