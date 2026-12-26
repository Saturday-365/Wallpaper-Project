"""桌面端本地图片批处理页面。"""
from pathlib import Path
import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from PIL import Image, ImageDraw, ImageTk

import local_processor as engine


class LocalPanel(ttk.Frame):
    def __init__(self, parent, app_root):
        super().__init__(parent, padding=18)
        self.sources = []
        self.worker = None
        self.stop = threading.Event()
        self.events = queue.Queue()
        self.output = tk.StringVar(value=str(app_root / 'output' / '本地整理'))
        self.source_note = tk.StringVar(value='选择浏览器下载的图片目录，或直接导入脚本导出的 ZIP。')
        self.repair = tk.BooleanVar(value=True)
        self.automatic = tk.BooleanVar(value=True)
        self.make_zip = tk.BooleanVar(value=False)
        self.numbers = {key: tk.StringVar(value=str(value)) for key, value in
                        dict(width=22, height=7, right=1, bottom=1).items()}
        self.preview_index = 0
        self.preview_photo = None
        ttk.Label(self, text='本地图片整理', font=('Microsoft YaHei UI', 20, 'bold')).pack(anchor='w')
        ttk.Label(self, text='水印修补 · 按年份／日期归档 · 原文件保留').pack(anchor='w', pady=(4, 10))
        row = ttk.Frame(self)
        row.pack(fill='x')
        ttk.Button(row, text='选择图片文件夹', command=self.pick_folder).pack(side='left')
        ttk.Button(row, text='选择图片 / ZIP', command=self.pick_files).pack(side='left', padx=8)
        ttk.Label(self, textvariable=self.source_note, wraplength=900).pack(anchor='w', pady=5)
        row = ttk.Frame(self)
        row.pack(fill='x', pady=5)
        ttk.Label(row, text='保存到  ').pack(side='left')
        ttk.Entry(row, textvariable=self.output).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='选择文件夹', command=self.pick_output).pack(side='left', padx=(8, 0))
        options = ttk.LabelFrame(self, text='水印修补 · 手动模式按右下角宽高百分比设置', padding=10)
        options.pack(fill='x', pady=8)
        row = ttk.Frame(options)
        row.pack(fill='x')
        ttk.Checkbutton(row, text='去水印', variable=self.repair).pack(side='left', padx=(0, 14))
        self.auto_box = ttk.Checkbutton(row, text='自动识别', variable=self.automatic, command=self.toggle_mode)
        self.auto_box.pack(side='left', padx=(0, 8))
        self.spins = []
        for key, label in [('width', '宽'), ('height', '高'), ('right', '右边距'), ('bottom', '下边距')]:
            ttk.Label(row, text=label).pack(side='left')
            spin = ttk.Spinbox(row, from_=0, to=50, increment=0.5, width=5,
                        textvariable=self.numbers[key])
            spin.pack(side='left', padx=(3, 9))
            self.spins.append(spin)
        self.toggle_mode()
        self.lama_button = ttk.Button(row, text='下载 / 检查 LaMa', command=self.prepare_lama)
        self.lama_button.pack(side='right')
        ttk.Label(options, text='自动模式修补底角白字及阴影，漏检或两侧均检出时保留原图。关闭自动识别可整框修补。优先使用 LaMa，备用 OpenCV Telea。',
                  wraplength=900).pack(anchor='w', pady=(7, 0))
        preview_row = ttk.Frame(self)
        preview_row.pack(fill='x')
        self.preview_button = ttk.Button(preview_row, text='预览处理效果', command=self.preview)
        self.preview_button.pack(side='left')
        ttk.Button(preview_row, text='上一张', command=lambda: self.step(-1)).pack(side='left', padx=6)
        ttk.Button(preview_row, text='下一张', command=lambda: self.step(1)).pack(side='left')
        self.preview_note = tk.StringVar(value='左侧原图与处理范围，右侧修复结果；可用上一张／下一张抽查。')
        ttk.Label(preview_row, textvariable=self.preview_note, wraplength=620).pack(side='left', padx=10)
        self.canvas = tk.Canvas(self, height=185, background='#eef1f5', highlightthickness=0)
        self.canvas.pack(fill='x', pady=8)
        row = ttk.Frame(self)
        row.pack(fill='x')
        ttk.Checkbutton(row, text='同时打包本次结果为 ZIP', variable=self.make_zip).pack(side='left')
        ttk.Label(row, text='日期优先取文件名，其次 EXIF、ZIP 名；无法识别则归入“日期未知”。').pack(side='left', padx=12)
        row = ttk.Frame(self)
        row.pack(fill='x', pady=8)
        self.run_button = ttk.Button(row, text='开始批量处理', command=self.start)
        self.run_button.pack(side='left')
        self.stop_button = ttk.Button(row, text='停止', command=self.stop.set, state='disabled')
        self.stop_button.pack(side='left', padx=8)
        ttk.Button(row, text='打开输出目录', command=self.open_output).pack(side='right')
        self.status = tk.StringVar(value='就绪。支持 JPG、PNG、WebP、BMP、单页 TIFF，递归读取子文件夹。')
        ttk.Label(self, textvariable=self.status, wraplength=900).pack(anchor='w')
        self.progress = ttk.Progressbar(self, mode='indeterminate')
        self.progress.pack(fill='x', pady=6)
        self.log = ScrolledText(self, height=5, state='disabled', font=('Microsoft YaHei UI', 9))
        self.log.pack(fill='both', expand=True)
        self.after(120, self.poll)

    def set_sources(self, values):
        self.sources = list(values)
        self.preview_index = 0
        self.source_note.set('已选择：' + '、'.join(str(p) for p in self.sources))
        self.canvas.delete('all')

    def pick_folder(self):
        path = filedialog.askdirectory(title='选择已下载图片的文件夹')
        if path:
            self.set_sources([path])

    def pick_files(self):
        paths = filedialog.askopenfilenames(title='选择图片或浏览器导出的 ZIP', filetypes=[
            ('图片与压缩包', '*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff *.zip')])
        if paths:
            self.set_sources(paths)

    def pick_output(self):
        path = filedialog.askdirectory(title='选择整理结果保存位置')
        if path:
            self.output.set(path)

    def toggle_mode(self):
        for spin in self.spins:
            spin.configure(state="disabled" if self.automatic.get() else "normal")

    def prepare_lama(self):
        if self.worker and self.worker.is_alive():
            return
        if not messagebox.askokcancel("LaMa 水印修补", "检查本机模型，缺少时从 Hugging Face 下载约 93 MB。与空间壁纸工作台共用缓存，是否继续？"):
            return
        self.stop.clear()
        self.busy(True)
        self.status.set("正在检查 LaMa…")
        self.worker = threading.Thread(target=self.download_lama, daemon=False)
        self.worker.start()

    def download_lama(self):
        spec = engine.lama_model()

        def progress(kind, value):
            if self.stop.is_set():
                raise InterruptedError("下载已暂停，可再次点击继续。")
            text = f"LaMa 下载进度 {value / spec.size:.0%}" if kind == "BYTES" else value
            self.events.put(("status", text))

        try:
            path = engine.watermark.local_model()
            if not path:
                progress("STAGE", "正在连接模型服务器…")
                engine.download(spec.cache, spec, progress)
                path = spec.cache
            self.events.put(("done", f"LaMa 权重已就绪 · {path}"))
        except Exception as exc:
            self.events.put(("done", f"LaMa：{exc}"))

    def options(self):
        if not self.output.get().strip():
            raise ValueError('请选择输出目录')
        manual = self.repair.get() and not self.automatic.get()
        values = {key: float(value.get()) for key, value in self.numbers.items()} if manual else {}
        opts = engine.Options(repair=self.repair.get(), make_zip=self.make_zip.get(),
                              automatic=self.automatic.get(), **values)
        opts.validate()
        return opts

    def step(self, delta):
        self.preview_index += delta
        self.preview()

    def preview(self):
        if self.worker and self.worker.is_alive():
            return
        try:
            options = self.options()
            if not self.sources:
                raise ValueError('请先选择来源')
            paths, output = list(self.sources), self.output.get()
        except (ValueError, OSError) as exc:
            messagebox.showerror('检查输入', str(exc))
            return
        self.stop.clear()
        self.busy(True)
        self.status.set('正在生成预览，请稍候…')
        # 扫描、解码和修复在后台执行，界面始终可以响应停止。
        self.worker = threading.Thread(target=self.preview_work, args=(paths, output, options), daemon=False)
        self.worker.start()

    def preview_work(self, paths, output, options):
        try:
            sources = engine.discover(paths, output, self.stop.is_set)
            if self.stop.is_set():
                self.events.put(('done', '预览已停止'))
                return
            if not sources:
                raise ValueError('未找到可处理的图片')
            index = self.preview_index % len(sources)
            source = sources[index]
            original, _, day, _ = engine.load_image(source)
            result, method, box = engine.repair_details(original, options)
            before = original.convert('RGB')
            if box:
                ImageDraw.Draw(before).rectangle(box, outline='red', width=max(2, before.width // 300))
            # 仅在预览中缩放；修复使用完整分辨率。
            before.thumbnail((445, 165))
            result.thumbnail((445, 165))
            self.events.put(('preview', (before, result, f'{index + 1}/{len(sources)} · {method} · {Path(source.name).name} · {day}')))
        except Exception as exc:
            self.events.put(('done', '预览失败：' + str(exc)))

    def busy(self, value):
        self.lama_button.config(state="disabled" if value else "normal")
        self.run_button.config(state='disabled' if value else 'normal')
        self.preview_button.config(state='disabled' if value else 'normal')
        self.stop_button.config(state='normal' if value else 'disabled')
        self.progress.start(12) if value else self.progress.stop()

    def start(self):
        if self.worker and self.worker.is_alive():
            return
        try:
            options = self.options()
            if not self.sources:
                raise ValueError('请先选择图片文件夹或 ZIP')
            paths, output = list(self.sources), self.output.get()
        except (ValueError, OSError) as exc:
            messagebox.showerror('检查输入', str(exc))
            return
        self.stop.clear()
        self.busy(True)
        self.status.set('正在处理，原文件保留；可随时停止。')
        self.worker = threading.Thread(target=self.work, args=(paths, output, options), daemon=False)
        self.worker.start()

    def work(self, paths, output, options):
        try:
            report = engine.process(paths, output, options, should_stop=self.stop.is_set,
                                    notify=lambda text: self.events.put(('log', text)))
            text = ('已停止' if report['stopped'] else '处理完成') + f"：新增 {report['saved']} · 已存在 {report['skipped']} · 失败 {report['failed']}"
            if report['package']:
                text += ' · 已生成 ZIP'
            if report.get('package_error'):
                text += ' · ZIP 打包失败，详见清单'
            self.events.put(('done', text + '。详细记录见输出目录中的处理清单。'))
        except Exception as exc:
            self.events.put(('done', '任务停止：' + str(exc)))

    def poll(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == 'status':
                    self.status.set(value)
                elif kind == 'log':
                    self.log.config(state='normal')
                    self.log.insert('end', value + '\n')
                    self.log.see('end')
                    self.log.config(state='disabled')
                elif kind == 'preview':
                    before, result, note = value
                    sheet = Image.new('RGB', (920, 185), '#eef1f5')
                    sheet.paste(before, ((450-before.width)//2, (185-before.height)//2))
                    sheet.paste(result, (470+(450-result.width)//2, (185-result.height)//2))
                    self.preview_photo = ImageTk.PhotoImage(sheet)
                    self.canvas.delete('all')
                    self.canvas.create_image(0, 0, image=self.preview_photo, anchor='nw')
                    self.preview_note.set(note)
                    self.status.set('预览完成。左侧原图，右侧处理结果；修改区域后可重新预览。')
                    self.busy(False)
                else:
                    self.status.set(value)
                    self.busy(False)
        except queue.Empty:
            pass
        self.after(120, self.poll)

    def open_output(self):
        path = Path(self.output.get())
        try:
            if not path.is_dir():
                raise ValueError('输出目录尚未创建')
            os.startfile(path)
        except (OSError, ValueError) as exc:
            messagebox.showinfo('打开结果', str(exc))
