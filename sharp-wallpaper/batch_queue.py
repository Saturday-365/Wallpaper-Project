"""串行队列、持久化和子进程协议。界面只订阅变化，不参与模型调用。"""

from dataclasses import asdict, dataclass, field
from datetime import datetime
import json
from pathlib import Path
import re
import time

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, QLockFile, QSaveFile, QIODevice, Signal

from export_wallpaper import APP_DIR, RUNTIME, wallpaper_title


LABELS = dict(wait="等待处理", detect="检测水印", read="读取照片", repair="正在修补", generate="生成壁纸",
              export="正在导出", publish="正在导出", review="待确认", done="已完成", failed="处理失败",
              skipped="已跳过")
TERMINAL = {"done", "failed", "skipped"}
PROGRESS = dict(detect=1, read=1, repair=5, generate=12, export=92, publish=99)
DEFAULTS = dict(naming="weibo", fixed="", follow_suffix=True, remove_text="",
                prefix="", start=1, digits=3, suffix="", clean=True,
                ambiguity="original", save_copy=False, quality="1080p", device="auto", mode="folder", folder="")


@dataclass(eq=False)
class Task:
    path: str
    name: str
    state: str = "wait"
    percent: int = 0
    output: str = ""
    pending: str = ""
    identity: int = 0
    choice: str = ""
    log: list = field(default_factory=list)
    # 单独保留编辑正文，换后缀时不反推或截断用户手写的标题。
    base: str = ""

    def note(self, message):
        self.log.append(datetime.now().strftime("%H:%M:%S  ") + message)
        self.log = self.log[-40:]

    def reset(self):
        self.state, self.percent = "wait", 0
        self.pending, self.identity = "", 0

    def recover(self):
        if self.state in TERMINAL or self.state in ("wait", "review"):
            return
        # 崩溃窗口可能落在原子改名和 RESULT 到达之间，用文件标识核对成品。
        if self.pending and Path(self.pending).exists():
            try:
                same = self.identity and Path(self.pending).stat().st_ino == self.identity
            except OSError:
                same = False
            if same:
                self.output = self.pending
                self.state, self.percent = "done", 100
                self.note("已核实上次写入的成品。")
            else:
                self.state = "failed"
                self.note("上次写入中断，目标已存在，请核实后再重试。")
        else:
            self.reset()
            self.note("上次处理被中断，等待重新开始。")


# 对应归档脚本的 _微博ID_图序。保留工作台修补后缀和重名标记。
WEIBO_CODE = re.compile(r"_[0-9]{15,19}_[0-9]{2,3}(?=(?:-无水印)?(?: \([0-9]+\))?\Z)")


def weibo_code(stem):
    match = WEIBO_CODE.search(stem)
    return match if match and stem[:match.start()].strip() else None


def without_weibo_code(stem):
    match = weibo_code(stem)
    return stem[:match.start()] + stem[match.end():] if match else stem


def proposed_base(path, index, options):
    if options["naming"] == "number":
        number = str(options["start"] + index).zfill(options["digits"])
        return " ".join(filter(None, (options["prefix"].strip(), number))) + options["suffix"]
    stem = Path(path).stem
    if options["naming"] == "weibo":
        base = without_weibo_code(stem)
        if options["remove_text"]:
            trimmed = base.replace(options["remove_text"], "").strip(" _-")
            return trimmed or base
        return base
    return stem


def compose(base, options):
    suffix = "" if options["naming"] == "number" else options["fixed"].strip()
    if suffix and base.endswith("-" + suffix):
        suffix = ""
    return wallpaper_title(None, base, suffix)


def proposed(path, index, options):
    return compose(proposed_base(path, index, options), options)


def unique(name, taken):
    wallpaper_title(None, name)
    candidate, n = name, 1
    while candidate.casefold() in taken:
        n += 1
        candidate = f"{name} ({n})"
    wallpaper_title(None, candidate)
    taken.add(candidate.casefold())
    return candidate


