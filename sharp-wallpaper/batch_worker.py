"""一张照片一个子进程。在阶段边界等待工作台命令，退出时释放模型。"""

import json
import logging
import os
from pathlib import Path
import shutil
import sys
import tempfile

from PIL import Image, ImageOps

import expand_repair as repair
from export_wallpaper import export, publish, report, wallpaper_title


class Interrupted(Exception):
    pass


def gate(stage, **info):
    report("GATE", json.dumps(dict(stage=stage, **info), ensure_ascii=False))
    # 暂停时父进程暂不回复。管道意外关闭也不能继续写入成品。
    command = sys.stdin.readline().strip()
    if command not in ("go", "left", "right", "original"):
        raise Interrupted(command)
    return command


def available_title(folder, name, mode, reserved):
    suffix = ".zip" if mode == "zip" else ""
    taken = {n.casefold() for n in reserved}
    title = wallpaper_title(None, name)
    i = 1
    while title.casefold() in taken or os.path.lexists(folder / (title + suffix)):
        i += 1
        tail = f" ({i})"
        stem = name.encode("utf-16-le")[:2*(251-len(tail))].decode("utf-16-le", "ignore")
        title = stem.rstrip(" .") + tail
    return title


def inspect_photo(path, enabled):
    with Image.open(path) as src:
        if src.format not in ("JPEG", "PNG") or getattr(src, "n_frames", 1) != 1:
            raise ValueError("仅支持单帧 JPG 或 PNG 照片。")
        upright = ImageOps.exif_transpose(src)
        return dict(repair.candidates_for(upright)) if enabled else {}


def stamp(path):
    s = path.stat()
    return s.st_size, s.st_mtime_ns, s.st_ino


def process(job):
    source, folder = Path(job["path"]), Path(job["folder"])
    if not folder.is_absolute() or not source.is_absolute():
        raise ValueError("请使用完整路径。")
    version = stamp(source)
    found = inspect_photo(source, job["clean"])
    choice = job.get("choice") if job["clean"] else ""
    note = "未检出水印" if job["clean"] else "已关闭修补"
    if len(found) > 1 and not choice:
        if job["ambiguity"] == "original":
            choice = "original"
        else:
            choice = gate("review", reason="两侧均检测到水印，请选择处理方式。")
    if choice in ("left", "right") and choice not in found:
        raise ValueError("水印位置已变化，请重新确认。")
    side = None if choice == "original" else choice or next(iter(found), None)
    if choice == "original":
        note = "保留原图"
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sharp-batch-") as temp:
        photo = source
        if side:
            gate("repair", side=side)
            if version != stamp(source):
                raise ValueError("检测后原图发生变化。")
            photo = Path(temp) / "repair.png"
            note = repair.render_photo(source, photo, side, found[side], False)
            repair.session_for.cache_clear()
        title = available_title(folder, job["name"], job["mode"], job["reserved"])
        gate("generate", name=title, method=note)
        if version != stamp(source):
            raise ValueError("照片已更改，请重新导入。")
        target = export(photo, folder, job["mode"], quality=job["quality"], name=title,
                        device=job["device"], checkpoint=gate)
        report("RESULT", target)
        if side and job["save_copy"]:
            # 仅在壁纸成功后额外保存副本，副本失败不重复运行 SHARP。
            try:
                copies = folder / "修补照片"
                copies.mkdir(exist_ok=True)
                with tempfile.TemporaryDirectory(dir=copies) as stage:
                    staged = Path(stage) / "copy.png"
                    shutil.copyfile(photo, staged)
                    report("NOTE", "修补图已保存至 " + str(publish(staged, copies, title + "-无水印", ".png")))
            except OSError as exc:
                report("NOTE", f"壁纸已完成，修补图保存失败：{exc}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    try:
        process(json.loads(sys.stdin.readline()))
    except Interrupted as exc:
        report("CANCEL", str(exc))
    except Exception as exc:
        print(str(exc) or type(exc).__name__, file=sys.stderr)
        sys.exit(1)
