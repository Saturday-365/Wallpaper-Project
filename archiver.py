#!/usr/bin/env python3
"""微博公开图片归档 MVP：不使用未授权接口，不绕过登录/验证码/限流。"""
from __future__ import annotations

import argparse
import csv
from datetime import date, datetime, timedelta, timezone
import hashlib
import html
import json
import os
from pathlib import Path
import random
import re
import sqlite3
import sys
import time
from urllib.parse import urlparse, urlunparse

try:
    import requests
except ImportError:
    sys.exit("缺少 requests：请先运行 python -m pip install -r requirements.txt")

CST = timezone(timedelta(hours=8))
API = "https://m.weibo.cn/api/container/getIndex"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"
IMAGE_FIELDS = ("original", "largest", "large", "bmiddle", "url", "thumbnail")
LARGE_VIEW_GRADE = "查看大图候选"
ALTERNATE_GRADE = "其他画质候选"
LARGE_VIEW_GRADES = {LARGE_VIEW_GRADE, ALTERNATE_GRADE}
LEGACY_GRADES = {"大图候选": LARGE_VIEW_GRADE, "原图候选": ALTERNATE_GRADE}
DB_DDL = """
CREATE TABLE IF NOT EXISTS posts (
  uid TEXT NOT NULL, post_id TEXT NOT NULL, published_at TEXT NOT NULL,
  nickname TEXT NOT NULL, text TEXT, post_url TEXT, raw_json TEXT,
  PRIMARY KEY(uid, post_id)
);
CREATE TABLE IF NOT EXISTS images (
  uid TEXT NOT NULL, post_id TEXT NOT NULL, position INTEGER NOT NULL,
  image_id TEXT, published_at TEXT NOT NULL, nickname TEXT NOT NULL,
  grade TEXT, is_verified_upload_original INTEGER DEFAULT NULL,
  file_path TEXT, sha256 TEXT, source_url TEXT, status TEXT NOT NULL,
  error TEXT, updated_at TEXT NOT NULL,
  PRIMARY KEY(uid, post_id, position)
);
CREATE INDEX IF NOT EXISTS idx_images_sha ON images(sha256);
"""


def uid_from_url(s: str) -> str:
    s = str(s).strip()
    if re.fullmatch(r"\d{5,20}", s):
        return s
    p = urlparse(s)
    if p.scheme != "https" or p.hostname not in {"weibo.com", "www.weibo.com", "m.weibo.cn"}:
        raise ValueError("只接受微博 HTTPS 主页链接或数字 UID")
    m = re.fullmatch(r"/u/(\d{5,20})/?", p.path)
    if not m:
        raise ValueError("请提供形如 https://weibo.com/u/1848949921 的主页链接")
    return m.group(1)


def parse_created_at(value: str, now: datetime | None = None) -> datetime | None:
    """优先解析 API 绝对日期；无法可靠解析的日期不猜测。"""
    if not value:
        return None
    s = value.strip()
    now = (now or datetime.now(CST)).astimezone(CST)
    if s == "刚刚":
        return now
    relative = re.fullmatch(r"(\d+)\s*(分钟|小时)前", s)
    if relative:
        n = int(relative.group(1))
        return now - (timedelta(minutes=n) if relative.group(2) == "分钟" else timedelta(hours=n))
    for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y/%m/%d %H:%M:%S"):
        try:
            d = datetime.strptime(s, fmt)
            return d.replace(tzinfo=CST) if d.tzinfo is None else d.astimezone(CST)
        except ValueError:
            pass
    for pat, offset in ((r"今天\s*(\d{1,2}:\d{2})", 0), (r"昨天\s*(\d{1,2}:\d{2})", 1)):
        m = re.fullmatch(pat, s)
        if m:
            h, minute = map(int, m.group(1).split(":"))
            return (now - timedelta(days=offset)).replace(hour=h, minute=minute, second=0, microsecond=0)
    m = re.fullmatch(r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日\s*(\d{1,2}):(\d{2})", s)
    if m:
        y = int(m.group(1) or now.year)
        try:
            d = datetime(y, int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)), tzinfo=CST)
            if not m.group(1) and d > now + timedelta(days=1):
                d = d.replace(year=y - 1)
            return d
        except ValueError:
            return None
    return None


def safe_name(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name or "未知昵称")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return (cleaned or "未知昵称")[:45]


def as_url(value) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for k in ("url", "src", "pic"):
            if isinstance(value.get(k), str):
                return value[k]
    return None


