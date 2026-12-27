using Orders;
using Xunit;

namespace Orders.Tests;

public class ShippingTests
{
    [Fact]
    public void SmallOrdersPay() => Assert.Equal(990, Shipping.FeeInCents(5000));

    [Theory]
    [InlineData(20000, 0)]
    [InlineData(100, 990)]
    public void FeeByTotal(int total, int fee) => Assert.Equal(fee, Shipping.FeeInCents(total));

    [Fact]
    public void NegativeIsRefused() => Assert.Throws<ArgumentOutOfRangeException>(() => Shipping.FeeInCents(-1));

    [Fact(Skip = "waiting for the new carrier")]
    public void ExpressIsFaster() => Assert.Fail("not written");
}
