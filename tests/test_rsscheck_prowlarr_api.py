import unittest
from types import SimpleNamespace
from unittest.mock import patch

import mylar
from mylar import config as mylar_config
from mylar import rsscheck


SAMPLE_RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/">
  <channel>
    <title>Prowlarr</title>
    <item>
      <title>Bludwire 001 (2026) (Digital).cbz</title>
      <link>http://127.0.0.1:11554/6/download?link=abc123</link>
      <pubDate>Tue, 23 Dec 2026 12:00:00 +0000</pubDate>
      <enclosure url="http://127.0.0.1:11554/6/download?link=abc123" length="31457280" type="application/x-nzb" />
    </item>
  </channel>
</rss>
"""


def _make_cfg(extra_newznabs):
    cfg = mylar_config.Config('./nothing')
    for key, (_, _, default_val) in mylar_config._CONFIG_DEFINITIONS.items():
        setattr(cfg, key, default_val)
    cfg.NEWZNAB = True
    cfg.EXPERIMENTAL = False
    cfg.ENABLE_AIRDCPP = False
    cfg.EXTRA_NEWZNABS = extra_newznabs
    return cfg


class TestRsscheckProwlarrApiRss(unittest.TestCase):
    def test_prowlarr_api_url_skips_api_rss_and_never_requests_api_api(self):
        cfg = _make_cfg([
            ('NZBgeek (Prowlarr)', 'http://127.0.0.1:11554/6/api', '0', 'testkey', '1#7030', '1'),
            ('altHUB (Prowlarr)', 'http://127.0.0.1:11554/8/api/', '0', 'testkey', '1#7030', '1'),
        ])
        calls = []
        stored = []

        def fake_get(url, params=None, verify=None, headers=None):
            calls.append((url, dict(params or {})))
            return SimpleNamespace(status_code=200, content=SAMPLE_RSS)

        with patch.object(mylar, 'CONFIG', cfg), \
             patch.object(mylar, 'USER_AGENT', 'Mylar3-Test', create=True), \
             patch.object(rsscheck.requests, 'get', side_effect=fake_get), \
             patch.object(rsscheck, 'rssdbupdate', side_effect=lambda data, cnt, kind: stored.append((data, cnt, kind))):
            rsscheck.nzbs()

        self.assertEqual([c[0] for c in calls], [
            'http://127.0.0.1:11554/6/api',
            'http://127.0.0.1:11554/8/api',
        ])
        for _, params in calls:
            self.assertEqual(params.get('t'), 'search')
            self.assertEqual(params.get('cat'), '7030')
            self.assertEqual(params.get('apikey'), 'testkey')
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0][1], 2)
        self.assertEqual(stored[0][2], 'usenet')

    def test_empty_http_200_rss_falls_back_to_api_search(self):
        cfg = _make_cfg([
            ('StandardHost', 'https://indexer.example', '1', 'testkey', '1#7030', '1'),
        ])
        calls = []
        stored = []

        def fake_get(url, params=None, verify=None, headers=None):
            calls.append((url, dict(params or {})))
            if url.endswith('/rss'):
                return SimpleNamespace(status_code=200, content=b'')
            return SimpleNamespace(status_code=200, content=SAMPLE_RSS)

        with patch.object(mylar, 'CONFIG', cfg), \
             patch.object(mylar, 'USER_AGENT', 'Mylar3-Test', create=True), \
             patch.object(rsscheck.requests, 'get', side_effect=fake_get), \
             patch.object(rsscheck, 'rssdbupdate', side_effect=lambda data, cnt, kind: stored.append((data, cnt, kind))):
            rsscheck.nzbs()

        self.assertEqual([c[0] for c in calls], [
            'https://indexer.example/rss',
            'https://indexer.example/api',
        ])
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0][1], 1)

    def test_nzbhydra_host_ending_with_api_does_not_double_append_api(self):
        cfg = _make_cfg([
            ('Hydra [nzbhydra]', 'http://127.0.0.1:5076/api', '0', 'testkey', '1#7030', '1'),
        ])
        calls = []

        def fake_get(url, params=None, verify=None, headers=None):
            calls.append((url, dict(params or {})))
            return SimpleNamespace(status_code=200, content=SAMPLE_RSS)

        with patch.object(mylar, 'CONFIG', cfg), \
             patch.object(mylar, 'USER_AGENT', 'Mylar3-Test', create=True), \
             patch.object(rsscheck.requests, 'get', side_effect=fake_get), \
             patch.object(rsscheck, 'rssdbupdate'):
            rsscheck.nzbs()

        self.assertEqual([c[0] for c in calls], ['http://127.0.0.1:5076/api'])
