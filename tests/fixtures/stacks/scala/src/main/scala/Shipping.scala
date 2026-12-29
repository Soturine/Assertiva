package shop

def feeInCents(total: Int): Int =
  require(total >= 0, "negative total")
  if total >= 10000 then 0 else 990
