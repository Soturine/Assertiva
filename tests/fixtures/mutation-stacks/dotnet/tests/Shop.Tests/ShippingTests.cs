using Xunit;

namespace Shop.Tests;

public class ShippingTests
{
    [Fact]
    public void SmallOrdersPay() => Assert.Equal(990, Shipping.Fee(1));

    [Fact]
    public void BigOrdersAreFree() => Assert.Equal(0, Shipping.Fee(20000));
}
