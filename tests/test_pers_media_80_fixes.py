import queue
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import mylar
from mylar import Failed, PostProcessor, db
from mylar import config as mylar_config
from mylar.queues import nzb as nzb_queue


def _init_real_db(db_path: Path):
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
        CREATE TABLE readlist (
            IssueID TEXT, ComicName TEXT, Issue_Number TEXT, Status TEXT,
            DateAdded TEXT, Location TEXT, inCacheDir TEXT, SeriesYear TEXT,
            ComicID TEXT, StatusChange TEXT, IssueDate TEXT
        );
        CREATE TABLE nzblog (
            IssueID TEXT, NZBName TEXT, SARC TEXT, PROVIDER TEXT,
            ID TEXT, AltNZBName TEXT, OneOff TEXT
        );
        CREATE TABLE failed (
            ID TEXT, Status TEXT, ComicID TEXT, IssueID TEXT, Provider TEXT,
            ComicName TEXT, Issue_Number TEXT, NZBName TEXT, DateFailed TEXT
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
    cfg.FILE_OPTS = "move"
    cfg.FAILED_DOWNLOAD_HANDLING = True
    cfg.FAILED_AUTO = False
    cfg.CHECK_FOLDER = str(tmp_path / "check")
    cfg.MANUAL_PP_FOLDER = str(tmp_path / "manual_pp")
    cfg.CACHE_DIR = str(tmp_path / "cache")
    cfg.DDL_LOCATION = str(tmp_path / "ddl")
    cfg.IGNORE_SEARCH_WORDS = []
    cfg.ENABLE_EXTRA_SCRIPTS = False
    cfg.ENABLE_PRE_SCRIPTS = False
    cfg.POST_PROCESSING = True
    cfg.FOLDER_SCAN_LOG_VERBOSE = False
    cfg.DELETE_REMOVE_EMPTY_FOLDERS = True
    cfg.CREATE_FOLDERS = False
    cfg.FILE_PERMISSIONS_CHECK = False
    cfg.RENAME_FILES = False
    cfg.REPLACE_SPACES = False
    cfg.ZERO_LEVEL = False
    cfg.LOWERCASE_FILENAMES = False
    cfg.IMP_MOVE = False
    cfg.AUTO_TAG = False
    cfg.ENABLE_META = False
    cfg.CRC_CHECK = True
    cfg.ARCHIVE_CHECK = False
    cfg.DESTINATION_DIR = str(tmp_path / "library")
    return cfg


class TestPersMedia80Fixes(unittest.TestCase):
    def test_postprocessor_apicall_empty_manual_list_no_unbound_local(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            _init_real_db(tmp_path / "mylar.db")
            with patch.object(mylar, "DATA_DIR", str(tmp_path), create=True):
                myDB = db.DBConnection()
                myDB.action(
                    "INSERT INTO comics (ComicID, ComicName, ComicYear, ComicLocation, DynamicComicName) VALUES (?, ?, ?, ?, ?)",
                    ("100", "Ghost Rider", "2022", str(tmp_path / "library" / "Ghost Rider (2022)"), "ghostrider"),
                )
                myDB.action(
                    "INSERT INTO issues (IssueID, ComicID, ComicName, Issue_Number, IssueDate, ReleaseDate, Status, Int_IssueNumber) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("999017", "100", "Ghost Rider", "17", "2023-08-01", "2023-08-01", "Snatched", 17.0),
                )

                staging = tmp_path / "complete" / "Ghost.Rider.017.1991.Group"
                staging.mkdir(parents=True)
                (staging / "readme.txt").write_text("no comic archive", encoding="utf-8")

                ppqueue = queue.Queue()
                cfg = _make_config(tmp_path)
                with (
                    patch.object(mylar, "CONFIG", cfg, create=True),
                    patch.object(mylar, "APILOCK", False, create=True),
                ):
                    pp = PostProcessor.PostProcessor(
                        nzb_name="Ghost.Rider.017.1991.Group",
                        nzb_folder=str(staging),
                        issueid="999017",
                        queue=ppqueue,
                        comicid="100",
                        apicall=True,
                    )
                    pp.Process()

                result = ppqueue.get_nowait()
                self.assertEqual(result[0]["mode"], "fail")
                self.assertFalse(staging.exists())

    def test_failed_processor_matches_issueid_on_bracket_mismatch_and_explicit_fallback(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            _init_real_db(tmp_path / "mylar.db")
            with patch.object(mylar, "DATA_DIR", str(tmp_path), create=True):
                myDB = db.DBConnection()
                myDB.action(
                    "INSERT INTO comics (ComicID, ComicName, ComicYear, DynamicComicName) VALUES (?, ?, ?, ?)",
                    ("200", "The Lucky Devils", "2025", "theluckydevils"),
                )
                myDB.action(
                    "INSERT INTO issues (IssueID, ComicID, ComicName, Issue_Number, Status, Int_IssueNumber) VALUES (?, ?, ?, ?, ?, ?)",
                    ("888006", "200", "The Lucky Devils", "6", "Snatched", 6.0),
                )
                myDB.action(
                    "INSERT INTO nzblog (ID, PROVIDER, IssueID, NZBName, AltNZBName, SARC, OneOff) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("nzb-id-6", "NZBgeek (newznab)", "888006", "The.Lucky.Devils.006.[2025].[Digital].[Mephisto-Empire]", "", None, 0),
                )

                ppqueue = queue.Queue()
                cfg = _make_config(tmp_path)
                with patch.object(mylar, "CONFIG", cfg, create=True):
                    fp = Failed.FailedProcessor(
                        nzb_name="The Lucky Devils 006 (2025) (Digital) (Mephisto-Empire).cbr",
                        nzb_folder=str(tmp_path),
                        issueid="888006",
                        comicid="200",
                        queue=ppqueue,
                        prov="NZBgeek (newznab)",
                        id="nzb-id-6",
                    )
                    fp.Process()

                failed_rows = myDB.select("SELECT ID, Provider, Status, IssueID, NZBName FROM failed")
                self.assertEqual(len(failed_rows), 1)
                self.assertEqual(failed_rows[0]["ID"], "nzb-id-6")
                self.assertEqual(failed_rows[0]["IssueID"], "888006")
                issue_row = myDB.selectone("SELECT Status FROM issues WHERE IssueID=?", ["888006"]).fetchone()
                self.assertEqual(issue_row["Status"], "Failed")

                # Fallback when nzblog has no matching row at all, using explicit issueid/id/prov
                myDB.action("DELETE FROM nzblog")
                ppqueue2 = queue.Queue()
                with patch.object(mylar, "CONFIG", cfg, create=True):
                    fp2 = Failed.FailedProcessor(
                        nzb_name="Missing.From.Nzblog.001.cbr",
                        nzb_folder=str(tmp_path),
                        issueid="888006",
                        comicid="200",
                        queue=ppqueue2,
                        prov="NZBgeek (newznab)",
                        id="nzb-id-explicit",
                    )
                    fp2.Process()

                failed_rows2 = myDB.select("SELECT ID FROM failed WHERE ID=?", ["nzb-id-explicit"])
                self.assertEqual(len(failed_rows2), 1)

    def test_failed_processor_missing_issue_returns_stop(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            _init_real_db(tmp_path / "mylar.db")
            with patch.object(mylar, "DATA_DIR", str(tmp_path), create=True):
                ppqueue = queue.Queue()
                cfg = _make_config(tmp_path)
                with patch.object(mylar, "CONFIG", cfg, create=True):
                    fp = Failed.FailedProcessor(
                        nzb_name="Nonexistent.001.cbz",
                        nzb_folder=str(tmp_path),
                        issueid="404404",
                        comicid="999",
                        queue=ppqueue,
                        prov="NZBgeek (newznab)",
                        id="id-404",
                    )
                    fp.Process()
                res = ppqueue.get_nowait()
                self.assertEqual(res[0]["mode"], "stop")

    def test_handle_condition_failure_blacklists_snatched_and_preserves_downloaded(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            _init_real_db(tmp_path / "mylar.db")
            with patch.object(mylar, "DATA_DIR", str(tmp_path), create=True):
                myDB = db.DBConnection()
                myDB.action(
                    "INSERT INTO issues (IssueID, ComicID, ComicName, Issue_Number, Status) VALUES (?, ?, ?, ?, ?)",
                    ("777001", "300", "Anna Mercury 2", "1", "Snatched"),
                )
                myDB.action(
                    "INSERT INTO issues (IssueID, ComicID, ComicName, Issue_Number, Status) VALUES (?, ?, ?, ?, ?)",
                    ("777002", "300", "Anna Mercury 2", "2", "Downloaded"),
                )
                myDB.action(
                    "INSERT INTO nzblog (ID, PROVIDER, IssueID, NZBName, AltNZBName) VALUES (?, ?, ?, ?, ?)",
                    ("bad-rel-1", "NZBgeek (newznab)", "777001", "Anna.Mercury.2.001.2009", ""),
                )
                myDB.action(
                    "INSERT INTO nzblog (ID, PROVIDER, IssueID, NZBName, AltNZBName) VALUES (?, ?, ?, ?, ?)",
                    ("dl-rel-2", "NZBgeek (newznab)", "777002", "Anna.Mercury.2.002.2009", ""),
                )

                complete_root = tmp_path / "complete"
                subdir1 = complete_root / "Anna.Mercury.2.001.2009.3"
                subdir1.mkdir(parents=True)
                bad_file1 = subdir1 / "Anna Mercury 2 001 (2009).cbz"
                bad_file1.write_bytes(b"corrupt")

                subdir2 = complete_root / "Anna.Mercury.2.002.2009"
                subdir2.mkdir(parents=True)
                bad_file2 = subdir2 / "Anna Mercury 2 002 (2009).cbz"
                bad_file2.write_bytes(b"corrupt")

                cfg = _make_config(tmp_path)
                cfg.MANUAL_PP_FOLDER = str(complete_root)
                with (
                    patch.object(mylar, "CONFIG", cfg, create=True),
                    patch.object(mylar, "APILOCK", False, create=True),
                ):
                    pp = PostProcessor.PostProcessor("Manual Run", str(complete_root))
                    pp._handle_condition_failure(myDB, str(bad_file1))
                    pp._handle_condition_failure(myDB, str(bad_file2))

                self.assertFalse(subdir1.exists())
                self.assertFalse(subdir2.exists())
                self.assertTrue(complete_root.exists())

                st1 = myDB.selectone("SELECT Status FROM issues WHERE IssueID=?", ["777001"]).fetchone()
                st2 = myDB.selectone("SELECT Status FROM issues WHERE IssueID=?", ["777002"]).fetchone()
                self.assertEqual(st1["Status"], "Failed")
                self.assertEqual(st2["Status"], "Downloaded")

                frows = myDB.select("SELECT ID, NZBName FROM failed ORDER BY ID")
                self.assertEqual([r["ID"] for r in frows], ["bad-rel-1", "dl-rel-2"])

    def test_cdh_monitor_deletes_corrupt_subfolder_only(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            complete_root = tmp_path / "complete"
            job_dir = complete_root / "Broken.Release.001"
            job_dir.mkdir(parents=True)
            corrupt_cbz = job_dir / "broken.cbz"
            corrupt_cbz.write_bytes(b"corrupt")

            cfg = _make_config(tmp_path)
            cfg.CHECK_FOLDER = str(complete_root)
            cfg.SAB_DIRECTORY = None
            nzstat = {
                "status": True,
                "failed": False,
                "location": str(job_dir),
                "name": "broken.cbz",
                "issueid": "111",
                "comicid": "222",
                "apicall": True,
                "ddl": False,
                "download_info": None,
            }
            pp_q = queue.Queue()
            item = {"nzo_id": "SABnzbd_nzo_test"}
            with (
                patch.object(mylar, "CONFIG", cfg, create=True),
                patch.object(mylar, "USE_SABNZBD", True, create=True),
                patch.object(mylar, "PP_QUEUE", pp_q, create=True),
                patch.object(mylar.queues.nzb.helpers, "check_file_condition", return_value={"status": False, "quality": "CRC check failed"}),
            ):
                nzb_queue.cdh_monitor(None, item, nzstat)

            self.assertTrue(nzstat["failed"])
            self.assertFalse(job_dir.exists())
            self.assertTrue(complete_root.exists())
            queued_job = pp_q.get_nowait()
            self.assertTrue(queued_job["failed"])

            # Protected root must never be deleted even if nzstat['location'] equals CHECK_FOLDER
            nzstat_root = dict(nzstat)
            nzstat_root["failed"] = False
            nzstat_root["location"] = str(complete_root)
            with (
                patch.object(mylar, "CONFIG", cfg, create=True),
                patch.object(mylar, "USE_SABNZBD", True, create=True),
                patch.object(mylar, "PP_QUEUE", queue.Queue(), create=True),
                patch.object(mylar.queues.nzb.helpers, "check_file_condition", return_value={"status": False, "quality": "CRC check failed"}),
            ):
                nzb_queue.cdh_monitor(None, item, nzstat_root)

            self.assertTrue(complete_root.exists())


if __name__ == "__main__":
    unittest.main()
