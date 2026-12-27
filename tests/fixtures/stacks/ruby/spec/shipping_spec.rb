require_relative "../shipping"

RSpec.describe Shipping do
  it("charges small orders") { expect(Shipping.fee_in_cents(1)).to eq(990) }

  [10_000, 20_000].each do |total|
    it("is free from 100.00") { expect(Shipping.fee_in_cents(total)).to eq(0) }
  end

  it("refuses a negative total") { expect { Shipping.fee_in_cents(-1) }.to raise_error(ArgumentError) }

  it("has the old fee") { expect(Shipping.fee_in_cents(1)).to eq(890) }

  it("is faster by express")
end
