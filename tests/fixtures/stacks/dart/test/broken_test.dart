import 'package:shop/no_such_file.dart';
import 'package:test/test.dart';

void main() {
  test('never loads', () => expect(price(), 1));
}
