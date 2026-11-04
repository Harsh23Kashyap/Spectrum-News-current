import unittest
from coverage_analysis import validate_batch

class ResponseValidation(unittest.TestCase):

    def row(self, **kw):
        return dict(target='T0', verdict='covered', match='pool-0', reason='same fact', **kw)

    def validate(self, rows, batch=None, candidates=None):
        return validate_batch({'results': rows}, [0] if batch is None else batch, {0: {'pool-0'}} if candidates is None else candidates)

    def test_valid_covered(self):
        self.assertEqual(self.validate([self.row()])[0]['verdict'], 'covered')

    def test_valid_partial(self):
        r = self.row()
        r['verdict'] = 'partial'
        self.assertEqual(self.validate([r])[0]['verdict'], 'partial')

    def test_valid_unique(self):
        r = self.row()
        r.update(verdict='unique', match=None)
        self.assertEqual(self.validate([r])[0]['verdict'], 'unique')

    def test_hallucinated_match(self):
        r = self.row()
        r['match'] = 'made-up-999'
        with self.assertRaises(ValueError):
            self.validate([r])

    def test_match_valid_in_other_shortlist_not_this_one(self):
        r = self.row()
        r['match'] = 'pool-1'
        with self.assertRaises(ValueError):
            self.validate([r], candidates={0: {'pool-0'}, 1: {'pool-1'}})

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            self.validate([self.row(), self.row()])

    def test_missing(self):
        with self.assertRaises(ValueError):
            self.validate([])

    def test_other_batch(self):
        r = self.row()
        r['target'] = 'T1'
        with self.assertRaises(ValueError):
            self.validate([r])

    def test_unknown_verdict(self):
        r = self.row()
        r['verdict'] = 'probably_true'
        with self.assertRaises(ValueError):
            self.validate([r])

    def test_missing_match_for_support(self):
        r = self.row()
        r['match'] = None
        with self.assertRaises(ValueError):
            self.validate([r])

    def test_unique_cannot_cite(self):
        r = self.row()
        r['verdict'] = 'unique'
        with self.assertRaises(ValueError):
            self.validate([r])

    def test_bad_target_syntax(self):
        for target in ('t0', 'T00', 'T-1', 0, None):
            r = self.row()
            r['target'] = target
            with self.assertRaises(ValueError):
                self.validate([r])

    def test_invalid_shape(self):
        for payload in (None, [], {}, {'results': {}}, {'results': [None]}):
            with self.assertRaises(ValueError):
                validate_batch(payload, [0], {0: {'pool-0'}})

    def test_reason_required(self):
        r = self.row()
        r['reason'] = 3
        with self.assertRaises(ValueError):
            self.validate([r])

    def test_reordered_results(self):
        a = self.row()
        b = dict(a, target='T1', match='pool-1')
        self.assertEqual(set(self.validate([b, a], [0, 1], {0: {'pool-0'}, 1: {'pool-1'}})), {0, 1})

    def test_empty_pool_unique(self):
        r = self.row()
        r.update(verdict='unique', match=None)
        self.assertEqual(self.validate([r], candidates={0: set()})[0]['match'], None)
if __name__ == '__main__':
    unittest.main()
