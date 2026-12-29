int feeInCents(int total) {
  if (total < 0) throw ArgumentError('negative total');
  return total >= 10000 ? 0 : 990;
}
