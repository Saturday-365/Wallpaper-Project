# Wallpaper-Project · 空间壁纸制作与图片归档

用 Qt 空间壁纸工作台将一张 JPG 或 PNG 制作成随鼠标移动产生视差的 Wallpaper Engine 网页壁纸。工作台在本机运行 Apple SHARP，支持裁切、选择画布像素上限，并在导出时显示进度和预计完成时刻。仓库还提供用于收集微博图片的油猴脚本，以及批量整理本地照片的桌面归档器。

| 想做什么 | 从哪里开始 |
| --- | --- |
| 在 Windows x64 上制作壁纸 | 下载 v2.2.4 [安装包](https://github.com/Saturday-365/Wallpaper-Project/releases/download/v2.2.4/SharpWallpaper-Qt-2.2.4-Windows-x64-Setup.exe)，在“模型管理”下载 SHARP（约 2.81 GB）即可制作壁纸。 |
| 按账号和日期下载微博图片，按月打包 | 在 Chrome 或 Edge 安装[微博图片归档助手](tampermonkey/README.md)，从目标账号主页开始扫描。 |
| 批量识别并修补图片水印、按日期整理，或导入微博数据 | 下载并运行 [Windows 桌面归档器](https://github.com/Saturday-365/Wallpaper-Project/releases/download/v2.2.4/WeiboPhotoArchiver.exe)，在“本地图片整理”中选择图片或月度 ZIP；“微博数据归档”可导入 JSON 或详情 HTML。 |

模型就绪后，拖入照片，填写壁纸名称并导出项目文件夹或 ZIP。可选填固定后缀，重启后仍会保留。在“壁纸预览”和 Wallpaper Engine 的“显示模式”中都可以切换静态原图与视差动画。要在 Wallpaper Engine 中使用，从制作页右上角点击“打开 myprojects”，将解压好的作品文件夹复制进去。播放端只需 Wallpaper Engine 和导出的作品。[工作台使用手册](sharp-wallpaper/README.md) · [v2.2.4 更新说明](docs/releases/v2.2.4.md)

v2.1.4 使用 SHARP 原生高斯点渲染分层视差，减少鼠标经过画面中心时人物轮廓上的纹理亮线，默认帧率上限为 30 FPS。旧作品可从原片重新导出以更新播放器。在“模型管理 → 模型与存储管理”可扫描历史 SDXL 文件。当前水印修补仍可使用 LaMa，清理时会保留它。

v2.2.2 用 [GPT 扩图助手](sharp-wallpaper/README.md#gpt-扩图助手) 替代本地 SDXL 扩图。支持缩放、旋转和移动照片，可导出高清原图、构图参考图和提示词，供用户上传到 ChatGPT。四周都要扩图时，提示词会逐边列出补景范围，要求保持主体大小。

[Apple SHARP 模型许可](https://github.com/apple/ml-sharp/blob/main/LICENSE_MODEL)限定非商业科学研究和学术开发，明确排除产品开发和商业用途。按需下载不会改变模型的授权范围。

## 本地批量去水印与整理

1. 选择图片文件夹（包含子文件夹），或多选图片、脚本导出的 ZIP。不必先解压 ZIP。
2. 选择独立的输出文件夹，例如 `D:\壁纸整理`。
3. 点击“预览处理效果”，左侧显示原图与红框，右侧显示修复结果。默认检查左右下角的白色标识和用户名，只修补候选笔画及周围阴影。未检出、图片过小或两侧均被检出时原样归档。关闭“自动识别”可调整右下角矩形的宽、高及边距，手动模式会修补整个红框。
4. 点击“开始批量处理”。可勾选同时打包 ZIP；不勾选“去水印”时只整理原图。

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

可在归档器点击“下载 / 检查 LaMa”，或在空间壁纸工作台的“模型管理”中下载约 93 MB 的 LaMa 权重。两个程序共用用户模型缓存，支持暂停续传及 SHA-256 校验。图片在本机处理，下载模型无需上传照片。未安装或推理失败时使用 OpenCV Telea。预览、批量日志和处理清单均注明实际算法或跳过原因。

自动识别依据白字对比度和布局，不读取用户名文本。浅色衣物、复杂纹理可能误判，建议先抽查预览。修补不能保证还原遮挡细节。

原文件与 ZIP 保留。修复后按原分辨率保存 PNG（文件可能比 JPEG 大），保留透明通道和存在的 ICC 配置；仅整理时原样复制图片字节。结果不复制原 EXIF，日期来源在处理清单中保留。输出文件名增加内容摘要，避免同名覆盖；重复执行会跳过相同结果。停止后保留已完成图片与清单，未完成的 ZIP 不保留。动图、多页 TIFF、超过 60 MB 或 4000 万像素的图片列为失败，不中断其他图片。ZIP 仅包含本次成功整理或已存在的图片及本次处理清单。

## 启动与构建桌面归档器

目标画质为「微博点击查看大图后的图片」。导出中的「查看大图候选」表示按该目标选取的候选资源，实际下载结果可通过图片质量分类和资源链接核对。

需要 Python 3.10+（含 Tkinter）。在项目根目录打开 PowerShell：

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe desktop_app.py
```

程序默认打开“本地图片整理”。要按账号归档，切换到“微博数据归档”，填写微博主页链接或数字 UID，选择日期及保存目录。默认输出到程序所在目录的 `output`。可以选择浏览器保存的数据文件，先点“检查数据 / 探测”，再按需开始归档。详情 HTML 导入用于补图，需要已有对应帖子的归档记录。

```powershell
# 离线测试，使用模拟数据
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v

# 先测试，再在 dist 下生成 Windows EXE
.\.venv\Scripts\python.exe build.py
```

构建后双击 `start.cmd` 启动。需要复现构建环境时，可用 `requirements-lock.txt` 安装锁定版本。

`archiver.py` 是归档引擎与命令行入口，`desktop_app.py` 是桌面界面，`webpage_import.py` 解析保存的详情页，`tests/` 存放离线测试。使用命令行时，把 `config.json` 复制为 `config.local.json`，填写账号后用 `archiver.py --config config.local.json --probe` 检查配置和接口。该命令会联网，但不下载图片。

本地设置、归档目录、构建产物和虚拟环境由 Git 忽略。
