import pathlib
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

import mylar
from mylar import config as mylar_config
from mylar import getcomics, process, search


class TestPersMedia72Fixes(unittest.TestCase):
    def test_generate_id_prowlarr_and_nzbgeek(self):
        # NZBgeek guid= URL should extract the guid directly
        nzbgeek_guid = "https://nzbgeek.info/geekseek.php?guid=abc123def456"
        self.assertEqual(
            search.generate_id("NZBgeek (newznab)", nzbgeek_guid, "Ghost Rider"),
            "abc123def456",
        )

        # Prowlarr Newznab download URLs must hash unique link token instead of returning 'download'
        p1 = "http://localhost:11554/6/download?apikey=secret&link=tokAAA&file=a.nzb"
        p2 = "http://localhost:11554/6/download?apikey=secret&link=tokBBB&file=b.nzb"
        id1 = search.generate_id("NZBgeek (newznab)", p1, "X-Men")
        id2 = search.generate_id("NZBgeek (newznab)", p2, "X-Men")
        self.assertNotEqual(id1, "download")
        self.assertNotEqual(id2, "download")
        self.assertEqual(id1, hashlib.sha1(b"tokAAA").hexdigest())
        self.assertEqual(id2, hashlib.sha1(b"tokBBB").hexdigest())
        self.assertNotEqual(id1, id2)

    def test_postprocessor_direct_issueid_fail_invokes_failed(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            staging_dir = tmp_path / "Ghost.Rider.2012.001"
            staging_dir.mkdir()
            (staging_dir / "bad.cbz").write_bytes(b"fake")

            failed_calls = []

            class FakePP:
                def __init__(self, nzb_name, nzb_folder, issueid=None, queue=None, comicid=None, apicall=False, ddl=False):
                    self.queue = queue

                def Process(self):
                    self.queue.put([{"self.log": "", "mode": "fail", "annchk": "no"}])

            class FakeFailedProcessor:
                def __init__(self, **kwargs):
                    failed_calls.append(kwargs)
                    self._q = kwargs["queue"]

                def Process(self):
                    self._q.put([{"mode": "stop"}])

            cfg = mylar_config.Config("./nothing")
            cfg.FAILED_DOWNLOAD_HANDLING = True
            with (
                patch.object(mylar, "CONFIG", cfg, create=True),
                patch.object(mylar, "APILOCK", False, create=True),
                patch.object(mylar.PostProcessor, "PostProcessor", FakePP),
                patch.object(mylar.Failed, "FailedProcessor", FakeFailedProcessor),
            ):
                proc = process.Process(
                    "Ghost.Rider.2012.001",
                    str(staging_dir),
                    failed=False,
                    issueid="999999",
                    comicid="11183",
                    apicall=False,
                    ddl=False,
                    download_info=None,
                )
                proc.post_process()
            self.assertEqual(len(failed_calls), 1)
            self.assertEqual(failed_calls[0]["issueid"], "999999")
            self.assertIsNone(failed_calls[0]["id"])

    def test_getcomics_cookie_receipt_connection_error_handled(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            (tmp_path / "html_cache").mkdir()
            cfg = mylar_config.Config("./nothing")
            cfg.CACHE_DIR = str(tmp_path)
            cfg.ENABLE_FLARESOLVERR = True
            cfg.FLARESOLVERR_URL = "http://127.0.0.1:23290/v1"
            cfg.DDL_LOCATION = str(tmp_path)
            cfg.JD2_ENABLE = False
            cfg.PACK_PRIORITY = True
            cfg.DDL_QUERY_DELAY = 0

            gc = getcomics.GC.__new__(getcomics.GC)
            gc.session = MagicMock()
            gc.session.post.side_effect = requests.exceptions.ConnectionError("Connection refused")
            gc.session_path = str(tmp_path / ".gc_cookies.dat")
            gc.flare_headers = {"Content-Type": "application/json"}
            gc.headers = {}
            gc.url = "https://getcomics.org/"
            gc.query = {"comicname": "X-Men", "issue": "41", "year": "2026"}
            gc.comicid = "1"
            gc.issueid = "2"
            gc.pack_receipts = []
            gc.search_format = ["%s #%s (%s)"]
            gc.provider_stat = {"lastrun": "2026-01-01 00:00:00"}

            with (
                patch.object(mylar, "CONFIG", cfg, create=True),
                patch.object(mylar, "DDL_LOCK", False, create=True),
                patch.object(mylar, "DDL_QUEUED", [], create=True),
                patch.object(mylar.getcomics.db, "DBConnection", MagicMock()),
                patch.object(mylar.helpers, "disable_provider", lambda *a, **k: None),
            ):
                self.assertEqual(gc.search(), "no results")
                self.assertIsNone(gc.loadsite("2", "https://getcomics.org/test"))
                res = gc.downloadit("id1", "https://getcomics.org/dl", "https://getcomics.org/test", issueid="2")
                self.assertFalse(res["success"])
                self.assertFalse(mylar.DDL_LOCK)

    def test_postprocessor_cover_year_and_special_guards(self):
        repo_root = pathlib.Path(__file__).resolve().parents[1]
        pp_text = (repo_root / "mylar" / "PostProcessor.py").read_text(encoding="utf-8")
        self.assertIn("'special' not in cs['DynamicName']", pp_text)
        self.assertIn("'special' not in dynamic_seriesname", pp_text)
        self.assertEqual(
            pp_text.count("Cover IssueDate year %s matches filename year %s"),
            2,
            "Both PostProcessor year checks should honor cover IssueDate year",
        )
