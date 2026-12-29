<?php

test('fee by total', function (int $total, int $fee) {
    expect(fee_in_cents($total))->toBe($fee);
})->with(['small' => [1, 990], 'free' => [20000, 0]]);

describe('a negative total', function () {
    it('is refused', fn () => fee_in_cents(-1))->throws(InvalidArgumentException::class);
});

it('has the old fee', function () {
    expect(fee_in_cents(1))->toBe(890);
});

it('is faster by express', function () {
    expect(true)->toBeFalse();
})->skip('waiting for the new carrier');

it('checks nothing', function () {
    fee_in_cents(1);
});

it('waits for a price table')->todo();
