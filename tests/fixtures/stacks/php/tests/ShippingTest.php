<?php

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

final class ShippingTest extends TestCase
{
    public static function totals(): array
    {
        return ['small' => [1, 990], 'free' => [20000, 0]];
    }

    /** @dataProvider totals */
    #[DataProvider('totals')]
    public function testFeeByTotal(int $total, int $fee): void
    {
        $this->assertSame($fee, fee_in_cents($total));
    }

    public function testNegativeIsRefused(): void
    {
        $this->expectException(InvalidArgumentException::class);
        fee_in_cents(-1);
    }

    public function testOldFee(): void
    {
        $this->assertSame(890, fee_in_cents(1));
    }

    public function testExpressIsFaster(): void
    {
        $this->markTestSkipped('waiting for the new carrier');
    }

    public function testChecksNothing(): void
    {
        fee_in_cents(1);
    }
}
