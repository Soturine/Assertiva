#include <iostream>
#include <string>

static int fee_in_cents(int total) { return total >= 10000 ? 0 : 990; }

static int check(int shown, int expected) {
    if (shown == expected) return 0;
    std::cerr << "expected " << expected << ", got " << shown << "\n";
    return 1;
}

int main(int count, char **values) {
    const std::string name = count > 1 ? values[1] : "";
    if (name == "small") return check(fee_in_cents(1), 990);
    if (name == "big") return check(fee_in_cents(20000), 0);
    if (name == "old") return check(fee_in_cents(1), 890);
    return 2;
}
