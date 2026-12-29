import 'package:shop/shipping.dart';
import 'package:test/test.dart';

void main() {
  test('small orders pay', () => expect(feeInCents(1), 990));

  group('big orders', () {
    for (final total in [10000, 20000]) {
      test('are free', () => expect(feeInCents(total), 0));
    }
  });

  test('a negative total is refused', () => expect(() => feeInCents(-1), throwsArgumentError));

  test('old fee', () => expect(feeInCents(1), 890));

  test('is faster by express', () => expect(true, isFalse), skip: 'waiting for the new carrier');

  test('checks nothing', () {
    feeInCents(1);
  });
}
