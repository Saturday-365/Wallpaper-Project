import contextlib
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
import archiver
from desktop_app import browser_pages


class DesktopEngineTests(unittest.TestCase):
    def test_upgrade_preserves_old_file_and_rejects_smaller_candidate(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / '1848949921'
            root.mkdir()
            old_path = root / 'old.jpg'
            Image.new('RGB', (20, 20), 'red').save(old_path)
            old_bytes = old_path.read_bytes()
            post = dict(id='123', created_at='2026-10-05 12:00:00', user={'id':1848949921, 'screen_name':'姜珮瑶'},
                        pics=[{'large':{'url':'https://wx1.sinaimg.cn/mw2000/test.jpg'}}], pic_num=1)
            dt = archiver.parse_created_at(post['created_at'])
            cfg = dict(user_url='1848949921', start_date='2026-01-01', end_date='2026-12-31', output_dir=folder,
                       max_pages=1, timeout_seconds=1, max_image_mb=60, image_delay_seconds=0, page_delay_seconds=0,
                       upgrade_existing=True, fetch_details=False)
            with contextlib.closing(archiver.open_db(root)) as db:
                archiver.record_image(db, '1848949921', '123', 1, '', dt, '姜珮瑶', '高清', 'old.jpg', hashlib.sha256(old_bytes).hexdigest(), '', 'ok')
            def download(size):
                def impl(session, url, base, max_mb, timeout):
                    base.parent.mkdir(parents=True, exist_ok=True)
                    temp = base.with_suffix('.part')
                    Image.new('RGB', size, 'blue').save(temp, format='JPEG')
                    data = temp.read_bytes()
                    return temp, hashlib.sha256(data).hexdigest(), 'jpg', len(data)
                return impl
            with patch('archiver.get_page', return_value=[{'mblog': post}]), patch('archiver.time.sleep'), contextlib.redirect_stdout(io.StringIO()):
                with patch('archiver.download_image', side_effect=download((10,10))):
                    smaller = archiver.run(cfg, 'run')
                self.assertEqual(smaller['counters']['not_improved'], 1)
                with contextlib.closing(sqlite3.connect(root/'archive.sqlite3')) as db:
                    self.assertEqual(db.execute('select file_path from images').fetchone()[0], 'old.jpg')
                with patch('archiver.download_image', side_effect=archiver.WeiboError('unavailable')):
                    failed = archiver.run(cfg, 'run')
                self.assertEqual(failed['counters']['failed'], 1)
                with contextlib.closing(sqlite3.connect(root/'archive.sqlite3')) as db:
                    self.assertEqual(db.execute('select status from images').fetchone()[0], 'ok')
                with patch('archiver.download_image', side_effect=download((40,40))):
                    upgraded = archiver.run(cfg, 'run')
                self.assertEqual(upgraded['counters']['upgraded'], 1)
                with patch('archiver.download_image', side_effect=AssertionError('repeat download')):
                    repeat = archiver.run(cfg, 'run')
                self.assertEqual(repeat['counters']['skipped_existing'], 1)
            self.assertEqual(old_path.read_bytes(), old_bytes)

    def test_stop_prevents_network_and_exports_report(self):
        with tempfile.TemporaryDirectory() as folder:
            cfg = dict(user_url='1848949921', start_date='2026-01-01', end_date='2026-12-31', output_dir=folder,
                       max_pages=2, timeout_seconds=1, should_stop=lambda: True)
            with patch('archiver.get_page', side_effect=AssertionError('network after stop')), contextlib.redirect_stdout(io.StringIO()):
                result = archiver.run(cfg, 'run')
            self.assertTrue(result['stop_reason'].startswith('用户已停止'))
            self.assertTrue((Path(folder)/'1848949921'/'last_run_report.json').exists())

    def test_import_rejects_wrong_account_and_duplicate_pages(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)/'page.json'
            p.write_text(json.dumps({'ok':1,'data':{'cards':[{'mblog':{
                'id':'123','created_at':'2026-10-05 12:00:00','user':{'id':1848949921,'screen_name':'姜珮瑶'}}}]}}),encoding='utf-8')
            self.assertEqual(len(browser_pages([p],'1848949921')[0]),1)
            with self.assertRaises(ValueError):
                browser_pages([p], '12345678')
            with self.assertRaises(ValueError):
                browser_pages([p,p], '1848949921')


if __name__ == '__main__':
    unittest.main()
