"""离线图片修复与日期归档，不修改输入文件或解压到来源目录。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import sys
import uuid
import zipfile

from PIL import Image, ImageOps

# 归档器和工作台共用水印识别、推理与下载模块。
if not getattr(sys, "frozen", False):
    sys.path.append(str(Path(__file__).resolve().parent / "sharp-wallpaper"))
import expand_repair as watermark
from qt_model_worker import download, lama_model

EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.tif', '.tiff'}
MAX_BYTES = 60 * 1024 * 1024
MAX_PIXELS = 40_000_000


@dataclass(frozen=True)
class Source:
    path: Path
    member: str | None = None

    @property
    def name(self):
        return self.member or self.path.name

    @property
    def label(self):
        return f'{self.path}!{self.member}' if self.member else str(self.path)

    def read(self):
        if self.member:
            with zipfile.ZipFile(self.path) as archive:
                info = archive.getinfo(self.member)
                if info.file_size > MAX_BYTES:
                    raise ValueError('图片超过 60 MB')
                with archive.open(info) as stream:
                    data = stream.read(MAX_BYTES + 1)
        else:
            with self.path.open('rb') as stream:
                data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError('图片超过 60 MB')
        return data


@dataclass(frozen=True)
class Options:
    repair: bool = True
    width: float = 22
    height: float = 7
    right: float = 1
    bottom: float = 1
    make_zip: bool = False
    automatic: bool = True

    def validate(self):
        if not (0 < self.width <= 50 and 0 < self.height <= 50
                and 0 <= self.right <= 50 and 0 <= self.bottom <= 50
                and self.width + self.right < 100 and self.height + self.bottom < 100):
            raise ValueError('区域宽高须大于 0 且不超过 50%，边距须在 0—50% 之间')

    def box(self, size):
        self.validate()
        w, h = size
        x1, y1 = round(w * (1 - self.right / 100)), round(h * (1 - self.bottom / 100))
        return max(0, x1 - max(1, round(w * self.width / 100))), max(0, y1 - max(1, round(h * self.height / 100))), x1, y1


def discover(paths, output, should_stop=lambda: False):
    output = Path(output).resolve()
    sources, seen = [], set()
    for value in paths:
        path = Path(value).resolve()
        if path == output or path.is_relative_to(output):
            raise ValueError('来源不能位于输出目录内，请选择独立的输出文件夹')
        candidates = sorted(path.rglob('*')) if path.is_dir() else [path]
        for candidate in candidates:
            if should_stop():
                return sources
            if not candidate.is_file():
                continue
            actual = candidate.resolve()
            # 排除输出子目录和符号链接，防止再次处理生成结果。
            if actual == output or actual.is_relative_to(output) or candidate.is_symlink() or actual in seen:
                continue
            seen.add(actual)
            if actual.suffix.lower() in EXTENSIONS:
                sources.append(Source(actual))
            elif actual.suffix.lower() == '.zip':
                with zipfile.ZipFile(actual) as archive:
                    entries = archive.infolist()
                    if len(entries) > 10000:
                        raise ValueError(f'{actual.name} 条目超过 10000，请拆分后导入')
                    for info in entries:
                        if not info.is_dir() and Path(info.filename).suffix.lower() in EXTENSIONS:
                            sources.append(Source(actual, info.filename))
    return sources


def date_in_name(name):
    # 优先识别脚本和旧桌面端生成的日期，不用文件修改时间冒充发布日期。
    for match in re.finditer(r'(?<!\d)((?:19|20)\d{2})[-_]?([01]\d)[-_]?([0-3]\d)(?!\d)', name):
        try:
            return date(*map(int, match.groups())).isoformat()
        except ValueError:
            continue
    return None


def image_date(source, image):
    named = date_in_name(Path(source.name).name)
    if named:
        return named, '文件名日期'
    # 部分照片的拍摄日期位于 EXIF 子目录中。
    exif = image.getexif()
    original = exif.get_ifd(0x8769).get(36867) if 0x8769 in exif else None
    for value in (original, exif.get(36867), exif.get(306)):
        if value:
            try:
                return datetime.strptime(str(value)[:10], '%Y:%m:%d').date().isoformat(), 'EXIF 拍摄日期'
            except ValueError:
                pass
    if source.member and (day := date_in_name(source.path.name)):
        return day, 'ZIP 文件名日期'
    return '日期未知', '未识别日期'


def load_image(source):
    data = source.read()
    with Image.open(io.BytesIO(data)) as raw:
        if raw.width * raw.height > MAX_PIXELS:
            raise ValueError('图片超过 4000 万像素，请单独处理')
        if getattr(raw, 'n_frames', 1) != 1:
            raise ValueError('暂不处理动图或多页图片，以免丢失帧')
        day, origin = image_date(source, raw)
        image = ImageOps.exif_transpose(raw).copy()
        image.info = dict(raw.info)
    return image, data, day, origin


def repair_details(image, options):
    options.validate()
    if not options.repair:
        return image, "仅整理", None
    result = image.convert("RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB")
    if options.automatic:
        found, reason = watermark.locate(image)
        if not found:
            return result, reason + "，保留原图", None
        side, box = found
        x, y, right, bottom = watermark.corner(image, side)
        selected = tuple(round(x + n * (right-x) / 480) if i % 2 == 0
                         else round(y + n * (bottom-y) / 208) for i, n in enumerate(box))
        method = watermark.repair(result, side, box, False, watermark.local_model())
        return result, method, selected

    # 手动整框模式保留四周参考像素。
    x, y, right, bottom = options.box(image.size)
    bounds = max(0, x-24), max(0, y-24), min(image.width, right+24), min(image.height, bottom+24)
    mask = Image.new("L", (bounds[2]-bounds[0], bounds[3]-bounds[1]))
    mask.paste(255, (x-bounds[0], y-bounds[1], right-bounds[0], bottom-bounds[1]))
    method = watermark.apply_mask(result, bounds, mask, watermark.local_model())
    return result, method, (x, y, right, bottom)


def repair_image(image, options):
    return repair_details(image, options)[0]


def process(paths, output, options=Options(), *, should_stop=lambda: False, notify=lambda text: None):
    options.validate()
    output = Path(output).expanduser().resolve()
    sources = discover(paths, output, should_stop)
    if not sources and not should_stop():
        raise ValueError('没有找到支持的图片，支持图片目录、图片文件及 ZIP')
    output.mkdir(parents=True, exist_ok=True)
    report = dict(total=len(sources), saved=0, skipped=0, failed=0, stopped=False,
                  options=vars(options), records=[], package=None)
    archive_paths = set()
    for index, source in enumerate(sources, 1):
        if should_stop():
            report['stopped'] = True
            break
        record = dict(source=source.label)
        temp = None
        try:
            image, data, day, origin = load_image(source)
            repaired, method, box = repair_details(image, options)
            record.update(repair_method=method, repair_box=box)
            if box:
                stream = io.BytesIO()
                # 修复结果用 PNG 无损保存，避免全图二次 JPEG 压缩。
                save_args = {'icc_profile': image.info['icc_profile']} if image.info.get('icc_profile') else {}
                repaired.save(stream, format='PNG', **save_args)
                data, suffix = stream.getvalue(), '.png'
            else:
                suffix = Path(source.name).suffix.lower()
            digest = hashlib.sha256(data).hexdigest()
            stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', Path(source.name).stem)[:90].rstrip('. ')
            folder = output / day[:4] / day if day != '日期未知' else output / day
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f'{stem}_{digest[:16]}{suffix}'
            if target.exists():
                if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
                    raise ValueError('目标文件内容不同，未覆盖，请检查输出目录')
                report['skipped'] += 1
                status = '已存在'
            else:
                temp = folder / f'{uuid.uuid4().hex}.part'
                temp.write_bytes(data)
                # 独占创建，避免同名来源或同时运行时覆盖已有结果。
                try:
                    dest = target.open('xb')
                except FileExistsError:
                    raise ValueError('目标文件已被其他任务创建，请重试')
                try:
                    with dest, temp.open('rb') as src:
                        shutil.copyfileobj(src, dest)
                except BaseException:
                    target.unlink(missing_ok=True)
                    raise
                report['saved'] += 1
                status = '已保存'
            archive_paths.add(target)
            record.update(status=status, date=day, date_source=origin, sha256=digest,
                          output=target.relative_to(output).as_posix())
            notify(f'[{index}/{len(sources)}] {status}：{source.name} → {day} · {method}')
        except Exception as exc:
            report['failed'] += 1
            record.update(status='失败', error=str(exc))
            notify(f'[{index}/{len(sources)}] 失败：{source.name}：{exc}')
        finally:
            if temp:
                temp.unlink(missing_ok=True)
        report['records'].append(record)
    report['stopped'] = report['stopped'] or should_stop()
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    report_path = output / f'处理清单_{stamp}.json'
    try:
        if options.make_zip and archive_paths and not report['stopped']:
            package = output / f'图片归档_{stamp}.zip'
            temp = package.with_suffix('.part')
            try:
                with zipfile.ZipFile(temp, 'w', compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
                    for target in sorted(archive_paths):
                        if should_stop():
                            report['stopped'] = True
                            break
                        notify(f'正在打包：{target.relative_to(output)}')
                        archive.write(target, target.relative_to(output).as_posix())
                    archive.writestr('处理清单.json', json.dumps(report, ensure_ascii=False, indent=2))
                if not report['stopped']:
                    temp.replace(package)
                    report['package'] = package.name
            finally:
                temp.unlink(missing_ok=True)
    except Exception as exc:
        report['package_error'] = str(exc)
        notify(f'打包失败，已整理的图片保留：{exc}')
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return report
