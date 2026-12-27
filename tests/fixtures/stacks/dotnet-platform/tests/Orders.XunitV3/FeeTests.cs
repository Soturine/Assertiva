using Xunit;

namespace Orders.XunitV3;

public class FeeTests
{
    static int Fee(int total) => total >= 10000 ? 0 : 990;

    [Theory, InlineData(100, 990), InlineData(20000, 0)]
    public void ByTotal(int total, int fee) => Assert.Equal(fee, Fee(total));

    [Fact]
    public void OldFee() => Assert.Equal(890, Fee(1));

    [Fact(Skip = "not decided yet")]
    public void Express() => Assert.Equal(1990, Fee(1));
}
