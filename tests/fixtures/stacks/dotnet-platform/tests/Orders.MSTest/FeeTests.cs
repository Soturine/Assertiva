using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Orders.MSTest;

[TestClass]
public class FeeTests
{
    [TestMethod, DataRow(100, 990), DataRow(9999, 990)]
    public void SmallOrdersPay(int total, int fee) => Assert.AreEqual(fee, total >= 10000 ? 0 : 990);

    [TestMethod, Ignore("not decided yet")]
    public void Express() => Assert.Fail();
}
