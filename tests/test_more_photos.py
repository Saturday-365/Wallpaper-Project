import json
from pathlib import Path
import tempfile
import unittest
import archiver
from desktop_app import browser_pages


class MorePhotosTests(unittest.TestCase):
    def test_numeric_picture_object_excludes_video_and_sorts_positions(self):
        mb = {'pics': {'2':{'pid':'c'}, '0':{'pid':'a'}, '1':{'pid':'b'}, '':{'type':'livephoto','videoSrc':'https://example.invalid'}}}
        self.assertEqual([p['pid'] for p in archiver.extract_pics(mb)], ['a','b','c'])

    def test_full_infos_preferred_over_truncated_preview(self):
        ids = [str(i) for i in range(15)]
        mb = {'pics':[{'pid':p} for p in ids[:9]], 'pic_ids':ids,
              'pic_infos':{p:{'large':{'url':f'https://wx1.sinaimg.cn/large/{p}.jpg'}} for p in ids}}
        self.assertEqual([p['pid'] for p in archiver.extract_pics(mb)], ids)

    def test_import_single_detail_response(self):
        post = {'id':'123','created_at':'2026-10-31 19:20:17','user':{'id':2106192855,'screen_name':'赵今麦angel'},'pics':[{'pid':str(i)} for i in range(15)],'pic_num':15}
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'detail.json'
            for body in (post, {'ok':1,'data':post}):
                path.write_text(json.dumps(body),encoding='utf-8')
                pages, _ = browser_pages([path], '2106192855')
                self.assertEqual(len(archiver.extract_pics(pages[0][0]['mblog'])),15)


if __name__ == '__main__':
    unittest.main()