def allowed_image_url(url: str) -> bool:
    p = urlparse(url)
    host = (p.hostname or "").lower()
    return p.scheme == "https" and (host == "sinaimg.cn" or host.endswith(".sinaimg.cn"))


def change_size_segment(url: str, new_size: str) -> str | None:
    p = urlparse(url)
    pieces = p.path.split("/")
    if len(pieces) < 3 or pieces[1] not in {"large", "bmiddle", "mw690", "mw1024", "mw2000", "orj360", "thumbnail", "small", "original"}:
        return None
    pieces[1] = new_size
    return urlunparse(p._replace(path="/".join(pieces)))


def candidates(pic: dict) -> list[tuple[str, str]]:
    """收集微博点击查看大图后的图片候选及备用资源。"""
    results: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(url: str | None, grade: str):
        if url and url.startswith("http://"):
            url = "https://" + url[len("http://"):]
        if url and allowed_image_url(url) and url not in seen:
            seen.add(url)
            results.append((url, grade))

    explicit = as_url(pic.get("original")) or as_url(pic.get("original_url"))
    add(explicit, ALTERNATE_GRADE)
    large = as_url(pic.get("large")) or as_url(pic.get("largest")) or as_url(pic.get("url"))
    if large:
        # 曾核验一份 /large/ 资源与浏览器「查看大图」保存的文件一致。
        add(change_size_segment(large, "large"), LARGE_VIEW_GRADE)
        add(change_size_segment(large, "original"), ALTERNATE_GRADE)
    for k in ("largest", "large", "bmiddle", "url", "thumbnail"):
        val = as_url(pic.get(k))
        if val:
            p = urlparse(val)
            quality = "高清" if p.path.split("/")[1:2] in (["large"], ["mw1024"], ["bmiddle"], ["mw690"]) or k in ("large", "largest", "bmiddle") else "普通"
            add(val, quality)
    return results


def image_extension(head: bytes, content_type: str) -> str | None:
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if len(head) >= 12 and head[4:8] == b"ftyp" and head[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"hevc", b"hevx"):
        return "heic"
    if head.startswith(b"BM"):
        return "bmp"
    return None  # 不接受 HTML/JSON 假冒图片，即使 HTTP 200


def iter_mblogs(cards):
    for card in cards if isinstance(cards, list) else []:
        if not isinstance(card, dict):
            continue
        mb = card.get("mblog")
        if isinstance(mb, dict):
            yield mb
        for group_key in ("card_group", "cards"):
            if isinstance(card.get(group_key), list):
                yield from iter_mblogs(card[group_key])


def clean_text(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s or ""))


def open_db(account_dir: Path):
    conn = sqlite3.connect(account_dir / "archive.sqlite3")
    conn.executescript(DB_DDL)
    return conn


def record_post(conn, uid, mb, dt, nickname):
    post_id = str(mb["id"])
    conn.execute(
        "INSERT INTO posts VALUES(?,?,?,?,?,?,?) ON CONFLICT(uid,post_id) DO UPDATE SET published_at=excluded.published_at, nickname=excluded.nickname, text=excluded.text, raw_json=excluded.raw_json",
        (uid, post_id, dt.isoformat(), nickname, clean_text(mb.get("text", "")),
         f"https://m.weibo.cn/detail/{post_id}", json.dumps(mb, ensure_ascii=False)),
    )
    conn.commit()


def record_image(conn, uid, post_id, i, image_id, dt, nickname, grade, relpath, sha, url, status, error=""):
    conn.execute("""
    INSERT INTO images(uid, post_id, position, image_id, published_at, nickname, grade,
      is_verified_upload_original, file_path, sha256, source_url, status, error, updated_at)
    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    ON CONFLICT(uid, post_id, position) DO UPDATE SET
      image_id=excluded.image_id, published_at=excluded.published_at, nickname=excluded.nickname,
      grade=excluded.grade, file_path=excluded.file_path, sha256=excluded.sha256,
      source_url=excluded.source_url, status=excluded.status, error=excluded.error, updated_at=excluded.updated_at
    """, (uid, post_id, i, image_id, dt.isoformat(), nickname, grade, None,
          relpath, sha, url, status, error, datetime.now(CST).isoformat()))
    conn.commit()


