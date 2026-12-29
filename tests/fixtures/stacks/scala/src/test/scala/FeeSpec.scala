package shop

import org.scalatest.wordspec.AnyWordSpec

class FeeSpec extends AnyWordSpec:
  "A big order" should {
    "be free" in { assert(feeInCents(20000) == 0) }
    "be faster by express" ignore { assert(false) }
  }
