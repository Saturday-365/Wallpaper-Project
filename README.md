# Wallpaper-Project · 微博图片归档器

Windows 桌面程序，支持按账号和日期归档公开图片、导入浏览器保存的 JSON 或微博详情 HTML、去重并导出元数据。

目标画质为「微博点击查看大图后的图片」。导出中的「查看大图候选」表示按该目标选取的候选资源，实际下载结果可通过图片质量分类和资源链接核对。

需要 Python 3.10+（含 Tkinter）。在项目根目录打开 PowerShell：

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe desktop_app.py
```

启动后填写微博主页链接或数字 UID，选择日期及保存目录。默认输出到程序所在目录的 `output`。可以选择浏览器保存的数据文件，先点“检查数据 / 探测”，再按需开始归档。详情 HTML 导入用于补图，需要已有对应帖子的归档记录。

```powershell
# 离线测试，使用模拟数据
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v

# 先测试，再在 dist 下生成 Windows EXE
.\.venv\Scripts\python.exe build.py
```

构建后双击 `start.cmd` 启动。需要复现构建环境时，可用 `requirements-lock.txt` 安装锁定版本。

`archiver.py` 是归档引擎与命令行入口，`desktop_app.py` 是桌面界面，`webpage_import.py` 解析保存的详情页，`tests/` 存放离线测试。使用命令行时，把 `config.json` 复制为 `config.local.json`，填写账号后用 `archiver.py --config config.local.json --probe` 检查配置和接口。该命令会联网，但不下载图片。

本地设置、归档目录、构建产物和虚拟环境由 Git 忽略。
