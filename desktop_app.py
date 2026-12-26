"""Small Windows interface for the public Weibo photo archiver."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
from pathlib import Path
import queue
import sys
import threading
import webbrowser
from datetime import date
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText

import archiver
from local_panel import LocalPanel

# 部分便携 Python 需从虚拟环境内读取 Tcl/Tk，标准安装保持默认搜索路径。
if not getattr(sys, 'frozen', False):
    for variable, folder in [('TCL_LIBRARY', 'tcl8.6'), ('TK_LIBRARY', 'tk8.6')]:
        resource = Path(sys.prefix) / 'tcl' / folder
        if resource.is_dir():
            os.environ.setdefault(variable, str(resource))

APP_ROOT = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent
CURRENT_YEAR = date.today().year
DEFAULTS = dict(user_url='', start_date=f'{CURRENT_YEAR}-01-01', end_date=f'{CURRENT_YEAR}-12-31',
                only_original_posts=True, max_pages=2, page_delay_seconds=2.5, image_delay_seconds=0.5,
                max_image_mb=60, timeout_seconds=25,
                output_dir=str(APP_ROOT / 'output'))


def browser_pages(paths, uid, account_dir=None):
    pages, provenance, signatures = [], [], set()
    for path in paths:
        path = Path(path)
        if path.suffix.lower() in ('.html', '.htm'):
            from webpage_import import load_saved_detail
            cards, evidence = load_saved_detail(path, uid, account_dir)
            pages.append(cards)
            provenance.append(evidence)
            continue
        if path.stat().st_size > 20 * 1024 * 1024:
            raise ValueError(f'{path.name} 过大，请保存单页原始 JSON')
        raw = path.read_bytes()
        body = json.loads(raw.decode('utf-8-sig'))
        if not isinstance(body, dict):
            raise ValueError(f'{path.name} 不是有效的微博数据')
        data = body.get('data')
        if isinstance(data, dict) and 'id' in data and isinstance(data.get('user'), dict) and body.get('ok') == 1:
            cards = [{'mblog': data}]
        elif 'id' in body and isinstance(body.get('user'), dict):
            cards = [{'mblog': body}]
        elif body.get('ok') == 1 and isinstance(data, dict) and isinstance(data.get('cards'), list):
            cards = data['cards']
        else:
            raise ValueError(f'{path.name} 不是有效的微博接口结果，可能保存了登录页')
        target = [p for p in archiver.iter_mblogs(cards) if str((p.get('user') or {}).get('id')) == uid]
        if not target:
            raise ValueError(f'{path.name} 没有目标 UID 的微博，请核对账号')
        signature = tuple(str(p.get('id')) for p in target)
        if signature in signatures:
            raise ValueError(f'{path.name} 与前面的微博列表重复')
        signatures.add(signature)
        for post in target:
            value = str(post.get('created_at', ''))
            if archiver.parse_created_at(value) is None or not (archiver.re.match(r'^\d{4}[-/]', value) or archiver.re.match(r'^(Mon|Tue|Wed|Thu|Fri|Sat|Sun) ', value)):
                raise ValueError(f'{path.name} 存在无法可靠判断的发布日期，请重新保存接口结果')
        pages.append(cards)
        provenance.append(dict(file=str(path.resolve()), sha256=hashlib.sha256(raw).hexdigest(), target_posts=len(target)))
    return pages, dict(kind='user_saved_browser_api_json', files=provenance,
                       note='时间线来自浏览器保存的实际响应；图片另行联网下载。')


class LogWriter:
    def __init__(self, events, log, secret):
        self.events, self.log, self.secret = events, log, secret

    def write(self, text):
        if self.secret:
            text = text.replace(self.secret, '[已隐藏登录信息]')
        self.events.put(('log', text))
        self.log.write(text)
        self.log.flush()
        return len(text)

    def flush(self):
        self.log.flush()


class App:
    def __init__(self, root):
        self.root = root
        root.title('图片整理与微博归档器')
        root.geometry('1000x830')
        root.minsize(1000, 820)
        self.events, self.stop = queue.Queue(), threading.Event()
        self.worker_thread = None
        self.files = []
        self.settings = dict(DEFAULTS)
        settings_path = APP_ROOT / 'desktop-settings.json'
        if settings_path.exists():
            try:
                self.settings.update({k: v for k, v in json.loads(settings_path.read_text(encoding='utf-8')).items() if k in DEFAULTS})
            except (ValueError, OSError):
                pass
        # 相对保存目录以程序所在位置为基准，避免从其他目录启动时错位。
        output_path = Path(self.settings['output_dir'])
        if not output_path.is_absolute():
            self.settings['output_dir'] = str((APP_ROOT / output_path).resolve())
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('.', font=('Microsoft YaHei UI', 10))
        style.configure('Title.TLabel', font=('Microsoft YaHei UI', 20, 'bold'))
        style.configure('Note.TLabel', foreground='#536174')
        # 本地整理为默认入口，保留已有的微博归档功能。
        tabs = ttk.Notebook(root)
        tabs.pack(fill='both', expand=True)
        self.local_panel = LocalPanel(tabs, APP_ROOT)
        tabs.add(self.local_panel, text='本地图片整理')
        legacy = ttk.Frame(tabs)
        tabs.add(legacy, text='微博数据归档')
        box = ttk.Frame(legacy, padding=20)
        box.pack(fill='both', expand=True)
        ttk.Label(box, text='微博照片归档器', style='Title.TLabel').pack(anchor='w')
        ttk.Label(box, text='按日期归档微博点击查看大图后的图片', style='Note.TLabel').pack(anchor='w', pady=(3, 14))
        form = ttk.Frame(box)
        form.pack(fill='x')
        form.columnconfigure(1, weight=1)
        self.url = tk.StringVar(value=self.settings['user_url'])
        self.since = tk.StringVar(value=self.settings['start_date'])
        self.until = tk.StringVar(value=self.settings['end_date'])
        self.output = tk.StringVar(value=self.settings['output_dir'])
        self.pages = tk.StringVar(value=str(self.settings['max_pages']))
        self.cookie = tk.StringVar()
        self.mode = tk.StringVar(value='import')
        self.upgrade = tk.BooleanVar(value=False)
        ttk.Label(form, text='账号链接或 UID').grid(row=0, column=0, sticky='w', padx=(0, 14), pady=5)
        ttk.Entry(form, textvariable=self.url).grid(row=0, column=1, sticky='ew')
        ttk.Button(form, text='打开主页', command=self.open_profile).grid(row=0, column=2, padx=(8, 0))
        dates = ttk.Frame(form)
        dates.grid(row=1, column=1, sticky='w', pady=5)
        ttk.Label(form, text='发布日期范围').grid(row=1, column=0, sticky='w')
        ttk.Entry(dates, textvariable=self.since, width=15).pack(side='left')
        ttk.Label(dates, text='  至  ').pack(side='left')
        ttk.Entry(dates, textvariable=self.until, width=15).pack(side='left')
        ttk.Label(dates, text='  YYYY-MM-DD（含首尾日）', style='Note.TLabel').pack(side='left')
        ttk.Label(form, text='保存到').grid(row=2, column=0, sticky='w', pady=5)
        ttk.Entry(form, textvariable=self.output).grid(row=2, column=1, sticky='ew')
        ttk.Button(form, text='选择文件夹', command=self.pick_output).grid(row=2, column=2, padx=(8, 0))
        settings = ttk.Frame(box)
        settings.pack(fill='x', pady=(8, 10))
        ttk.Label(settings, text='最多读取').pack(side='left')
        ttk.Spinbox(settings, from_=1, to=500, textvariable=self.pages, width=5).pack(side='left', padx=6)
        ttk.Label(settings, text='页  ·  仅原创  ·  自动去重  ·  保存来源记录').pack(side='left')
        ttk.Checkbutton(box, text='尝试升级已有高清图（仅像素增加时采用，保留旧文件）', variable=self.upgrade).pack(anchor='w')
        sources = ttk.LabelFrame(box, text='选择读取方式', padding=12)
        sources.pack(fill='x', pady=12)
        ttk.Radiobutton(sources, text='导入浏览器数据或完整详情网页', variable=self.mode, value='import').pack(anchor='w')
        buttons = ttk.Frame(sources)
        buttons.pack(fill='x', pady=6)
        ttk.Button(buttons, text='选择微博数据文件', command=self.pick_files).pack(side='left')
        ttk.Button(buttons, text='清空', command=self.clear_files).pack(side='left', padx=6)
        self.file_note = tk.StringVar(value='尚未选择文件；按页序选择，可多选。')
        ttk.Label(buttons, textvariable=self.file_note, style='Note.TLabel').pack(side='left', padx=4)
        browser = ttk.Frame(sources)
        browser.pack(fill='x', pady=(0, 8))
        self.browser_page = tk.StringVar(value='1')
        ttk.Label(browser, text='浏览器保存：打开第').pack(side='left')
        ttk.Spinbox(browser, from_=1, to=500, textvariable=self.browser_page, width=4).pack(side='left', padx=5)
        ttk.Button(browser, text='页接口', command=self.open_api).pack(side='left')
        ttk.Label(browser, text='  正常登录后 Ctrl+S 保存 JSON；验证页不导入。', style='Note.TLabel').pack(side='left')
        ttk.Radiobutton(sources, text='直接联网（实验入口；本机目前返回 432，须先探测）', variable=self.mode, value='online').pack(anchor='w')
        cookie_row = ttk.Frame(sources)
        cookie_row.pack(fill='x', pady=(7, 0))
        ttk.Label(cookie_row, text='可选 Cookie').pack(side='left')
        ttk.Entry(cookie_row, textvariable=self.cookie, show='●', width=52).pack(side='left', padx=8)
        ttk.Label(cookie_row, text='仅本次使用，不保存', style='Note.TLabel').pack(side='left')
        actions = ttk.Frame(box)
        actions.pack(fill='x', pady=(0, 10))
        self.probe_button = ttk.Button(actions, text='检查数据 / 探测', command=lambda: self.start(False))
        self.probe_button.pack(side='left')
        self.run_button = ttk.Button(actions, text='开始归档', command=lambda: self.start(True))
        self.run_button.pack(side='left', padx=8)
        self.stop_button = ttk.Button(actions, text='停止', command=self.stop_work, state='disabled')
        self.stop_button.pack(side='left')
        ttk.Button(actions, text='打开结果', command=self.open_output).pack(side='right')
        self.status = tk.StringVar(value='就绪。导出清单会标注图片质量和资源链接。')
        ttk.Label(box, textvariable=self.status, wraplength=930).pack(anchor='w', pady=(0, 6))
        self.progress = ttk.Progressbar(box, mode='indeterminate')
        self.progress.pack(fill='x', pady=(0, 8))
        self.log = ScrolledText(box, height=12, font=('Microsoft YaHei UI', 9), background='#f5f7fa', relief='flat', state='disabled')
        self.log.pack(fill='both', expand=True)
        root.after(120, self.poll)
        root.protocol('WM_DELETE_WINDOW', self.close)

    def uid(self):
        return archiver.uid_from_url(self.url.get())

    def open_profile(self):
        try:
            webbrowser.open(f'https://weibo.com/u/{self.uid()}')
        except ValueError as e:
            messagebox.showerror('账号格式', str(e))

    def open_api(self):
        try:
            uid, page = self.uid(), int(self.browser_page.get())
            if not 1 <= page <= 500:
                raise ValueError('页码应为 1 至 500')
            webbrowser.open(f'https://m.weibo.cn/api/container/getIndex?type=uid&value={uid}&containerid=107603{uid}&page={page}')
        except ValueError as e:
            messagebox.showerror('检查输入', str(e))

    def pick_output(self):
        path = filedialog.askdirectory()
        if path:
            self.output.set(path)

    def pick_files(self):
        paths = filedialog.askopenfilenames(title='选择微博数据或完整详情网页', filetypes=[('微博数据与网页', '*.json *.html *.htm'), ('JSON 数据', '*.json'), ('详情网页', '*.html *.htm')])
        if paths:
            self.files = list(paths)
            self.file_note.set(f'已选 {len(paths)} 份：' + '、'.join(Path(p).name for p in paths)[:75])

    def clear_files(self):
        self.files = []
        self.file_note.set('尚未选择文件；按页序选择，可多选。')

    def configuration(self):
        cfg = dict(DEFAULTS)
        cfg.update(user_url=self.url.get().strip(), start_date=self.since.get().strip(), end_date=self.until.get().strip(),
                   output_dir=str(Path(self.output.get()).expanduser().resolve()), max_pages=int(self.pages.get()))
        archiver.uid_from_url(cfg['user_url'])
        if date.fromisoformat(cfg['start_date']) > date.fromisoformat(cfg['end_date']):
            raise ValueError('开始日期不能晚于结束日期')
        if not 1 <= cfg['max_pages'] <= 500:
            raise ValueError('最多读取页数应在 1 至 500 之间')
        return cfg

    def start(self, download):
        if self.worker_thread and self.worker_thread.is_alive():
            return
        try:
            cfg = self.configuration()
            mode, files, cookie = self.mode.get(), list(self.files), self.cookie.get().strip()
            if mode == 'import' and not files:
                raise ValueError('请先选择浏览器保存的微博数据或详情网页')
            if '\n' in cookie or '\r' in cookie:
                raise ValueError('Cookie 不应含有换行')
            (APP_ROOT / 'desktop-settings.json').write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')
        except (ValueError, OSError) as e:
            messagebox.showerror('检查输入', str(e))
            return
        self.cookie.set('')
        cfg['upgrade_existing'] = bool(self.upgrade.get())
        self.stop.clear()
        cfg['should_stop'] = self.stop.is_set
        self.status.set('正在处理；遇到登录、验证或访问限制会停止。')
        self.probe_button.config(state='disabled')
        self.run_button.config(state='disabled')
        self.stop_button.config(state='normal')
        self.progress.start(12)
        self.worker_thread = threading.Thread(target=self.work, args=(cfg, mode, files, cookie, download), daemon=False)
        self.worker_thread.start()

    def work(self, cfg, mode, files, cookie, download):
        previous = os.environ.get('WEIBO_COOKIE')
        os.environ['WEIBO_COOKIE'] = cookie
        try:
            logs = Path(cfg['output_dir']) / 'logs'
            logs.mkdir(parents=True, exist_ok=True)
            stamp = archiver.datetime.now(archiver.CST).strftime('%Y%m%d_%H%M%S')
            with (logs / f'desktop-{stamp}.log').open('w', encoding='utf-8') as log:
                writer = LogWriter(self.events, log, cookie)
                with contextlib.redirect_stdout(writer), contextlib.redirect_stderr(writer):
                    loader = None
                    limit = cfg['max_pages']
                    if mode == 'import':
                        uid = archiver.uid_from_url(cfg['user_url'])
                        pages, source = browser_pages(files, uid, Path(cfg['output_dir']) / uid)
                        cfg['timeline_source'], cfg['fetch_details'] = source, False
                        limit = min(limit, len(pages))
                        loader = lambda session, uid, page, timeout: pages[page - 1]
                        print(f'已验证 {len(pages)} 份真实浏览器响应，本次最多读取 {limit} 页。')
                        print('来源记录：' + ' → '.join(Path(f).name for f in files))
                        print('可导入首页数据或单条微博详情；缺图条目会列在本次报告 missing_posts 中。')
                    probe = archiver.run(cfg, 'probe', page_loader=loader)
                    (logs / f'probe-{stamp}.json').write_text(json.dumps(probe, ensure_ascii=False, indent=2), encoding='utf-8')
                    if probe['pages_scanned'] != 1 or not probe['nickname_seen'] or probe['stop_reason'] != '探测模式（只读取首页，不下载）':
                        self.events.put(('done', '检查未通过，未开始下载。请查看日志；不要连续重试受限接口。'))
                        return
                    print(f"已确认 UID {probe['uid']}，接口昵称：{probe['nickname_seen']}")
                    if download:
                        if mode == 'online':
                            archiver.time.sleep(cfg['page_delay_seconds'])
                        result = archiver.run(cfg, 'run', limit, page_loader=loader)
                        (logs / f'report-{stamp}.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
                        c = result['counters']
                        self.events.put(('done', f"本轮新增 {c['downloaded']} · 升级 {c['upgraded']} · 跳过 {c['skipped_existing']} · 失败 {c['failed']} · 缺图 {c['media_missing']}。{result['stop_reason']}"))
                    else:
                        self.events.put(('done', f"账号检查通过：{probe['nickname_seen']}（UID {probe['uid']}）；首页数据缺图 {probe['counters']['media_missing']} 张。未下载图片。"))
        except Exception as e:
            text = str(e).replace(cookie, '[已隐藏登录信息]') if cookie else str(e)
            self.events.put(('done', '任务停止：' + text))
        finally:
            if previous is None:
                os.environ.pop('WEIBO_COOKIE', None)
            else:
                os.environ['WEIBO_COOKIE'] = previous

    def poll(self):
        try:
            while True:
                kind, text = self.events.get_nowait()
                if kind == 'log':
                    self.log.config(state='normal')
                    self.log.insert('end', text)
                    self.log.see('end')
                    self.log.config(state='disabled')
                else:
                    self.status.set(text)
                    self.progress.stop()
                    self.probe_button.config(state='normal')
                    self.run_button.config(state='normal')
                    self.stop_button.config(state='disabled')
        except queue.Empty:
            pass
        self.root.after(120, self.poll)

    def stop_work(self):
        self.stop.set()
        self.status.set('正在停止，当前图片请求结束后保存记录（网络等待最长约 25 秒）。')

    def open_output(self):
        try:
            path = Path(self.output.get()) / self.uid()
            if not path.exists():
                raise ValueError('还没有归档结果')
            os.startfile(path)
        except (ValueError, OSError) as e:
            messagebox.showinfo('打开结果', str(e))

    def close(self):
        local_busy = self.local_panel.worker and self.local_panel.worker.is_alive()
        archive_busy = self.worker_thread and self.worker_thread.is_alive()
        if archive_busy or local_busy:
            if archive_busy:
                self.stop_work()
            self.local_panel.stop.set()
            self.root.after(300, self.close)
        else:
            self.root.destroy()


if __name__ == '__main__':
    root = tk.Tk()
    app = App(root)
    if '--smoke-test' in sys.argv:
        # 同时验证 EXE 中的本地修复组件，避免仅窗口能打开而处理不可用。
        from PIL import Image
        import cv2, onnxruntime
        from local_processor import Options, repair_image
        assert repair_image(Image.new('RGB', (64, 64), 'white'), Options(automatic=False)).size == (64, 64)
        root.after(1500, root.destroy)
    root.mainloop()
    if '--smoke-test' in sys.argv:
        (APP_ROOT / 'desktop-smoke-test.json').write_text(json.dumps({'window_created': True, 'mainloop_completed': True,
                                                                    'local_repair_available': True}), encoding='utf-8')
