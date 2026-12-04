import json
from pathlib import Path
import tempfile
import unittest

import pandas as pd

from runtime_paths import RETIRED_WUM_DEFAULTS, initialize_wum_defaults
from server_client import _target_names


class TargetNamesTest(unittest.TestCase):

    def test_unknown_target_gets_no_placeholder_name(self):
        group = pd.DataFrame([{'EMAIL': 'me@x.com', 'FIRSTFROMNAME': 'Ayaz', 'LASTFROMNAME': 'A'}])
        self.assertEqual(_target_names({'target_email': 'ralph@x.com'}, group), ('', ''))

    def test_local_account_target_uses_its_names(self):
        group = pd.DataFrame([{'EMAIL': 'Ralph@x.com', 'FIRSTFROMNAME': 'Ralph', 'LASTFROMNAME': 'Brown'}])
        self.assertEqual(_target_names({'target_email': 'ralph@x.com'}, group), ('Ralph', 'Brown'))

    def test_server_supplied_names_win(self):
        result = {'target_email': 'r@x.com', 'target_first_name': 'Rafe', 'target_last_name': 'B'}
        self.assertEqual(_target_names(result, pd.DataFrame()), ('Rafe', 'B'))

    def test_nan_names_are_blank(self):
        group = pd.DataFrame([{'EMAIL': 'r@x.com', 'FIRSTFROMNAME': float('nan'), 'LASTFROMNAME': None}])
        self.assertEqual(_target_names({'target_email': 'r@x.com'}, group), ('', ''))


class PromptUpgradeTest(unittest.TestCase):

    def _setup(self, root, installed_prompt):
        defaults = root / 'defaults' / 'wum_config'
        defaults.mkdir(parents=True)
        (defaults / 'PROMPT1.txt').write_text('new prompt', encoding='utf-8')
        installed = root / 'data' / 'wum_config'
        installed.mkdir(parents=True)
        (installed / 'PROMPT1.txt').write_bytes(installed_prompt.encode('utf-8'))
        initialize_wum_defaults(root / 'data', root / 'defaults')
        return (installed / 'PROMPT1.txt').read_text(encoding='utf-8')

    def test_untouched_old_default_prompt_is_upgraded(self):
        old = RETIRED_WUM_DEFAULTS['PROMPT1.txt'][0].replace('\n', '\r\n')
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self._setup(Path(d), old), 'new prompt')

    def test_customer_prompt_is_kept(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self._setup(Path(d), 'my own prompt'), 'my own prompt')

    def test_shipped_prompt_is_the_wum_colleague_prompt(self):
        text = Path('wum_defaults/wum_config/PROMPT1.txt').read_text(encoding='utf-8')
        self.assertTrue(text.startswith('Pretend that you are a {'))
        self.assertNotIn('[TONAME]', text)


if __name__ == '__main__':
    unittest.main()