def export_csv(conn, account_dir: Path):
    rows = conn.execute("""
    SELECT uid, post_id, position, image_id, published_at, nickname, grade,
      file_path, sha256, source_url, status, error
    FROM images ORDER BY published_at, post_id, position
    """).fetchall()
    with (account_dir / "metadata.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["账号UID", "微博ID", "图片序号", "图片ID", "发布时间_北京时间", "账号名称",
                         "平台图片质量分类", "本地路径", "SHA256", "图片资源URL", "下载状态", "错误"])
        for *metadata, grade, file_path, sha, url, status, error in rows:
            writer.writerow([*metadata, LEGACY_GRADES.get(grade, grade), file_path, sha, url, status, error])
    with (account_dir / "posts.jsonl").open("w", encoding="utf-8") as f:
        for (raw,) in conn.execute("SELECT raw_json FROM posts ORDER BY published_at,post_id"):
            f.write(raw + "\n")


class WeiboError(RuntimeError):
    pass


class RateLimitError(WeiboError):
    pass


class StopRequested(WeiboError):
    pass


def check_stop(cfg):
    if cfg.get("should_stop", lambda: False)():
        raise StopRequested("用户已停止；已完成的图片和记录已保留")


def make_session(uid: str):
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Referer": f"https://m.weibo.cn/u/{uid}", "Accept": "application/json,text/plain,*/*"})
    return s


def api_auth_headers() -> dict:
    # 仅向微博 API 发送 Cookie，绝不自动附带到图片 CDN 请求。
    cookie = os.environ.get("WEIBO_COOKIE", "").strip()
    return {"Cookie": cookie} if cookie else {}


def get_page(s, uid: str, page: int, timeout: int):
    try:
        r = s.get(API, params={"type": "uid", "value": uid, "containerid": f"107603{uid}", "page": page},
                  timeout=timeout, headers=api_auth_headers())
        if r.status_code in (401, 403, 429):
            raise WeiboError(f"访问受限（HTTP {r.status_code}）。停止任务，请在浏览器检查登录状态，不继续高频重试")
        r.raise_for_status()
        obj = r.json()
    except (requests.RequestException, ValueError) as e:
        raise WeiboError(f"读取第 {page} 页失败：{e}") from e
    if obj.get("ok") != 1:
        raise WeiboError(f"第 {page} 页返回非成功状态：ok={obj.get('ok')}。可能需要登录、限制访问或页面结构改变")
    data = obj.get("data") or {}
    if not isinstance(data, dict):
        raise WeiboError(f"第 {page} 页的返回结构异常，已停止以避免错误归档")
    return data.get("cards", [])


def get_detail(s, post_id: str, timeout: int) -> dict | None:
    """只在时间线图片数据缺失时尝试公开详情接口；失败不当成无图。"""
    try:
        r = s.get(
            "https://m.weibo.cn/statuses/show",
            params={"id": post_id}, timeout=timeout,
            headers={**api_auth_headers(), "MWeibo-Pwa": "1", "X-Requested-With": "XMLHttpRequest"},
        )
        if r.status_code in (401, 403, 429):
            return None
        r.raise_for_status()
        body = r.json()
        if isinstance(body, dict):
            data = body.get("data")
            return data if isinstance(data, dict) else (body if "pics" in body or "pic_infos" in body else None)
    except (requests.RequestException, ValueError):
        pass
    return None


def extract_pics(mb: dict) -> list[dict]:
    """支持 pics 数组，以及带顺序 pic_ids + pic_infos 的返回结构。"""
    pics = mb.get("pics")
    result_pics = []
    if isinstance(pics, list):
        result_pics = [p for p in pics if isinstance(p, dict) and (p.get("pid") or p.get("pic_id") or any(k in p for k in IMAGE_FIELDS))]
    elif isinstance(pics, dict):
        # Mobile responses sometimes serialize the array as numeric object keys
        # alongside a non-image Live Photo entry under the empty key.
        keys = sorted((k for k in pics if str(k).isdigit()), key=lambda k: int(k))
        result_pics = [pics[k] for k in keys if isinstance(pics[k], dict) and (pics[k].get("pid") or pics[k].get("pic_id") or any(f in pics[k] for f in IMAGE_FIELDS))]
    infos = mb.get("pic_infos")
    ids = mb.get("pic_ids")
    if isinstance(infos, dict) and infos:
        ordered = list(ids) if isinstance(ids, list) and ids else list(infos)
        ordered += [pid for pid in infos if str(pid) not in {str(i) for i in ordered}]
        result = []
        for pid in ordered:
            pic = infos.get(str(pid))
            if isinstance(pic, dict):
                p = dict(pic)
                p.setdefault("pid", str(pid))
                result.append(p)
        if len(result) > len(result_pics):
            return result
    return result_pics


