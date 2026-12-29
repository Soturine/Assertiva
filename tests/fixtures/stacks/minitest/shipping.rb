module Shipping
  def self.fee_in_cents(total)
    raise ArgumentError, "negative total" if total.negative?

    total >= 10_000 ? 0 : 990
  end
end
