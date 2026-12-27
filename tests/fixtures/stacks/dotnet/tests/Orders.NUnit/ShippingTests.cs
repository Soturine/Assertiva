using NUnit.Framework;
using Orders;

namespace Orders.NUnit;

[TestFixture]
public class ShippingTests
{
    [TestCase(1, 990)]
    [TestCase(9999, 990)]
    public void SmallOrdersPay(int total, int fee) => Assert.That(Shipping.FeeInCents(total), Is.EqualTo(fee));

    [Test]
    public void OldFee() => Assert.That(Shipping.FeeInCents(100), Is.EqualTo(890));
}