def reuse_complete_media(conn, uid, mb):
    """Do not discard a validated full list when reimporting a shorter preview."""
    row = conn.execute("SELECT raw_json FROM posts WHERE uid=? AND post_id=?", (uid, str(mb["id"]))).fetchone()
    if not row:
        return mb
    previous = json.loads(row[0])
    old, incoming = extract_pics(previous), extract_pics(mb)
    def ids(pics):
        return [str(p.get("pid") or p.get("pic_id") or "") for p in pics]
    if (previous.get("webpage_import") and len(old) > len(incoming) and incoming
            and all(ids(incoming)) and ids(old)[:len(incoming)] == ids(incoming)):
        mb = dict(mb, pics=old, pic_ids=ids(old), webpage_import=previous["webpage_import"])
    return mb


def download_image(s, url: str, dest_base: Path, max_mb: int, timeout: int):
    """用临时文件落盘，避免部分下载被误认为有效；校验文件头。"""
    temp = dest_base.with_suffix(".part")
    sha = hashlib.sha256()
    total = 0
    first = b""
    try:
        with s.get(url, timeout=timeout, stream=True, headers={"Accept": "image/avif,image/webp,image/*,*/*"}) as resp:
            if resp.status_code == 429:
                raise RateLimitError("图片服务 HTTP 429 限流，任务已停止")
            if resp.status_code in (401, 403, 432):
                raise RateLimitError(f"图片资源受限 HTTP {resp.status_code}，任务已停止")
            resp.raise_for_status()
            if not allowed_image_url(resp.url):
                raise WeiboError("图片跳转到了非新浪图片 CDN 地址，已拒绝")
            if int(resp.headers.get("Content-Length", "0")) > max_mb * 1024 * 1024:
                raise WeiboError("图片超过设定的单张大小限制")
            dest_base.parent.mkdir(parents=True, exist_ok=True)
            with temp.open("wb") as out:
                for block in resp.iter_content(chunk_size=65536):
                    if not block:
                        continue
                    if not first:
                        first = block[:32]
                    total += len(block)
                    if total > max_mb * 1024 * 1024:
                        raise WeiboError("图片传输超出大小限制")
                    sha.update(block)
                    out.write(block)
            ext = image_extension(first, resp.headers.get("Content-Type", ""))
            if ext is None or total < 16:
                raise WeiboError("资源不是可识别图片，可能是登录页面或响应异常")
            return temp, sha.hexdigest(), ext, total
    except (requests.RequestException, OSError) as e:
        raise WeiboError(str(e)) from e
    finally:
        if temp.exists() and (total == 0 or image_extension(first, "") is None):
            temp.unlink(missing_ok=True)


