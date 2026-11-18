"""Extract ordered photo identifiers from a browser-saved normal detail page.

Uses an existing archived post for authoritative account, date and expected count.
No scripts are evaluated and no local companion resources are opened.
"""
from html.parser import HTMLParser
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import unquote, urlparse

import archiver


class DetailParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.articles = 0
        self.pictures = []
        self.author_ids = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'article':
            self.active = True
            self.articles += 1
        if not self.active:
            return
        if tag == 'img' and attrs.get('usercard'):
            self.author_ids.add(attrs['usercard'])
        classes = attrs.get('class', '').split()
        if tag == 'img' and (any(c.startswith('_focusImg_') for c in classes) or 'woo-picture-img' in classes):
            src = attrs.get('src', '')
            parsed = urlparse(src)
            pid = Path(unquote(parsed.path)).stem
            if not re.fullmatch(r'[A-Za-z0-9]{16,80}', pid):
                raise ValueError('图片标识无法可靠读取，请重新保存已加载完整的详情页')
            if parsed.scheme and not archiver.allowed_image_url(src):
                raise ValueError('正文图片来自非预期图片域名，已停止')
            self.pictures.append((pid, src))

    def handle_endtag(self, tag):
        if tag == 'article':
            self.active = False


def load_saved_detail(path, uid, account_dir):
    path = Path(path).resolve()
    if path.stat().st_size > 20 * 1024 * 1024:
        raise ValueError('网页文件超过 20 MB，暂不支持此文件')
    raw = path.read_bytes()
    text = raw.decode('utf-8-sig')
    origin = re.search(r'<!--\s*saved from url=\(\d+\)(https://(?:www\.)?weibo\.com/(\d+)/([A-Za-z0-9]+))\s*-->', text[:4096])
    if not origin or origin.group(2) != str(uid):
        raise ValueError('保存网页的来源不是当前账号的单条微博详情页')
    parser = DetailParser()
    parser.feed(text)
    if parser.articles != 1 or parser.author_ids != {str(uid)}:
        raise ValueError('需要只有一条正文、作者匹配的详情页；请勿保存账号主页或评论页')
    if account_dir is None:
        raise ValueError('网页补图需要先导入该微博所在的首页数据并归档，以核对时间和顺序')
    db_path = Path(account_dir) / 'archive.sqlite3'
    if not db_path.exists():
        raise ValueError('尚无该账号归档，请先导入首页 JSON 并运行一次')
    db = sqlite3.connect(db_path.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        found = []
        for (snapshot,) in db.execute('SELECT raw_json FROM posts WHERE uid=?', (str(uid),)):
            mb = json.loads(snapshot)
            if str(mb.get('bid')) == origin.group(3) or str(mb.get('id')) == origin.group(3):
                found.append(mb)
    finally:
        db.close()
    if len(found) != 1:
        raise ValueError('归档里没有这条微博的唯一记录，请先导入它所在的首页数据')
    mb = found[0]
    existing = archiver.extract_pics(mb)
    ids = [pid for pid, src in parser.pictures]
    expected = int(mb.get('pic_num') or len(existing))
    if len(ids) != expected:
        raise ValueError(f'网页识别到 {len(ids)} 张，而微博标注 {expected} 张；请完整加载后重新保存')
    old_ids = [str(p.get('pid') or p.get('pic_id') or '') for p in existing]
    if not old_ids or ids[:len(old_ids)] != old_ids:
        raise ValueError('网页图片顺序与已有归档不匹配，已停止以免误关联')
    by_id = {str(p.get('pid') or p.get('pic_id')): p for p in existing}
    # The saved page rewrites src to local filenames. Reconstruct a candidate
    # on the already observed Sina CDN host; actual downloads must validate it.
    observed = archiver.candidates(existing[0])
    if not observed:
        raise ValueError('缺少可核对的新浪图片服务器地址')
    host = urlparse(observed[0][0]).hostname
    mb['pics'] = [by_id[pid] if pid in by_id else {'pid': pid, 'large': {'url': f'https://{host}/large/{pid}.jpg'},
                                                 'resource_origin': 'candidate_from_browser_observed_photo_id'} for pid in ids]
    mb['pic_ids'] = ids
    evidence = dict(kind='user_saved_browser_detail_html', file=str(path), sha256=hashlib.sha256(raw).hexdigest(),
                    url=origin.group(1), expected=expected, pictures=len(ids),
                    note='图片顺序和标识来自正常浏览器保存的正文；日期来自已有帖子记录；新增 CDN 地址是候选，须实际下载验证。')
    mb['webpage_import'] = evidence
    return [{'mblog': mb}], evidence
