namespace Orders;

public static class Shipping
{
    /// <summary>Orders of 100.00 or more ship for free; the others pay 9.90. A negative total is refused.</summary>
    public static int FeeInCents(int totalInCents)
    {
        if (totalInCents < 0) throw new ArgumentOutOfRangeException(nameof(totalInCents));
        return totalInCents >= 10000 ? 0 : 990;
    }
}