def download_post_images(s, conn, account_dir, uid, mb, dt, nickname, cfg, counters):
    check_stop(cfg)
    post_id = str(mb["id"])
    pics = extract_pics(mb)
    expected = int(mb.get("pic_num") or len(mb.get("pic_ids") or []) or len(pics))
    if expected > len(pics) and cfg.get("fetch_details", True):
        detail = get_detail(s, post_id, int(cfg["timeout_seconds"]))
        if detail:
            more = extract_pics(detail)
            if len(more) > len(pics):
                pics = more
    if expected > len(pics):
        counters["media_missing"] += expected - len(pics)
        counters.setdefault("missing_posts", []).append({"post_id": post_id, "expected": expected, "available": len(pics), "missing": expected - len(pics), "detail_url": f"https://m.weibo.cn/detail/{post_id}", "detail_data_url": f"https://m.weibo.cn/statuses/show?id={post_id}"})
        print(f"  [!] 微博 {post_id} 声称有 {expected} 张图片，只解析到 {len(pics)} 张；已在报告计入缺失")
    if not pics:
        return
    for position, pic in enumerate(pics, 1):
        check_stop(cfg)
        if not isinstance(pic, dict):
            counters["media_missing"] += 1
            continue
        image_id = str(pic.get("pid") or pic.get("pic_id") or "")
        old = conn.execute("SELECT file_path,status,grade,image_id FROM images WHERE uid=? AND post_id=? AND position=?",
                           (uid, post_id, position)).fetchone()
        existing = bool(old and old[1] in ("ok", "duplicate") and old[0] and (account_dir / old[0]).is_file())
        if existing and old[3] and image_id and old[3] != image_id:
            raise WeiboError(f"微博 {post_id} 第 {position} 张图片 ID 与已有记录不同，已停止以免错误关联；请核对详情图片顺序")
        upgrading = (existing and cfg.get("upgrade_existing", False)
                     and LEGACY_GRADES.get(old[2], old[2]) not in LARGE_VIEW_GRADES)
        if existing and not upgrading:
            counters["skipped_existing"] += 1
            continue
        opts = candidates(pic)
        if upgrading:
            opts = [(url, grade) for url, grade in opts if grade in LARGE_VIEW_GRADES]
        if not opts:
            if not existing:
                record_image(conn, uid, post_id, position, image_id, dt, nickname, "", "", "", "", "error", "未发现可信的新浪图片地址")
            counters["failed"] += 1
            continue
        attempted = []
        downloaded = False
        for url, grade in opts:
            check_stop(cfg)
            stem = f"{safe_name(nickname)}_{dt:%Y%m%d_%H%M%S}_{post_id}_{position:02d}_{grade}"
            base = account_dir / "images" / f"{dt:%Y}" / f"{dt:%m}" / stem
            try:
                temp, digest, ext, size = download_image(s, url, base, int(cfg["max_image_mb"]), int(cfg["timeout_seconds"]))
                if upgrading:
                    from PIL import Image
                    with Image.open(temp) as image:
                        new_size = image.size
                        image.verify()
                    with Image.open(account_dir / old[0]) as image:
                        old_size = image.size
                    if new_size[0] * new_size[1] <= old_size[0] * old_size[1]:
                        temp.unlink(missing_ok=True)
                        counters["not_improved"] += 1
                        print(f"  [保留] {position:02d} 大图未增加像素，保留已有文件")
                        downloaded = True
                        break
                dup = conn.execute("SELECT file_path FROM images WHERE sha256=? AND status IN ('ok','duplicate') LIMIT 1", (digest,)).fetchone()
                if dup and dup[0] and (account_dir / dup[0]).is_file():
                    temp.unlink(missing_ok=True)
                    relpath = dup[0]
                    status = "duplicate"
                    counters["duplicates"] += 1
                else:
                    dest = base.with_suffix("." + ext)
                    temp.replace(dest)
                    relpath = str(dest.relative_to(account_dir))
                    status = "ok"
                    counters["downloaded"] += 1
                record_image(conn, uid, post_id, position, image_id, dt, nickname, grade, relpath, digest, url, status)
                if upgrading:
                    counters["upgraded"] += 1
                print(f"  [{status}] {position:02d} {grade} {size // 1024}KB {relpath}")
                downloaded = True
                break
            except RateLimitError:
                raise
            except (WeiboError, OSError, ValueError) as e:
                attempted.append(f"{grade}: {str(e)[:80]}")
            finally:
                # 任何候选失败都不能遗留临时文件。
                base.with_suffix(".part").unlink(missing_ok=True)
        if not downloaded:
            if not existing:
                record_image(conn, uid, post_id, position, image_id, dt, nickname, "", "", "", "", "error", "; ".join(attempted)[:700])
            print(f"  [失败] {post_id}/{position}: {'; '.join(attempted)}" + ("；已有文件保留" if existing else ""))
            counters["failed"] += 1
        time.sleep(float(cfg["image_delay_seconds"]) + random.uniform(0, 0.3))