class BatchQueue(QObject):
    changed = Signal()
    message = Signal(str)
    attention = Signal(object)
    completed = Signal(object)

    def __init__(self, parent, directory, defaults):
        super().__init__(parent)
        self.file = directory / "batch.json"
        self.options = {**DEFAULTS, **defaults}
        self.tasks = []
        self.active = self.gate = None
        self.running = self.paused = False
        self.imports = 0
        self.request = self.issue = ""
        self.elapsed = 0.
        self.successes = 0
        self.since = None
        self.model = None
        self.save_timer = QTimer(self, singleShot=True, interval=300)
        self.save_timer.timeout.connect(self.save)
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self.read)
        self.process.readyReadStandardError.connect(self.stderr)
        self.process.errorOccurred.connect(self.error)
        self.process.finished.connect(self.finished)
        self.lock = QLockFile(str(directory / "batch.lock"))
        try:
            directory.mkdir(parents=True, exist_ok=True)
            self.lock.setStaleLockTime(0)
            if not self.lock.tryLock(0):
                self.issue = "另一窗口正在使用批量队列，关闭后请重新启动。"
                return
            if self.file.exists():
                saved = json.loads(self.file.read_text(encoding="utf-8"))
                if saved["version"] != 1:
                    raise ValueError("无法识别队列版本")
                self.options.update({k: v for k, v in saved["options"].items() if k in DEFAULTS
                                     and type(v) is type(DEFAULTS[k])})
                if self.options["naming"] == "person_date":
                    self.options["naming"] = "weibo"
                self.tasks = [Task(**item) for item in saved["tasks"]]
                for t in self.tasks:
                    if (not isinstance(t.path, str) or not Path(t.path).is_absolute() or not isinstance(t.base, str)
                            or not isinstance(t.name, str) or t.state not in LABELS
                            or not isinstance(t.percent, int) or not isinstance(t.log, list)
                            or not all(isinstance(entry, str) for entry in t.log)
                            or t.choice not in ("", "left", "right", "original")):
                        raise ValueError("任务记录不完整")
                    wallpaper_title(None, t.name)
                    t.recover()
        except (OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
            self.issue = f"无法恢复队列，已保留原记录。{exc}"
            self.tasks = []

    def save(self):
        self.save_timer.stop()
        if self.issue:
            return False
        data = json.dumps(dict(version=1, options=self.options, tasks=[asdict(t) for t in self.tasks]),
                          ensure_ascii=False).encode("utf-8")
        file = QSaveFile(str(self.file))
        if (not file.open(QIODevice.OpenModeFlag.WriteOnly) or file.write(data) != len(data)
                or not file.commit()):
            self.message.emit("队列保存失败，请检查磁盘空间及写入权限。")
            return False
        return True

    def shutdown(self):
        if self.lock.isLocked():
            if self.tasks or self.file.exists() or self.save_timer.isActive():
                self.save()
            self.lock.unlock()

    def touch(self):
        self.save_timer.start()
        self.changed.emit()

    def append(self, paths):
        seen = {t.path.casefold() for t in self.tasks}
        names = {t.name.casefold() for t in self.tasks}
        for path in paths:
            if path.casefold() in seen:
                continue
            base = proposed_base(path, len(self.tasks), self.options)
            try:
                name = unique(compose(base, self.options), names)
            except ValueError:
                base = f"照片 {len(self.tasks)+1:03}"
                name = unique(base, names)
                self.message.emit("部分名称无效，已使用临时名称，请检查后再开始。")
            self.tasks.append(Task(path, name, base=base))
            seen.add(path.casefold())
        self.touch()

    def finish_import(self, paths):
        # 扫描文件夹可能比当前任务更晚结束，不能在扫描中提前结束队列。
        self.imports -= 1
        self.append(paths)
        self.advance()

    def rename(self, task, base):
        if task.state != "wait" or task is self.active:
            raise ValueError("只可修改未开始的任务。")
        if base == (task.base or task.name):
            return
        name = compose(base, self.options)
        taken = {t.name.casefold() for t in self.tasks if t is not task}
        stem = Path(task.path).stem
        if base != stem and base == without_weibo_code(stem):
            # 同一天的多张照片可连续删尾，只有实际重名时才追加区分号。
            name = unique(name, taken)
        elif name.casefold() in taken:
            raise ValueError("队列中已有此名称，请换一个名称。")
        task.base, task.name = base, name
        self.touch()

    def apply_names(self, *, suffix_only=False):
        used = {t.name.casefold() for t in self.tasks if t.state != "wait"}
        # 先验证整组名称，避免中途出错只改了一部分。
        changes = []
        for i, task in enumerate(self.tasks):
            if task.state != "wait":
                continue
            base = (task.base or task.name) if suffix_only else proposed_base(task.path, i, self.options)
            changes.append((task, base, unique(compose(base, self.options), used)))
        for task, base, name in changes:
            task.base, task.name = base, name
        self.touch()

    def seconds(self):
        return self.elapsed + (time.monotonic()-self.since if self.since is not None else 0.)

    def freeze(self):
        self.elapsed, self.since = self.seconds(), None

    def start(self, model):
        if self.running or self.issue or not any(t.state == "wait" for t in self.tasks):
            return
        if not Path(self.options["folder"]).is_absolute():
            self.message.emit("请选择完整的壁纸导出目录。")
            return
        if not self.save():
            return
        self.model = str(model)
        self.running, self.paused, self.request = True, False, ""
        self.elapsed, self.since = 0., time.monotonic()
        self.successes = 0
        self.advance()

    def advance(self):
        if not self.running or self.active or self.paused:
            return
        task = next((t for t in self.tasks if t.state == "wait"), None)
        if task is None:
            if not self.imports:
                self.end()
            return
        self.active, self.gate, self.cancel = task, None, ""
        self.errors = bytearray()
        task.state = "detect" if self.options["clean"] else "read"
        task.percent = 1
        task.note(LABELS[task.state])
        if not self.save():
            task.reset()
            self.end()
            return
        data = dict(self.options, path=task.path, name=task.name, choice=task.choice,
                    reserved=[t.name for t in self.tasks if t is not task])
        env = QProcessEnvironment.systemEnvironment()
        env.insert("SHARP_WALLPAPER_MODEL", self.model)
        self.process.setProcessEnvironment(env)
        python = RUNTIME / ("python/python.exe" if (RUNTIME / "python").is_dir() else "venv/Scripts/python.exe")
        self.changed.emit()
        self.process.start(str(python), ["-B", "-X", "utf8", "-u", str(APP_DIR / "batch_worker.py")])
        if self.active:
            self.send(json.dumps(data, ensure_ascii=False))

    def send(self, text):
        self.process.write((text + "\n").encode("utf-8"))

    def read(self):
        while self.process.canReadLine():
            line = bytes(self.process.readLine()).decode("utf-8", "replace").rstrip("\r\n")
            kind, _, value = line.partition("\t")
            t = self.active
            if not t:
                continue
            if kind == "GATE":
                self.gate = json.loads(value)
                self.at_gate()
            elif kind in ("NOTE", "STAGE", "ENCODER"):
                t.note(value)
            elif kind == "PROGRESS":
                percent = value.split("\t")[0]
                if percent.isdecimal():
                    t.percent = max(t.percent, min(99, 12 + int(percent)*87//100))
            elif kind == "RESULT":
                t.output, t.state, t.percent = value, "done", 100
                self.successes += 1
                t.note("已导出 " + value)
                self.save()
            elif kind == "CANCEL":
                self.cancel = value
            self.changed.emit()

    def at_gate(self):
        t, info = self.active, self.gate
        if self.request in ("stop", "skip"):
            self.send(self.request)
            self.gate = None
            return
        stage = info["stage"]
        if stage == "review" and not t.choice:
            t.state = "review"
            t.note(info["reason"])
            self.save()
            if self.options["ambiguity"] == "mark":
                self.gate = None
                self.send("mark")
            else:
                self.freeze()
                self.paused = True
                self.request = ""
                self.attention.emit(t)
            return
        if self.request == "pause":
            self.freeze()
            self.paused, self.request = True, ""
            return
        if stage == "review":
            t.state = "detect"
            self.send(t.choice)
        else:
            if stage == "generate":
                t.note(info["method"])
                if t.name != info["name"]:
                    t.name = info["name"]
                    t.note("目标重名，改用 " + t.name)
            if stage == "publish":
                t.pending, t.identity = info["target"], info["identity"]
            t.state, t.percent = stage, PROGRESS[stage]
            t.note(LABELS[stage])
            # 在放行最终改名之前持久化交付凭据。
            if not self.save():
                self.request = "stop"
                self.send("stop")
            else:
                self.send("go")
        self.gate = None

    def control(self, command):
        if not self.running:
            return
        if command == "resume":
            if not self.paused or (self.active and self.active.state == "review" and not self.active.choice):
                return
            self.paused = False
            self.since = time.monotonic()
            if not self.active:
                self.advance()
                return
            self.at_gate()
        else:
            self.request = command
            if not self.active:
                if command == "stop":
                    self.end()
                    return
                self.freeze()
                self.paused, self.request = True, ""
            elif self.gate:
                if self.paused:
                    self.paused = False
                    self.since = time.monotonic()
                self.at_gate()
        self.changed.emit()

    def resolve(self, task, choice):
        if task.state != "review" or (task is self.active and not self.paused):
            return
        task.choice = choice
        if task is self.active:
            self.control("resume")
        else:
            task.reset()
        self.touch()

    def skip(self, task):
        if task is self.active:
            self.control("skip")
        elif task.state in ("wait", "review"):
            task.state = "skipped"
            task.note("用户跳过")
            self.touch()

    def stderr(self):
        self.errors.extend(bytes(self.process.readAllStandardError()))
        del self.errors[:-4096]

    def error(self, error):
        if error == QProcess.ProcessError.FailedToStart and self.active:
            self.errors.extend("无法启动工作台推理环境。".encode())
            self.finished(1, QProcess.ExitStatus.CrashExit)

    def finished(self, code, status):
        self.read()
        self.stderr()
        t = self.active
        if not t:
            return
        if self.cancel == "stop":
            t.reset()
            t.note("已停止，等待重新开始。")
        elif self.cancel == "skip":
            t.state = "skipped"
            t.note("用户跳过")
        elif not t.output and self.cancel != "mark":
            if t.pending:
                t.recover()
            if t.state != "done":
                t.state = "failed"
                t.choice = ""
                t.note(self.errors.decode("utf-8", "replace").strip() or f"处理进程异常退出（{code}）")
        if t.output:
            self.completed.emit(Path(t.output))
        self.active = self.gate = None
        command, self.request = self.request, ""
        if not self.save() or command == "stop":
            self.end()
            return
        if command == "pause" and any(task.state == "wait" for task in self.tasks):
            self.freeze()
            self.paused = True
        self.changed.emit()
        QTimer.singleShot(0, self, self.advance)

    def end(self):
        self.freeze()
        self.running = self.paused = False
        self.request = ""
        self.changed.emit()
