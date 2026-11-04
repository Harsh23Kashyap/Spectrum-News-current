"""Real CLI function, fake model responses, no network or paid calls."""
import unittest, tempfile, json, os, sys, io, contextlib
from pathlib import Path
from unittest.mock import patch
import coverage_analysis as c

class CliValidation(unittest.TestCase):

    def execute(self, results, existing=False):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / 'target.json').write_text(json.dumps([{'claim': 'The ferry closed on Monday', 'evidence_type': 'official'}]))
            (p / 'pool_claims.json').write_text(json.dumps([{'claim': 'The ferry closed on Monday'}]))
            out = p / 'result.json'
            if existing:
                out.write_text('prior result')

            def api(key, path, payload):
                if path == 'embeddings':
                    return {'data': [{'embedding': [1.0, 0.0]}, {'embedding': [1.0, 0.0]}]}
                return {'choices': [{'message': {'content': json.dumps({'results': results})}}]}
            with patch.object(c, 'api', api), patch.dict(os.environ, {'OPENAI_API_KEY': 'synthetic-not-real'}), patch.object(sys, 'argv', ['coverage_analysis', '--claims-dir', td, '--target', 'target.json', '--out', str(out)]), contextlib.redirect_stdout(io.StringIO()):
                try:
                    c.main()
                except Exception:
                    self.assertEqual(out.read_text() if out.exists() else None, 'prior result' if existing else None)
                    raise
            return json.loads(out.read_text())

    def row(self):
        return dict(target='T0', verdict='covered', match='pool-0', reason='same fact')

    def test_valid_control(self):
        d = self.execute([self.row()])
        self.assertEqual(d['summary'], {'covered': 1})
        self.assertEqual(d['total_target_claims'], 1)

    def test_invalid_match_not_counted(self):
        r = self.row()
        r['match'] = 'invented'
        with self.assertRaises(ValueError):
            self.execute([r])

    def test_duplicate_not_overwritten(self):
        with self.assertRaises(ValueError):
            self.execute([self.row(), self.row()])

    def test_omission_explicit(self):
        with self.assertRaises(ValueError):
            self.execute([])

    def test_unknown_label_not_counted(self):
        r = self.row()
        r['verdict'] = 'probably_true'
        with self.assertRaises(ValueError):
            self.execute([r])

    def test_invalid_run_preserves_existing_file(self):
        with self.assertRaises(ValueError):
            self.execute([], True)
if __name__ == '__main__':
    unittest.main()