def run(cfg, mode, max_pages_override=None, *, page_loader=None):
    uid = uid_from_url(cfg["user_url"])
    since = date.fromisoformat(cfg["start_date"])
    until = date.fromisoformat(cfg["end_date"])
    if since > until:
        raise ValueError("开始日期不能晚于结束日期")
    max_pages = max_pages_override or int(cfg["max_pages"])
    if max_pages < 1:
        raise ValueError("max_pages 必须大于 0")
    if mode == "probe":
        max_pages = 1
    account_dir = Path(cfg["output_dir"]).expanduser().resolve() / uid
    conn = None
    if mode == "run":
        account_dir.mkdir(parents=True, exist_ok=True)
        conn = open_db(account_dir)
    s = make_session(uid)
    counters = dict(posts=0, posts_in_range=0, downloaded=0, duplicates=0, skipped_existing=0, failed=0, media_missing=0, invalid_date=0, upgraded=0, not_improved=0)
    pages_scanned = 0
    old_page_streak = 0
    seen_page_signatures = set()
    stop_reason = "达到 max_pages，可能尚未覆盖全年"
    nickname_seen = None
    try:
        for page in range(1, max_pages + 1):
            check_stop(cfg)
            cards = (page_loader or get_page)(s, uid, page, int(cfg["timeout_seconds"]))
            mblogs = list(iter_mblogs(cards))
            if not mblogs:
                stop_reason = "时间线返回空页"
                break
            signature = tuple(str(mb.get("id")) for mb in mblogs)
            if signature in seen_page_signatures:
                stop_reason = "时间线返回重复页面，提前停止防止无限循环"
                break
            seen_page_signatures.add(signature)
            pages_scanned += 1
            page_dates = []
            for mb in mblogs:
                user = mb.get("user") or {}
                if str(user.get("id", "")) != uid:
                    continue
                nickname = safe_name(str(user.get("screen_name") or f"UID{uid}"))
                nickname_seen = nickname
                dt = parse_created_at(str(mb.get("created_at", "")))
                if dt is None:
                    counters["invalid_date"] += 1
                    continue
                page_dates.append(dt.date())
                counters["posts"] += 1
                if not since <= dt.date() <= until:
                    continue
                if cfg.get("only_original_posts", True) and mb.get("retweeted_status"):
                    continue
                counters["posts_in_range"] += 1
                if mode == "probe":
                    available = len(extract_pics(mb))
                    expected = int(mb.get("pic_num") or len(mb.get("pic_ids") or []) or available)
                    if expected > available:
                        counters["media_missing"] += expected - available
                        counters.setdefault("missing_posts", []).append({"post_id": str(mb["id"]), "expected": expected, "available": available, "missing": expected - available, "detail_url": f"https://m.weibo.cn/detail/{mb['id']}", "detail_data_url": f"https://m.weibo.cn/statuses/show?id={mb['id']}"})
                        print(f"  [缺图] 微博 {mb['id']}：应有 {expected} 张，当前数据 {available} 张，缺 {expected - available} 张")
                if mode == "run":
                    mb = reuse_complete_media(conn, uid, mb)
                    record_post(conn, uid, mb, dt, nickname)
                    download_post_images(s, conn, account_dir, uid, mb, dt, nickname, cfg, counters)
            page_older = bool(page_dates) and max(page_dates) < since
            old_page_streak = old_page_streak + 1 if page_older else 0
            print(f"第 {page} 页：微博 {len(mblogs)}，本轮范围内 {counters['posts_in_range']}，成功新增 {counters['downloaded']}")
            if mode == "probe":
                stop_reason = "探测模式（只读取首页，不下载）"
                break
            if old_page_streak >= 3:
                stop_reason = "连续 3 页均早于起始日期，停止分页（无法保证平台历史完整）"
                break
            if page < max_pages:
                time.sleep(float(cfg["page_delay_seconds"]) + random.uniform(0, 0.5))
    except StopRequested as e:
        stop_reason = str(e)
        print("[停止] " + stop_reason)
    except WeiboError as e:
        stop_reason = "访问失败或受限：" + str(e)
        print("[停止] " + stop_reason, file=sys.stderr)
    finally:
        s.close() if hasattr(s, "close") else None
        if conn:
            export_csv(conn, account_dir)
            conn.close()
    missing_posts = counters.pop("missing_posts", [])
    result = {
        "uid": uid, "nickname_seen": nickname_seen,
        "requested_date_start": str(since), "requested_date_end": str(until),
        "run_at_beijing": datetime.now(CST).isoformat(),
        "pages_scanned": pages_scanned, "counters": counters,
        "missing_posts": missing_posts,
        "stop_reason": stop_reason,
        "timeline_source": cfg.get("timeline_source", "live_api"),
        "important": "归档目标为微博点击查看大图后的图片。报告仅覆盖本次读取到的公开内容，图片质量请参照分类和资源链接。",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if mode == "run":
        (account_dir / "last_run_report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已写入：{account_dir / 'metadata.csv'}")
    return result


def main():
    parser = argparse.ArgumentParser(description="微博公开照片按日期批量归档 MVP")
    parser.add_argument("--config", default=str(Path(__file__).with_name("config.json")))
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--probe", action="store_true", help="读取第一页，仅检查接口，不下载图片")
    group.add_argument("--run", action="store_true", help="按配置采集并下载公开图片")
    parser.add_argument("--max-pages", type=int, help="覆盖配置里的最大分页数（测试先用 2 或 3）")
    args = parser.parse_args()
    try:
        cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
        run(cfg, "probe" if args.probe else "run", args.max_pages)
    except (ValueError, OSError, KeyError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
