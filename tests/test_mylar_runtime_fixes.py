import errno
import queue
import sqlite3
import tempfile
import unittest
import zipfile
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from pathlib import Path

import requests

import mylar
from lib.rtorrent import RTorrent as LibRTorrent
from mylar import PostProcessor, cmtagmylar, db, helpers, rsscheck, search, test as rtorrent_runner
from mylar import config as mylar_config
from mylar.torrent.clients import rtorrent as rtorrent_client


def _init_db(db_path: Path):
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE comics (
            ComicID TEXT, ComicName TEXT, ComicSortName TEXT, ComicYear TEXT,
            DateAdded TEXT, Status TEXT, IncludeExtras INTEGER, Have INTEGER,
            Total INTEGER, ComicImage TEXT, FirstImageSize INTEGER,
            ComicPublisher TEXT, PublisherImprint TEXT, ComicLocation TEXT,
            ComicPublished TEXT, NewPublish TEXT, LatestIssue TEXT,
            intLatestIssue INT, LatestDate TEXT, Description TEXT,
            DescriptionEdit TEXT, QUALalt_vers TEXT, QUALtype TEXT,
            QUALscanner TEXT, QUALquality TEXT, LastUpdated TEXT,
            AlternateSearch TEXT, UseFuzzy TEXT, ComicVersion TEXT,
            SortOrder INTEGER, DetailURL TEXT, ForceContinuing INTEGER,
            ComicName_Filesafe TEXT, AlternateFileName TEXT, ComicImageURL TEXT,
            ComicImageALTURL TEXT, DynamicComicName TEXT, AllowPacks TEXT,
            Type TEXT, Corrected_SeriesYear TEXT, Corrected_Type TEXT,
            TorrentID_32P TEXT, LatestIssueID TEXT, Collects CLOB,
            IgnoreType INTEGER, AgeRating TEXT, FilesUpdated TEXT,
            seriesjsonPresent INT, dirlocked INTEGER, cv_removed INTEGER,
            not_updated_db TEXT
        );
        CREATE TABLE issues (
            IssueID TEXT, ComicName TEXT, IssueName TEXT, Issue_Number TEXT,
            DateAdded TEXT, Status TEXT, Type TEXT, ComicID TEXT,
            ArtworkURL TEXT, ReleaseDate TEXT, Location TEXT, IssueDate TEXT,
            DigitalDate TEXT, Int_IssueNumber INT, ComicSize TEXT,
            AltIssueNumber TEXT, IssueDate_Edit TEXT, ImageURL TEXT,
            ImageURL_ALT TEXT, forced_file INT, inCacheDIR TEXT
        );
        CREATE TABLE annuals (
            IssueID TEXT, Issue_Number TEXT, IssueName TEXT, IssueDate TEXT,
            Status TEXT, ComicID TEXT, GCDComicID TEXT, Location TEXT,
            ComicSize TEXT, Int_IssueNumber INT, ComicName TEXT,
            ReleaseDate TEXT, DigitalDate TEXT, ReleaseComicID TEXT,
            ReleaseComicName TEXT, IssueDate_Edit TEXT, DateAdded TEXT,
            Deleted INT DEFAULT 0
        );
        CREATE TABLE weekly (
            SHIPDATE TEXT, PUBLISHER TEXT, ISSUE TEXT, COMIC TEXT,
            EXTRA TEXT, STATUS TEXT, ComicID TEXT, IssueID TEXT,
            DynamicName TEXT, volume TEXT, weeknumber TEXT, year TEXT,
            format TEXT, row_number INTEGER
        );
        CREATE TABLE nzblog (
            IssueID TEXT, NZBName TEXT, SARC TEXT, PROVIDER TEXT,
            ID TEXT, AltNZBName TEXT, OneOff TEXT
        );
        CREATE TABLE failed (
            ID TEXT, Status TEXT, ComicID TEXT, IssueID TEXT, Provider TEXT,
            ComicName TEXT, Issue_Number TEXT, NZBName TEXT, DateFailed TEXT
        );
        CREATE TABLE storyarcs (
            DynamicComicName TEXT, StoryArc TEXT, StoryArcID TEXT, ComicID TEXT,
            IssueID TEXT, IssueArcID TEXT, IssueNumber TEXT, ComicName TEXT,
            SeriesYear TEXT, Publisher TEXT, Volume TEXT, ReadingOrder TEXT
        );
        CREATE TABLE snatched (
            IssueID TEXT, ComicName TEXT, Issue_Number TEXT, Size INTEGER,
            DateAdded TEXT, Status TEXT, FolderName TEXT, ComicID TEXT,
            Provider TEXT, Hash TEXT, crc TEXT
        );
        """
    )
    conn.commit()
    conn.close()


def _make_config(tmp_path: Path):
    cfg = mylar_config.Config("./nothing")
    for key, (_, _, default_val) in mylar_config._CONFIG_DEFINITIONS.items():
        setattr(cfg, key, default_val)
    cache_dir = str(tmp_path / "cache")
    cfg.FILE_OPTS = "move"
    cfg.CACHE_DIR = cache_dir
    cfg.DDL_LOCATION = cache_dir
    cfg.CHECK_FOLDER = str(tmp_path / "check")
    cfg.MANUAL_PP_FOLDER = str(tmp_path / "manual_pp")
    cfg.DESTINATION_DIR = str(tmp_path / "library")
    cfg.IGNORE_SEARCH_WORDS = []
    cfg.ANNUALS_ON = False
    cfg.ENABLE_META = False
    cfg.CRC_CHECK = False
    cfg.ARCHIVE_CHECK = False
    cfg.RENAME_FILES = False
    cfg.FOLDER_SCAN_LOG_VERBOSE = False
    cfg.BLACKLISTED_PUBLISHERS = []
    return cfg


class TestMylarRuntimeFixes(unittest.TestCase):
    def test_tidyup_preserves_cache_and_ddl_root_on_direct_ddl_cleanup(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            cache_dir = tmp_path / "cache"
            cache_dir.mkdir(parents=True)
            issue_file = cache_dir / "Black Cat 017 (2027).cbz"
            issue_file.write_bytes(b"cbz")

            cfg = _make_config(tmp_path)
            with (
                patch.object(mylar, "CONFIG", cfg, create=True),
                patch.object(mylar, "CACHE_DIR", str(cache_dir), create=True),
                patch.object(PostProcessor.logger, "error") as mock_log_error,
            ):
                with patch.object(mylar, "APILOCK", False, create=True):
                    pp = PostProcessor.PostProcessor(
                        nzb_name="Black Cat 017 (2027).cbz",
                        nzb_folder=str(issue_file),
                        issueid="123",
                        apicall=True,
                        ddl=True,
                    )
                    # Direct DDL when cache becomes empty after moving the sole file
                    pp.tidyup(odir=None, del_nzbdir=True, filename="Black Cat 017 (2027).cbz")
                self.assertFalse(issue_file.exists())
                self.assertTrue(cache_dir.is_dir())
                mock_log_error.assert_not_called()

                # Direct DDL when other unrelated cache items remain inside cache_dir
                second_file = cache_dir / "Deadpool 011.cbz"
                second_file.write_bytes(b"cbz2")
                (cache_dir / "178889.jpg").write_bytes(b"cover")
                with patch.object(mylar, "APILOCK", False, create=True):
                    pp2 = PostProcessor.PostProcessor(
                        nzb_name="Deadpool 011.cbz",
                        nzb_folder=str(second_file),
                        issueid="124",
                        apicall=True,
                        ddl=True,
                    )
                    pp2.tidyup(odir=None, del_nzbdir=True, filename="Deadpool 011.cbz")
                self.assertFalse(second_file.exists())
                self.assertTrue(cache_dir.is_dir())
                self.assertTrue((cache_dir / "178889.jpg").exists())
                mock_log_error.assert_not_called()

    def test_postprocessor_oneshot_none_issue_number_no_unbound_local(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            _init_db(tmp_path / "mylar.db")
            with patch.object(mylar, "DATA_DIR", str(tmp_path), create=True):
                myDB = db.DBConnection()
                myDB.action(
                    "INSERT INTO comics (ComicID, ComicName, ComicYear, Status, Have, Total, ComicPublished, DynamicComicName, Type, ComicLocation, LatestIssue, intLatestIssue, LatestDate, LastUpdated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    ("28241", "Buffy Tales", "2002", "Paused", 1, 1, "2002", "buffytales", "One-Shot", str(tmp_path / "library" / "Buffy"), "1", 1000, "2002-02-01", "2026-12-09 00:00:00"),
                )
                myDB.action(
                    "INSERT INTO issues (IssueID, ComicID, ComicName, Issue_Number, Int_IssueNumber, IssueDate, ReleaseDate, Status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("173707", "28241", "Buffy Tales", "1", 1000, "2002-02-01", "2002-02-01", "Wanted"),
                )

                staging = tmp_path / "complete" / "Buffy.Tales.2001"
                staging.mkdir(parents=True)
                comic_file = staging / "Buffy Tales (2001).cbz"
                with zipfile.ZipFile(comic_file, "w") as zf:
                    zf.writestr("page01.jpg", b"jpegdata")

                cfg = _make_config(tmp_path)
                ppqueue = queue.Queue()
                parsed_fl = {
                    "series_name": "Buffy Tales",
                    "alt_series": None,
                    "issue_number": None,
                    "issueid": None,
                    "comicfilename": "Buffy Tales (2001).cbz",
                    "comiclocation": str(staging),
                    "sub": None,
                    "issue_year": "2001",
                }
                mock_fc_instance = MagicMock()
                mock_fc_instance.listFiles.return_value = {"comiclist": [parsed_fl], "comiccount": 1}
                mock_fc_instance.dynamic_replace.return_value = {"mod_seriesname": "buffy|tales"}
                mock_fc_instance.matchIT.return_value = {"process_status": "fail"}

                with (
                    patch.object(mylar, "CONFIG", cfg, create=True),
                    patch.object(mylar, "APILOCK", False, create=True),
                    patch.object(PostProcessor.filechecker, "FileChecker", return_value=mock_fc_instance),
                ):
                    pp = PostProcessor.PostProcessor(
                        nzb_name="Manual Run",
                        nzb_folder=str(tmp_path / "complete"),
                        queue=ppqueue,
                    )
                    pp.Process()

                res = ppqueue.get_nowait()
                self.assertEqual(res[0]["mode"], "stop")

    def test_issue_find_ids_handles_decimal_multipart_and_single_annual(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            _init_db(tmp_path / "mylar.db")
            with patch.object(mylar, "DATA_DIR", str(tmp_path), create=True):
                myDB = db.DBConnection()
                for idx, num in enumerate(["0.5", "1", "2", "3", "4", "5"], start=1):
                    int_num = int(float(num) * 1000)
                    myDB.action(
                        "INSERT INTO issues (IssueID, ComicID, ComicName, Issue_Number, Int_IssueNumber, Status) VALUES (?, ?, ?, ?, ?, ?)",
                        (str(idx), "900", "Darque Razor", num, int_num, "Wanted"),
                    )

                with (
                    patch.object(mylar, "CONFIG", _make_config(tmp_path), create=True),
                    patch.object(mylar, "PACK_ISSUEIDS_DONT_QUEUE", {}, create=True),
                ):
                    res = helpers.issue_find_ids("Darque Razor", "900", "0.5 - 5", "0.5", "pack_1")
                    self.assertTrue(res["valid"])
                    self.assertIn(0.5, res["issue_range"])
                    self.assertIn(5, res["issue_range"])

                    res_multi = helpers.issue_find_ids("Darque Razor", "900", "0.5, 2-4, invalid", "0.5", "pack_2")
                    self.assertTrue(res_multi["valid"])
                    self.assertEqual(res_multi["issue_range"], [0.5, 2, 3, 4])

                    res_ann = helpers.issue_find_ids("Darque Razor", "900", "Annual 1", "1", "pack_3")
                    self.assertTrue(res_ann["valid"])
                    self.assertEqual(res_ann["issue_range"], [1])

    def test_search_compute_cmloopit_and_http_429_no_errno_dump(self):
        self.assertEqual(search._compute_cmloopit("0.5", "0"), 1)
        self.assertEqual(search._compute_cmloopit("1.5", "1"), 1)
        self.assertEqual(search._compute_cmloopit("infinity", "infinity"), 1)
        self.assertEqual(search._compute_cmloopit("5", "5"), 3)
        self.assertEqual(search._compute_cmloopit("12", "12"), 2)

        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = _make_config(Path(tmpdir))
            cfg.USENET_RETENTION = None
            resp_429 = requests.Response()
            resp_429.status_code = 429
            http_err = requests.exceptions.HTTPError("429 Client Error: Too Many Requests", response=resp_429)

            scarios = {
                "ComicName": "Darque Razor",
                "unaltered_ComicName": "Darque Razor",
                "tmp_IssueNumber": "0.5",
                "Publisher": "Icon",
                "issuetitle": None,
                "current_prov": {
                    "Tabula Rasa (Prowlarr)": {
                        "type": "newznab",
                        "lastrun": 0,
                        "active": True,
                        "hits": 0,
                        "id": 5,
                    }
                },
                "send_prov_count": 1,
                "nzbprov": "Tabula Rasa (Prowlarr)",
                "RSS": "no",
                "UseFuzzy": "0",
                "StoreDate": "1997-01-01",
                "IssueDate": "1997-01-01",
                "digitaldate": "0000-00-00",
                "booktype": "Print",
                "ignore_booktype": False,
                "SeriesYear": "1997",
                "ComicVersion": None,
                "IssDateFix": "no",
                "ComicYear": "1997",
                "IssueID": "10",
                "ComicID": "900",
                "IssueNumber": "0.5",
                "manual": False,
                "newznab_host": ("Tabula Rasa (Prowlarr)", "http://localhost:11554/5/api", "0", "key", "#7030", "1", "0"),
                "torznab_host": None,
                "oneoff": False,
                "tmpprov": "Tabula Rasa (Prowlarr) (newznab)",
                "SARC": None,
                "IssueArcID": None,
                "cmloopit": 1,
                "chktpb": 0,
                "smode": "want",
                "findit": {"status": False, "provider": "Tabula Rasa (Prowlarr)", "lastrun": 0},
            }

            with (
                patch.object(mylar, "CONFIG", cfg, create=True),
                patch.object(mylar, "USER_AGENT", "Mylar3", create=True),
                patch.object(search.requests, "get", side_effect=http_err),
                patch.object(search, "last_run_check"),
                patch.object(helpers, "disable_provider") as mock_disable,
                patch.object(search.logger, "warn") as mock_warn,
            ):
                foundc = search.search_the_matrix(scarios)

            self.assertFalse(foundc["status"])
            mock_disable.assert_called_once_with("Tabula Rasa (Prowlarr) (newznab)", "HTTP 429 Too Many Requests")
            logged = "\n".join(str(call.args[0]) for call in mock_warn.call_args_list)
            self.assertIn("[HTTP 429]", logged)
            self.assertNotIn("ENODEV", logged)

            # Plain RequestException without connection errno should NOT falsely disable provider
            req_err = requests.exceptions.RequestException("bad parse")
            with (
                patch.object(mylar, "CONFIG", cfg, create=True),
                patch.object(mylar, "USER_AGENT", "Mylar3", create=True),
                patch.object(search.requests, "get", side_effect=req_err),
                patch.object(search, "last_run_check"),
                patch.object(helpers, "disable_provider") as mock_disable2,
            ):
                foundc2 = search.search_the_matrix(scarios)
            self.assertFalse(foundc2["status"])
            mock_disable2.assert_not_called()

    def test_torsend2client_multi_hop_magnet_redirect_and_error_fail(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = _make_config(Path(tmpdir))
            hop1 = SimpleNamespace(status_code=302, headers={"Location": "/hop2"})
            hop2 = SimpleNamespace(status_code=302, headers={"Location": "magnet:?xt=urn:btih:ABCDEF1234567890ABCDEF1234567890ABCDEF12"})
            mock_scraper = MagicMock()
            mock_scraper.get.side_effect = [hop1, hop2]

            with (
                patch.object(mylar, "CONFIG", cfg, create=True),
                patch.object(mylar, "USER_AGENT", "Mylar3", create=True),
                patch.object(mylar, "USE_RTORRENT", True, create=True),
                patch.object(mylar, "USE_UTORRENT", False, create=True),
                patch.object(mylar, "USE_TRANSMISSION", False, create=True),
                patch.object(mylar, "USE_DELUGE", False, create=True),
                patch.object(mylar, "USE_QBITTORRENT", False, create=True),
                patch.object(mylar, "USE_WATCHDIR", False, create=True),
                patch.object(rsscheck.cfscrape, "create_scraper", return_value=mock_scraper),
                patch("mylar.test.RTorrent") as mock_rt_cls,
            ):
                mock_rt_cls.return_value.main.return_value = {"hash": "ABCDEF1234567890ABCDEF1234567890ABCDEF12"}
                info = rsscheck.torsend2client("Fear Itself", "1", "2011", "http://localhost:11554/9/dl", "LimeTorrents (Prowlarr)")

            self.assertIsInstance(info, dict)
            self.assertEqual(info["clientmode"], "rtorrent")
            self.assertTrue(info["link"].startswith("magnet:"))
            # Ensure scraper never tried fetching magnet: directly over HTTP
            called_urls = [c.args[0] for c in mock_scraper.get.call_args_list]
            self.assertEqual(called_urls, ["http://localhost:11554/9/dl", "http://localhost:11554/hop2"])

            # Exception during download returns "fail" instead of UnboundLocalError on r
            mock_scraper_err = MagicMock()
            mock_scraper_err.get.side_effect = requests.exceptions.RequestException("conn reset")
            with (
                patch.object(mylar, "CONFIG", cfg, create=True),
                patch.object(mylar, "USER_AGENT", "Mylar3", create=True),
                patch.object(mylar, "USE_RTORRENT", True, create=True),
                patch.object(mylar, "USE_UTORRENT", False, create=True),
                patch.object(mylar, "USE_TRANSMISSION", False, create=True),
                patch.object(mylar, "USE_DELUGE", False, create=True),
                patch.object(mylar, "USE_QBITTORRENT", False, create=True),
                patch.object(mylar, "USE_WATCHDIR", False, create=True),
                patch.object(rsscheck.cfscrape, "create_scraper", return_value=mock_scraper_err),
            ):
                fail_res = rsscheck.torsend2client("Fear Itself", "1", "2011", "http://localhost:11554/9/dl", "LimeTorrents (Prowlarr)")
            self.assertEqual(fail_res, "fail")

    def test_rtorrent_magnet_base32_verify_load_false_and_no_sys_exit(self):
        b32_hash = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"  # 32 base32 chars = 20 bytes
        hex_hash = helpers.normalize_torrent_hash(f"magnet:?xt=urn:btih:{b32_hash}")
        self.assertIsInstance(hex_hash, str)
        self.assertEqual(len(hex_hash), 40)

        # lib/rtorrent load_magnet with verify_load=False accepts unresolved .meta torrent
        rt_lib = LibRTorrent.__new__(LibRTorrent)
        rt_lib.client_version = (0, 9, 8)
        meta_tor = SimpleNamespace(info_hash=hex_hash, name=f"{hex_hash}.meta", start=MagicMock())
        rpc_conn = MagicMock()
        rt_lib._get_conn = MagicMock(return_value=rpc_conn)
        rt_lib.get_torrents = MagicMock(return_value=[meta_tor])
        loaded = rt_lib.load_magnet(f"magnet:?xt=urn:btih:{b32_hash}", hex_hash, verify_load=False, verify_retries=1)
        self.assertIs(loaded, meta_tor)
        getattr(rpc_conn, "load.normal").assert_called_once_with("", f"magnet:?xt=urn:btih:{b32_hash}")

        # mylar/torrent/clients/rtorrent.py uses verify_load=False and handles set_directory failure on .meta
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = _make_config(Path(tmpdir))
            cfg.RTORRENT_STARTONLOAD = True
            cfg.RTORRENT_LABEL = "comics"
            cfg.RTORRENT_DIRECTORY = "/tmp/comics"
            meta_tor.set_custom = MagicMock()
            meta_tor.set_directory = MagicMock(side_effect=RuntimeError("meta not ready"))

            client = rtorrent_client.TorrentClient()
            client.conn = MagicMock()
            client.conn.load_magnet.return_value = meta_tor
            with patch.object(mylar, "CONFIG", cfg, create=True):
                ok = client.load_torrent(f"magnet:?xt=urn:btih:{b32_hash}")
            self.assertTrue(ok)
            client.conn.load_magnet.assert_called_once_with(f"magnet:?xt=urn:btih:{b32_hash}", hex_hash, verify_load=False)
            meta_tor.start.assert_called_once()

            # test.py returns None instead of sys.exit(-1) on connect or lookup failure
            cfg.RTORRENT_HOST = "http://localhost/RPC2"
            cfg.RTORRENT_USERNAME = None
            cfg.RTORRENT_PASSWORD = None
            cfg.RTORRENT_AUTHENTICATION = "basic"
            cfg.RTORRENT_VERIFY = False
            cfg.RTORRENT_RPC_URL = None
            cfg.RTORRENT_CA_BUNDLE = None
            with (
                patch.object(mylar, "CONFIG", cfg, create=True),
                patch.object(rtorrent_runner.TorClient.TorrentClient, "connect", return_value=False),
            ):
                runner = rtorrent_runner.RTorrent()
                self.assertIsNone(runner.main(torrent_hash=hex_hash, check=True))

            with (
                patch.object(mylar, "CONFIG", cfg, create=True),
                patch.object(mylar, "USE_RTORRENT", True, create=True),
                patch.object(mylar, "USE_DELUGE", False, create=True),
                patch.object(rtorrent_runner.TorClient.TorrentClient, "connect", return_value=True),
                patch.object(rtorrent_runner.TorClient.TorrentClient, "find_torrent", return_value=None),
            ):
                tinfo = helpers.torrentinfo(torrent_hash=b32_hash)
            self.assertEqual(tinfo, {"snatch_status": "MONITOR ERROR"})

    def test_cmtagmylar_nooverwrite_already_tagged_succeeds(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            cache_dir = tmp_path / "cache"
            cache_dir.mkdir()
            src_cbz = tmp_path / "Deadpool 011 (2026).cbz"
            src_cbz.write_bytes(b"PK")

            cfg = _make_config(tmp_path)
            cfg.CACHE_DIR = str(cache_dir)
            cfg.CT_SETTINGSPATH = str(tmp_path / "ct")
            cfg.COMICVINE_API = "test_cv_key"
            cfg.COMICVINE_URL = "https://comicvine.gamespot.com/api"
            cfg.CT_NOTES_FORMAT = "yamly"
            cfg.ENABLE_META = True
            cfg.CBR2CBZ_ONLY = False
            cfg.CT_TAG_CR = True
            cfg.CT_TAG_CBL = False
            cfg.CT_CBZ_OVERWRITE = False
            cfg.CMTAG_VOLUME = False

            mock_proc = MagicMock()
            mock_proc.communicate.side_effect = [
                ("Archive is not a RAR archive\n", ""),
                ("Already has ComicRack tags. Not overwriting.\n", ""),
            ]

            with (
                patch.object(mylar, "CONFIG", cfg, create=True),
                patch.object(mylar, "CMTAGGER_PATH", str(tmp_path), create=True),
                patch.object(cmtagmylar.subprocess, "check_output", return_value=b"1.4.0 [ComicTagger]"),
                patch.object(cmtagmylar.subprocess, "Popen", return_value=mock_proc),
                patch.object(cmtagmylar, "sendnotify") as mock_notify,
                patch.object(cmtagmylar.logger, "warn") as mock_warn,
            ):
                out_path = cmtagmylar.run(str(tmp_path), filename=str(src_cbz), issueid="555")

            self.assertTrue(out_path.endswith("Deadpool 011 (2026).cbz"))
            self.assertTrue(Path(out_path).is_file())
            mock_notify.assert_not_called()
            warn_msgs = [str(c.args[0]) for c in mock_warn.call_args_list]
            self.assertFalse(any("UNKNOWN-ERROR-DURING-METATAGGING" in m for m in warn_msgs))
