<?php

namespace Shop;

final class Shipping
{
    public static function fee(int $total): int
    {
        return $total >= 10000 ? 0 : 990;
    }
}
