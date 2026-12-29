defmodule Shipping do
  def fee_in_cents(total) when total < 0, do: raise(ArgumentError, "negative total")
  def fee_in_cents(total) when total >= 10_000, do: 0
  def fee_in_cents(_total), do: 990
end
