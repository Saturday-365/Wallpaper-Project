import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import archiver
from webpage_import import load_saved_detail


class WebpageImportTests(unittest.TestCase):
    def test_full_page_order_is_verified_and_only_article_photos_included(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            account = root/'2106192855'
            account.mkdir()
            pids = ['a'*20+str(i) for i in range(3)]
            mb = {'id':'123','bid':'Abcd123','user':{'id':2106192855,'screen_name':'测试'},
                  'created_at':'2026-10-31 19:20:17','pic_num':3,
                  'pics':[{'pid':p,'large':{'url':f'https://wx1.sinaimg.cn/mw2000/{p}.jpg'}} for p in pids[:2]]}
            db = archiver.open_db(account)
            archiver.record_post(db, '2106192855', mb, archiver.parse_created_at(mb['created_at']), '测试')
            page = root/'detail.html'
            def html(ids):
                return ('<!-- saved from url=(0038)https://weibo.com/2106192855/Abcd123 -->'
                        '<article><img usercard="2106192855" class="woo-avatar-img" src="avatar.jpg">'
                        + ''.join(f'<img class="woo-picture-img" src="./detail_files/{p}.jpg">' for p in ids)
                        + '</article><img class="woo-picture-img" src="comment-photo.jpg">')
            try:
                page.write_text(html(pids),encoding='utf-8')
                cards,evidence = load_saved_detail(page, '2106192855', account)
                full = cards[0]['mblog']
                self.assertEqual([p['pid'] for p in full['pics']],pids)
                self.assertEqual(evidence['pictures'],3)
                self.assertEqual(full['created_at'],mb['created_at'])
                with self.assertRaises(ValueError):
                    load_saved_detail(page, '1848949921', account)
                archiver.record_post(db,'2106192855',full,archiver.parse_created_at(mb['created_at']),'测试')
                reused=archiver.reuse_complete_media(db,'2106192855',mb)
                self.assertEqual(len(archiver.extract_pics(reused)),3)
                for invalid in (pids[:2], [pids[1],pids[0],pids[2]]):
                    page.write_text(html(invalid),encoding='utf-8')
                    with self.assertRaises(ValueError):
                        load_saved_detail(page,'2106192855',account)
            finally:
                db.close()


if __name__ == '__main__':
    unittest.main()
