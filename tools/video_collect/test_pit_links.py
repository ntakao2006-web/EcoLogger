"""「ピットの画面」の段（pit_links.py、SP-14-2）の試験。ブラウザーは開かない。"""
import unittest

import pit_links as pl

LOCAL = {'secret': 'ab' * 32, 'url': 'wss://relay.example/ws/audio/ncec'}


class PitLinksTest(unittest.TestCase):
    def test_addresses_come_from_the_relay_url(self):
        self.assertEqual(pl.url_of(LOCAL, 'map'), 'https://relay.example/live/map?room=ncec')
        self.assertEqual(pl.url_of(LOCAL, 'home'), 'https://relay.example/live/home?room=ncec')
        self.assertEqual(pl.url_of(LOCAL, 'tsukude'), 'https://relay.example/grafana/d/tsukude-live')
        with self.assertRaises(KeyError):
            pl.url_of(LOCAL, 'nowhere')

    def test_view_shows_the_host_but_not_the_secret_or_the_addresses(self):
        v = pl.view(LOCAL)
        self.assertEqual((v['ok'], v['host'], v['room']), (True, 'relay.example', 'ncec'))
        self.assertNotIn('ab' * 32, repr(v))
        self.assertNotIn('https://', repr(v))

    def test_without_the_relay_url_says_how_to_get_it(self):
        v = pl.view({})
        self.assertFalse(v['ok'])
        self.assertIn('合言葉の準備', v['error'])
        with self.assertRaises(ValueError):
            pl.open_page('map', local={}, opener=lambda u: None)

    def test_open_page_opens_the_browser(self):
        opened = []
        pl.open_page('laps', local=LOCAL, opener=opened.append)
        self.assertEqual(opened, ['https://relay.example/live/laps?room=ncec'])


if __name__ == '__main__':
    unittest.main()
