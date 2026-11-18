import sys
from pathlib import Path
import unittest
from datetime import datetime, timezone, timedelta
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from archiver import uid_from_url, parse_created_at, candidates, image_extension, safe_name, iter_mblogs

class TestArchiver(unittest.TestCase):
    def test_user_url(self):
        self.assertEqual(uid_from_url('https://weibo.com/u/1848949921'), '1848949921')
        with self.assertRaises(ValueError):
            uid_from_url('https://example.com/u/1848949921')

    def test_timestamp(self):
        result = parse_created_at('Wed Oct 07 12:34:56 +0800 2026')
        self.assertEqual(result.strftime('%Y-%m-%d %H:%M:%S'), '2026-10-07 12:34:56')
        self.assertEqual(parse_created_at('2026-01-01 00:00:00').date().isoformat(), '2026-01-01')
        self.assertIsNone(parse_created_at('无法解析'))

    def test_quality_precedence(self):
        urls = candidates({'large': {'url': 'https://wx1.sinaimg.cn/large/example.jpg'},
                           'thumbnail': 'https://wx1.sinaimg.cn/thumbnail/example.jpg'})
        self.assertEqual(urls[0], ('https://wx1.sinaimg.cn/large/example.jpg', '查看大图候选'))
        self.assertIn(('https://wx1.sinaimg.cn/original/example.jpg', '其他画质候选'), urls)
        self.assertTrue(all('example.com' not in u for u, _ in urls))

    def test_mw2000_tries_large_before_display_image(self):
        display = 'https://wx4.sinaimg.cn/mw2000/sample.jpg'
        urls = candidates({'large': {'url': display}})
        self.assertEqual(urls[0], ('https://wx4.sinaimg.cn/large/sample.jpg', '查看大图候选'))
        self.assertIn((display, '高清'), urls)
        self.assertLess(urls.index(urls[0]), urls.index((display, '高清')))

    def test_explicit_original_has_priority_over_large(self):
        explicit = 'https://wx4.sinaimg.cn/original/sample.jpg'
        urls = candidates({'original': {'url': explicit}, 'large': {'url': 'https://wx4.sinaimg.cn/mw2000/sample.jpg'}})
        self.assertEqual(urls[0], (explicit, '其他画质候选'))

    def test_file_validation(self):
        self.assertEqual(image_extension(b'\xff\xd8\xff' + b'0' * 20, 'image/jpeg'), 'jpg')
        self.assertIsNone(image_extension(b'<html>Access denied</html>', 'image/jpeg'))

    def test_safe_name(self):
        self.assertNotIn('/', safe_name('明星/测试:*?'))

    def test_nested_cards(self):
        cards = [{'card_group': [{'mblog': {'id': '123'}}]}]
        self.assertEqual(list(iter_mblogs(cards))[0]['id'], '123')

if __name__ == '__main__':
    unittest.main()

class TestOfflineRun(unittest.TestCase):
    def test_archive_duplicate_and_resume_without_network(self):
        import tempfile
        import hashlib
        import unittest.mock as mock
        from archiver import run
        jpg = b'\xff\xd8\xff' + b'0' * 100
        post_template = {
            'created_at': 'Wed Oct 07 12:34:56 +0800 2026',
            'user': {'id': 1848949921, 'screen_name': '示例明星'},
            'pics': [{'pid': 'abc', 'large': {'url': 'https://wx1.sinaimg.cn/large/example.jpg'}}],
            'pic_num': 1, 'text': '<b>测试帖子</b>'
        }
        p1 = dict(post_template, id=123)
        p2 = dict(post_template, id=124)
        cfg = dict(user_url='https://weibo.com/u/1848949921',start_date='2026-01-01', end_date='2026-12-31',
                   only_original_posts=True,max_pages=1,max_image_mb=60,timeout_seconds=10,
                   output_dir='',page_delay_seconds=0,image_delay_seconds=0)
        def fake_download(_session, _url, base, _max_mb, _timeout):
            base.parent.mkdir(parents=True,exist_ok=True)
            temp = base.with_suffix('.part')
            temp.write_bytes(jpg)
            return temp, hashlib.sha256(jpg).hexdigest(), 'jpg', len(jpg)
        with tempfile.TemporaryDirectory() as t:
            cfg['output_dir'] = t
            with mock.patch('archiver.make_session', return_value=object()), \
                 mock.patch('archiver.get_page',return_value=[{'mblog':p1},{'mblog':p2}]), \
                 mock.patch('archiver.download_image',side_effect=fake_download), \
                 mock.patch('archiver.time.sleep'):
                first = run(cfg,'run')
                second = run(cfg,'run')
            self.assertEqual(first['counters']['downloaded'],1)
            self.assertEqual(first['counters']['duplicates'],1)
            self.assertEqual(second['counters']['skipped_existing'],2)
            root = Path(t)/'1848949921'
            self.assertEqual(len(list(root.rglob('*.jpg'))),1)
            self.assertTrue((root/'metadata.csv').exists())
            self.assertTrue((root/'archive.sqlite3').exists())
