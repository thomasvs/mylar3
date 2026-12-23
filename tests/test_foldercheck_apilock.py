import unittest
from types import SimpleNamespace
from unittest.mock import patch

import mylar
from mylar import PostProcessor as pp_module


class TestFolderCheckApiLock(unittest.TestCase):
    def test_foldercheck_acquires_and_releases_apilock(self):
        observed_lock = []

        class FakePP:
            def __init__(self, *args, **kwargs):
                pass

            def Process(self):
                observed_lock.append(mylar.APILOCK)
                return None

        cfg = SimpleNamespace(CHECK_FOLDER='/tmp/check')
        with patch.object(mylar, 'CONFIG', cfg), \
             patch.object(mylar, 'IMPORTLOCK', False, create=True), \
             patch.object(mylar, 'APILOCK', False, create=True), \
             patch.object(mylar, 'MONITOR_STATUS', 'Waiting', create=True), \
             patch.object(pp_module.helpers, 'job_management'), \
             patch.object(pp_module.helpers, 'utctimestamp', return_value='2026-12-23T00:00:00'), \
             patch.object(pp_module, 'PostProcessor', FakePP):
            pp_module.FolderCheck().run()
            self.assertEqual(observed_lock, [True])
            self.assertFalse(mylar.APILOCK)

    def test_foldercheck_releases_apilock_on_exception(self):
        class ExplodingPP:
            def __init__(self, *args, **kwargs):
                pass

            def Process(self):
                raise RuntimeError('boom')

        cfg = SimpleNamespace(CHECK_FOLDER='/tmp/check')
        with patch.object(mylar, 'CONFIG', cfg), \
             patch.object(mylar, 'IMPORTLOCK', False, create=True), \
             patch.object(mylar, 'APILOCK', False, create=True), \
             patch.object(mylar, 'MONITOR_STATUS', 'Waiting', create=True), \
             patch.object(pp_module.helpers, 'job_management'), \
             patch.object(pp_module.helpers, 'utctimestamp', return_value='2026-12-23T00:00:00'), \
             patch.object(pp_module, 'PostProcessor', ExplodingPP):
            with self.assertRaises(RuntimeError):
                pp_module.FolderCheck().run()
            self.assertFalse(mylar.APILOCK)

    def test_foldercheck_defers_when_apilock_held(self):
        cfg = SimpleNamespace(CHECK_FOLDER='/tmp/check')
        with patch.object(mylar, 'CONFIG', cfg), \
             patch.object(mylar, 'IMPORTLOCK', False, create=True), \
             patch.object(mylar, 'APILOCK', True, create=True):
            result = pp_module.FolderCheck().run()
            self.assertEqual(result, {'status': 'IN PROGRESS'})
            self.assertTrue(mylar.APILOCK)
