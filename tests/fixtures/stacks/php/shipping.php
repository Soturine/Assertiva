<?php

function fee_in_cents(int $total): int
{
    if ($total < 0) {
        throw new InvalidArgumentException('negative total');
    }
    return $total >= 10000 ? 0 : 990;
}
