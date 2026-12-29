namespace Shop;

public static class Shipping
{
    public static int Fee(int total)
    {
        return total >= 10000 ? 0 : 990;
    }
}
