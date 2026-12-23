import unittest
from unittest.mock import patch

import mylar
from mylar import config as mylar_config
from mylar import filechecker


def _default_config():
    cfg = mylar_config.Config('./nothing')
    for key, (_, _, default_val) in mylar_config._CONFIG_DEFINITIONS.items():
        setattr(cfg, key, default_val)
    cfg.IGNORE_SEARCH_WORDS = []
    return cfg


class TestFileCheckerLatinDiacritics(unittest.TestCase):
    def test_strip_latin_accents_folds_latin_diacritics(self):
        self.assertEqual(filechecker.strip_latin_accents('Blüdwire'), 'Bludwire')
        self.assertEqual(filechecker.strip_latin_accents('Café Pokémon'), 'Cafe Pokemon')
        self.assertEqual(filechecker.strip_latin_accents(''), '')
        self.assertIsNone(filechecker.strip_latin_accents(None))

    def test_strip_latin_accents_preserves_japanese_dakuten(self):
        # Katakana/hiragana voiced marks (U+3099/U+309A) must not be stripped.
        self.assertEqual(filechecker.strip_latin_accents('ドラゴンボール'), 'ドラゴンボール')
        self.assertEqual(filechecker.strip_latin_accents('がぎぐげご ぱぴぷぺぽ'), 'がぎぐげご ぱぴぷぺぽ')

    def test_watchcomic_and_dynamic_replace_normalize_bludwire(self):
        fc = filechecker.FileChecker(watchcomic='Blüdwire')
        self.assertEqual(fc.watchcomic, 'Bludwire')
        dyn_diacritic = fc.dynamic_replace('Blüdwire')['mod_seriesname'].lower()
        dyn_ascii = fc.dynamic_replace('Bludwire')['mod_seriesname'].lower()
        self.assertEqual(dyn_diacritic, dyn_ascii)
        self.assertEqual(dyn_diacritic, 'bludwire')

    def test_parseit_decodes_latin_diacritic_filename(self):
        with patch.object(mylar, 'CONFIG', _default_config()):
            fc = filechecker.FileChecker(watchcomic='Bludwire', justparse=True, pp_mode=True)
            parsed = fc.parseit('/tmp', 'Blüdwire 001 (2026) (Digital).cbz')
        self.assertEqual(parsed['series_name_decoded'], 'Bludwire')
        dyn = fc.dynamic_replace(parsed['series_name'])['mod_seriesname'].lower()
        self.assertEqual(dyn, 'bludwire')
