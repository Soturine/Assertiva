<?php

namespace Tests\Unit;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

// a class of PHPUnit that Pest runs, and names "Free from the limit" and "Rows with data set "one""
class OldTest extends TestCase
{
    public function test_free_from_the_limit(): void
    {
        $this->assertSame(0, fee_in_cents(10000));
    }

    #[DataProvider('rows')]
    public function testRows(int $total): void
    {
        $this->assertSame(990, fee_in_cents($total));
    }

    public static function rows(): array
    {
        return ['one' => [1], [9999]];
    }
}
