import os
import queue
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import mylar
from mylar import PostProcessor, db
from mylar import config as mylar_config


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
        CREATE TABLE storyarcs (
            StoryArcID TEXT, ComicName TEXT, IssueNumber TEXT, SeriesYear TEXT,
            IssueYear TEXT, StoryArc TEXT, TotalIssues TEXT, Status TEXT,
            IssueID TEXT, ComicID TEXT, DynamicComicName TEXT, IssueArcID TEXT,
            ReadingOrder INT, IssueDate TEXT, Location TEXT, IssuePublisher TEXT,
            Publisher TEXT, Volume TEXT, Type TEXT
        );
        CREATE TABLE weekly (
            SHIPDATE TEXT, PUBLISHER TEXT, ISSUE TEXT, COMIC TEXT, EXTRA TEXT,
            STATUS TEXT, ComicID TEXT, IssueID TEXT, CV_Last_Update TEXT,
            DynamicName TEXT, weeknumber TEXT, year TEXT, volume TEXT,
            seriesyear TEXT, annuallink TEXT, format TEXT, rowid INTEGER
        );
        CREATE TABLE nzblog (
            IssueID TEXT, NZBName TEXT, SARC TEXT, PROVIDER TEXT,
            ID TEXT, AltNZBName TEXT, OneOff TEXT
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
    cfg.CHECK_FOLDER = str(tmp_path / "check")
    cfg.MANUAL_PP_FOLDER = str(tmp_path / "manual_pp")
    cfg.CACHE_DIR = str(tmp_path / "cache")
    cfg.DDL_LOCATION = str(tmp_path / "ddl")
    cfg.IGNORE_SEARCH_WORDS = []
    cfg.ENABLE_EXTRA_SCRIPTS = False
    cfg.ENABLE_PRE_SCRIPTS = False
    cfg.POST_PROCESSING = True
    cfg.FOLDER_SCAN_LOG_VERBOSE = False
    cfg.DELETE_REMOVE_EMPTY_FOLDERS = False
    cfg.CREATE_FOLDERS = False
    cfg.FILE_PERMISSIONS_CHECK = False
    cfg.RENAME_FILES = False
    cfg.REPLACE_SPACES = False
    cfg.ZERO_LEVEL = False
    cfg.LOWERCASE_FILENAMES = False
    cfg.IMP_MOVE = False
    cfg.ANNUALS_ON = True
    cfg.IGNORE_COVERS = True
    cfg.SAB_TO_MYLAR = False
    cfg.ENABLE_TORRENTS = False
    cfg.COMIC_DIR = str(tmp_path / "library")
    return cfg


def _insert_comic(conn, comic_id, name, year, dynamic_name, dest_dir, published='June 2026 - Present', ctype='Print', total=5, latest='5', latest_int=5, latest_date='2026-10-01', alt='None'):
    conn.execute(
        """
        INSERT INTO comics (
            ComicID, ComicName, ComicYear, Status, Have, Total, ComicPublisher,
            ComicLocation, ComicPublished, LatestIssue, intLatestIssue, LatestDate,
            LastUpdated, AlternateSearch, UseFuzzy, ComicVersion, ForceContinuing,
            DynamicComicName, Type, Corrected_Type, AgeRating, cv_removed
        ) VALUES (?, ?, ?, 'Active', 0, ?, 'Image', ?, ?, ?, ?, ?, '2026-12-23 00:00:00', ?, '0', 'v1', 0, ?, ?, NULL, 'Teen', 0)
        """,
        (comic_id, name, year, total, str(dest_dir), published, latest, latest_int, latest_date, alt, dynamic_name, ctype),
    )


def _insert_issue(conn, issue_id, comic_id, comic_name, num, int_num, release_date, issue_date):
    conn.execute(
        """
        INSERT INTO issues (
            IssueID, ComicName, IssueName, Issue_Number, DateAdded, Status,
            ComicID, ReleaseDate, IssueDate, DigitalDate, Int_IssueNumber
        ) VALUES (?, ?, '', ?, '2026-12-20', 'Snatched', ?, ?, ?, '0000-00-00', ?)
        """,
        (issue_id, comic_name, num, comic_id, release_date, issue_date, int_num),
    )


def _write_dummy_cbz(path: Path, size_bytes: int):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'wb') as f:
        f.write(b'PK\x03\x04' + b'\x00' * max(size_bytes - 4, 0))


