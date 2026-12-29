#pragma once
#include <stdexcept>

inline int fee_in_cents(int total) {
    if (total < 0) throw std::invalid_argument("negative total");
    return total >= 10000 ? 0 : 990;
}
