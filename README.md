# Wallpaper-Project · 微博图片归档器

Windows 桌面程序，支持按账号和日期归档公开图片、导入浏览器保存的 JSON 或微博详情 HTML、去重并导出元数据。

现在默认打开“本地图片整理”，可直接处理浏览器脚本已经下载的高清图片和日期 ZIP。

制作 Wallpaper Engine 空间壁纸可使用[独立的拖放生成器](sharp-wallpaper/README.md)，选择照片和导出目录即可生成本地项目或 ZIP 包。

## 本地批量去水印与整理

1. 选择图片文件夹（包含子文件夹），或多选图片、脚本导出的 ZIP。不必先解压 ZIP。
2. 选择独立的输出文件夹，例如 `D:\壁纸整理`。
3. 点击“预览处理效果”，左侧显示原图与红框，右侧显示修复结果。调整水印区域的宽、高、右边距、下边距（百分比），用上一张／下一张检查不同尺寸图片。
4. 点击“开始批量处理”。可勾选同时打包 ZIP；不勾选“修复选中区域”时只整理原图。

输出示例：

```text
壁纸整理/
  2026/
    2026-11-18/
      昵称_2026-11-18_微博ID_01_内容摘要.png
  日期未知/
  处理清单_时间.json
  图片归档_时间.zip           # 勾选打包后生成
```

日期优先使用图片文件名中的 `YYYY-MM-DD` 或 `YYYYMMDD`，兼容现有浏览器脚本和旧桌面归档文件名；其次使用 EXIF 拍摄日期，再回退到 ZIP 文件名日期。EXIF 拍摄日期未必等于微博发布日期，清单会标明日期来源。无法判断日期时放入“日期未知”，不按文件修改时间猜测。

修复使用本地 OpenCV 邻域补全，会处理红框内的整个区域，不自动识别文字。适合背景简单、位置固定的右下角水印；复杂纹理或人物区域可能出现涂抹，无法保证还原被遮挡的原始细节。不同图片的水印位置不一致时，建议分组调整参数后分别处理。

原文件与 ZIP 保留。修复后按原分辨率保存 PNG（文件可能比 JPEG 大），保留透明通道和存在的 ICC 配置；仅整理时原样复制图片字节。结果不复制原 EXIF，日期来源在处理清单中保留。输出文件名增加内容摘要，避免同名覆盖；重复执行会跳过相同结果。停止后保留已完成图片与清单，未完成的 ZIP 不保留。动图、多页 TIFF、超过 60 MB 或 4000 万像素的图片列为失败，不中断其他图片。ZIP 仅包含本次成功整理或已存在的图片及本次处理清单。

## 启动与构建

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