class TestPostProcessorDirectIssueMatching(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "mylar.db"
        _init_db(self.db_path)
        self.cfg = _make_config(self.root)
        self.orig_db = getattr(mylar, 'DB_FILE', None)
        self.orig_data_dir = getattr(mylar, 'DATA_DIR', None)
        self.orig_sys_encoding = getattr(mylar, 'SYS_ENCODING', None)
        mylar.DATA_DIR = str(self.root)
        mylar.DB_FILE = str(self.db_path)
        mylar.SYS_ENCODING = 'utf-8'
        mylar.CURRENT_YEAR = 2026
        mylar.CURRENT_WEEKNUMBER = 51
        mylar.USE_SABNZBD = 0
        mylar.USE_NZBGET = 0
        mylar.APILOCK = False

    def tearDown(self):
        mylar.DB_FILE = self.orig_db
        mylar.DATA_DIR = self.orig_data_dir
        mylar.SYS_ENCODING = self.orig_sys_encoding
        self.tmp.cleanup()

    def _run_direct_pp(self, nzb_folder: Path, filename: str, issueid: str, comicid: str):
        q = queue.Queue()
        mylar.APILOCK = False
        with patch.object(mylar, 'CONFIG', self.cfg), \
             patch.object(PostProcessor.helpers, 'check_file_condition', return_value={'status': True, 'quality': 'ok'}), \
             patch.object(PostProcessor.os.path, 'getctime', return_value=0), \
             patch.object(PostProcessor.os.path, 'getmtime', return_value=0), \
             patch.object(PostProcessor.updater, 'foundsearch'), \
             patch.object(PostProcessor.updater, 'forceRescan'):
            pp = PostProcessor.PostProcessor(
                nzb_name=filename,
                nzb_folder=str(nzb_folder),
                issueid=issueid,
                queue=q,
                comicid=comicid,
                apicall=True,
                ddl=False,
            )
            pp.Process()
        return q.get() if not q.empty() else None

    def test_bludwire_weekly_diacritic_and_non_present_published_imports(self):
        dest = self.root / "library" / "Bludwire"
        dest.mkdir(parents=True)
        stage = self.root / "sab" / "bludwire"
        fname = "Bludwire 001 (2026) (Digital).cbz"
        _write_dummy_cbz(stage / fname, 2 * 1024 * 1024)

        conn = sqlite3.connect(self.db_path)
        _insert_comic(conn, '173282', 'Bludwire', '2026', 'bludwire', dest, published='June 2026 - October 2026')
        _insert_issue(conn, '1173322', '173282', 'Bludwire', '1', 1000, '2026-06-17', '2026-06-01')
        conn.execute(
            "INSERT INTO weekly (COMIC, DynamicName, ISSUE, ComicID, weeknumber, year) VALUES ('Blüdwire', 'blüdwire', '5', '173282', '50', '2026')"
        )
        conn.commit()
        conn.close()

        self._run_direct_pp(stage, fname, '1173322', '173282')
        self.assertTrue((dest / fname).is_file())

    def test_captain_swing_40char_truncated_dynamicname_imports(self):
        dest = self.root / "library" / "CaptainSwing"
        dest.mkdir(parents=True)
        stage = self.root / "sab" / "cs"
        fname = "Captain Swing and the Electrical Pirates of Cindery Island 001 (2010).cbz"
        _write_dummy_cbz(stage / fname, 2 * 1024 * 1024)

        conn = sqlite3.connect(self.db_path)
        _insert_comic(
            conn, '31676', 'Captain Swing and the Electrical Pirates of Cindery Island', '2010',
            'captainswingelectricalpiratesofcinderyisl', dest, published='February 2010 - June 2010',
            total=4, latest='4', latest_int=4000, latest_date='2010-06-01',
        )
        _insert_issue(conn, '198506', '31676', 'Captain Swing and the Electrical Pirates of Cindery Island', '1', 1000, '2010-02-17', '2010-02-01')
        conn.commit()
        conn.close()

        self._run_direct_pp(stage, fname, '198506', '31676')
        self.assertTrue((dest / fname).is_file())

    def test_vampirella_darkstalkers_weekly_alias_imports(self):
        dest = self.root / "library" / "VampDark"
        dest.mkdir(parents=True)
        stage = self.root / "sab" / "vd"
        fname = "Vampirella X Darkstalkers 001 (2026).cbz"
        _write_dummy_cbz(stage / fname, 2 * 1024 * 1024)

        conn = sqlite3.connect(self.db_path)
        _insert_comic(conn, '178893', 'Vampirella X Darkstalkers', '2026', 'vampirellaxdarkstalkers', dest, published='December 2026 - Present', total=1, latest='1', latest_int=1000, latest_date='2026-12-16')
        _insert_issue(conn, '1203361', '178893', 'Vampirella X Darkstalkers', '1', 1000, '2026-12-16', '2026-12-01')
        conn.execute(
            "INSERT INTO weekly (COMIC, DynamicName, ISSUE, ComicID, weeknumber, year) VALUES ('Vampirella vs Darkstalkers Special', 'vampirellavsdarkstalkersspecial', '1', '178893', '51', '2026')"
        )
        conn.commit()
        conn.close()

        self._run_direct_pp(stage, fname, '1203361', '178893')
        self.assertTrue((dest / fname).is_file())

    def test_buffy_tales_oneshot_plus_minus_one_year_imports(self):
        dest = self.root / "library" / "BuffyTales"
        dest.mkdir(parents=True)
        stage = self.root / "sab" / "bt"
        fname = "Buffy the Vampire Slayer - Tales of the Slayers (2001).cbz"
        _write_dummy_cbz(stage / fname, 2 * 1024 * 1024)

        conn = sqlite3.connect(self.db_path)
        _insert_comic(conn, '28241', 'Buffy the Vampire Slayer: Tales of the Slayers', '2002', 'buffyvampireslayertalesofslayers', dest, published='October 2002', ctype='One-Shot', total=1, latest='1', latest_int=1000, latest_date='2002-10-01')
        _insert_issue(conn, '173707', '28241', 'Buffy the Vampire Slayer: Tales of the Slayers', '1', 1000, '0000-00-00', '2002-10-01')
        conn.commit()
        conn.close()

        self._run_direct_pp(stage, fname, '173707', '28241')
        self.assertTrue((dest / fname).is_file())

    def test_direct_fallback_rejects_stubs_cover_packs_and_wrong_year_screenplay(self):
        dest = self.root / "library" / "Rejects"
        dest.mkdir(parents=True)
        conn = sqlite3.connect(self.db_path)
        _insert_comic(conn, '100', 'Buffy the Vampire Slayer', '1998', 'buffyvampireslayer', dest, published='1998 - 2003')
        _insert_issue(conn, '45548', '100', 'Buffy the Vampire Slayer', '4', 4000, '1998-12-01', '1998-12-01')
        _insert_comic(conn, '41410', 'Daredevil', '2011', 'daredevil', dest, published='2011 - 2014')
        _insert_issue(conn, '280290', '41410', 'Daredevil', '1', 1000, '2011-07-20', '2011-07-01')
        _insert_comic(conn, '72500', 'Highlander', '2007', 'highlander', dest, published='2007 - 2008')
        _insert_issue(conn, '448276', '72500', 'Highlander', '1', 1000, '2007-01-01', '2007-01-01')
        conn.commit()
        conn.close()

        # 1. Undersized stub (794 KB < 1 MiB)
        buffy_stub = self.root / "sab" / "buffy4" / "Buffy the Vampire Slayer 004 (1998).cbz"
        _write_dummy_cbz(buffy_stub, 793917)
        # 2. Small cover pack (1.32 MB < 5 MiB)
        dd_covers = self.root / "sab" / "dd1" / "Daredevil 001 (2011) (6.covers).cbz"
        _write_dummy_cbz(dd_covers, 1321943)
        # 3. Wrong-decade screenplay (2026 vs 2007)
        hl_2026 = self.root / "sab" / "hl1" / "Highlander 001 [2026].cbz"
        _write_dummy_cbz(hl_2026, 2 * 1024 * 1024)

        myDB = db.DBConnection()
        with patch.object(mylar, 'CONFIG', self.cfg):
            mylar.APILOCK = False
            pp_buffy = PostProcessor.PostProcessor('buffy', str(buffy_stub.parent), issueid='45548', comicid='100', apicall=True)
            ml = []
            pp_buffy._direct_issue_fallback(myDB, '[PP]', [({'series_name': 'Buffy the Vampire Slayer', 'issue_number': '4', 'issue_year': '1998'}, str(buffy_stub))], ml)
            self.assertEqual(ml, [])

            mylar.APILOCK = False
            pp_dd = PostProcessor.PostProcessor('dd', str(dd_covers.parent), issueid='280290', comicid='41410', apicall=True)
            ml = []
            pp_dd._direct_issue_fallback(myDB, '[PP]', [({'series_name': 'Daredevil', 'issue_number': '1', 'issue_year': '2011'}, str(dd_covers))], ml)
            self.assertEqual(ml, [])

            mylar.APILOCK = False
            pp_hl = PostProcessor.PostProcessor('hl', str(hl_2026.parent), issueid='448276', comicid='72500', apicall=True)
            ml = []
            pp_hl._direct_issue_fallback(myDB, '[PP]', [({'series_name': 'Highlander', 'issue_number': '1', 'issue_year': '2026'}, str(hl_2026))], ml)
            self.assertEqual(ml, [])

            # Positive fallback check: valid >= 1 MiB Daredevil #1 succeeds
            dd_good = self.root / "sab" / "dd1_good" / "Daredevil 001 (2011) (Digital).cbz"
            _write_dummy_cbz(dd_good, 2 * 1024 * 1024)
            ml = []
            pp_dd._direct_issue_fallback(myDB, '[PP]', [({'series_name': 'Daredevil', 'issue_number': '1', 'issue_year': '2011'}, str(dd_good))], ml)
            self.assertEqual(len(ml), 1)
            self.assertTrue(ml[0]['ForcedMatch'])
            self.assertEqual(ml[0]['IssueID'], '280290')
