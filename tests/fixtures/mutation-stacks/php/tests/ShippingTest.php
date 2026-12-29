<?php

namespace Shop\Tests;

use PHPUnit\Framework\TestCase;
use Shop\Shipping;

final class ShippingTest extends TestCase
{
    public function testSmallOrdersPay(): void
    {
        self::assertSame(990, Shipping::fee(1));
    }

    public function testBigOrdersAreFree(): void
    {
        self::assertSame(0, Shipping::fee(20000));
    }
}
