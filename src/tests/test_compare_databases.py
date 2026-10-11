import importlib.util
from decimal import Decimal
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('compare_databases',
    Path(__file__).resolve().parents[1] / 'tools/compare_databases.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ComparisonTests(unittest.TestCase):
    def test_order_nulls_and_numeric_types(self):
        a = [{'id': 1, 'lat': 37.5}, {'id': 2, 'lat': None}]
        b = [{'id': 2, 'lat': None}, {'id': 1, 'lat': Decimal('37.5000000001')}]
        self.assertTrue(module.compare(a, b, ['id'])['match'])

    def test_differences_and_missing_rows(self):
        a = [{'id': 1, 'speed': 0}, {'id': 2, 'speed': 18}]
        b = [{'id': 1, 'speed': None}, {'id': 3, 'speed': 18}]
        result = module.compare(a, b, ['id'])
        self.assertFalse(result['match'])
        self.assertEqual(result['mismatched_rows'], 1)
        self.assertEqual(result['missing_in_postgres'], 1)
        self.assertEqual(result['extra_in_postgres'], 1)

    def test_boolean_numeric_conversion(self):
        self.assertTrue(module.compare([{'id': 1, 'valid': 1}],
                                       [{'id': 1, 'valid': True}], ['id'])['match'])

    def test_empty_duplicate_or_incompatible_results_fail(self):
        for a, b in [([], []), ([{'id': 1}]*2, [{'id': 1}]),
                     ([{'id': 1}], [{'other': 1}]), ([{'id': None}], [{'id': None}])]:
            with self.assertRaises(ValueError):
                module.compare(a, b, ['id'])


if __name__ == '__main__':
    unittest.main()
