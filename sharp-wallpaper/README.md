# SHARP 空间壁纸生成器

把一张 JPG 或 PNG 转成可随鼠标移动产生视差的 Wallpaper Engine 网页壁纸。照片在制作端本地重建，导出的项目可复制到另一台电脑播放。本文按当前源码说明操作；`v1.0.0` 的便携包提供模型管理，裁切和画布设置在该标签之后加入。[项目首页](../README.md) · [已发布版本](https://github.com/Saturday-365/Wallpaper-Project/releases)

## Qt 制作界面

这是 Windows 源码原型。只想试裁切时，安装 Qt 和 Pillow 即可。要实际导出壁纸，还需要 Node.js、本仓库的 SHARP 推理环境和模型。全新工作目录可按下文“从源码构建”一节配置；已能用本仓库原版生成器导出的电脑可直接复用推理环境。

在仓库根目录打开 PowerShell，用 64 位 Python 3.12 安装一次界面依赖。

```powershell
python -m venv output/sharp-qt-env
.\output\sharp-qt-env\Scripts\python.exe -m pip install "PySide6-Essentials>=6.7,<7" "Pillow>=10,<13"
```

### 从照片到壁纸

工作台顶部有“制作壁纸”“模型管理”和“导入指南”三个标签，绿色下划线标出当前页。即使 Windows 使用深色配色，工作台仍使用浅色界面。展开裁切比例、画布档位或导出格式时，当前选项以深绿底白字显示；也可用方向键移动，按 Enter 确认或 Esc 收起列表。

1. 双击仓库里的 [start-qt.cmd](start-qt.cmd)，将一张 JPG 或 PNG 拖到左侧画布，或点击“选择照片…”。
2. 选择“自由裁切”或固定比例，例如 16:9、16:10、4:3。拖动框内可移动选区，拖动四角可调整尺寸；按住 `Shift` 拖动可重新框选。“恢复全图”会清除本次裁切。滚轮和“适应窗口”只调整预览倍率，右侧“选区”显示实际用于导出的原图像素尺寸。
3. 选择画布像素上限（默认 1080p）。例如，4:3 选区为 1780 × 1335 时，选择“原图像素”会得到 2,376,300 像素的有效上限；实际播放尺寸还取决于窗口和显卡。
4. 选择项目文件夹或 ZIP，确认保存位置，点击“生成并导出”。首次使用会读取原版生成器记住的目录，若没有记录则使用“图片”目录下的“空间壁纸”。成功后会记住本次目录、画布档位和导出格式。打开“导入指南”可定位上次导出的作品和 Wallpaper Engine 的本地项目目录。ZIP 需先全部解压。

### 模型和启动问题

打开 Qt 的“模型管理”即可从苹果下载约 2.81 GB 的模型。点击“暂停下载”或关闭窗口会保留已写入的部分，下次可继续。下载完成后会校验文件大小和 SHA-256，通过后切回“制作壁纸”即可导出。

工作台启动时在后台依次检查环境变量 `SHARP_WALLPAPER_MODEL` 指向的文件、运行库的 `sharp.pt` 和当前用户的模型目录，采用首个校验通过的模型。“正在使用”显示实际路径。若已手动放入权重，可点击“重新检查”。

| 在哪里找 | 内容 |
| --- | --- |
| `%LOCALAPPDATA%\SharpWallpaper\models\` | Qt 和原版共用的下载模型。`.part` 文件保存可续传的下载进度。 |
| `%LOCALAPPDATA%\SharpWallpaper\settings.ini` | 上次成功导出的目录、画布档位、格式和作品路径。 |
| `%LOCALAPPDATA%\SharpWallpaper\cache\matplotlib\` | 推理时使用的默认 Matplotlib 缓存。 |

若双击后看不到窗口，可从仓库根目录运行下面的命令查看启动错误。提示找不到 `PySide6` 或 `PIL` 时，使用本节的安装命令补齐界面环境。若窗口能打开，但导出时提示“无法启动 SHARP 推理环境”，请检查 `output\sharp-runtime\venv\Scripts\python.exe` 是否存在。

```powershell
.\output\sharp-qt-env\Scripts\python.exe .\sharp-wallpaper\qt_prototype.py
```

开发者可在 Windows 的仓库根目录执行以下离线测试，核对断点续传、错误分段响应、服务器返回完整文件以及 SHA-256 校验失败时的处理。

```powershell
.\output\sharp-qt-env\Scripts\python.exe -m unittest discover -s sharp-wallpaper/tests -v
```

## 换电脑使用（Windows x64 便携包）

**按需下载版**：将 `SharpWallpaper-Windows-x64-Lite.zip` 解压到可写目录并运行生成器。首次打开会显示“模型管理”，点击“下载模型”即可从苹果官方下载约 2.81 GB 的权重。下载支持取消和续传，SHA-256 校验成功后即可切到“制作壁纸”。下载的模型保存在 `%LOCALAPPDATA%\SharpWallpaper\models`，同一 Windows 用户可在更换软件目录或升级后继续使用。带模型的便携包也可直接识别包内权重。

将打包机 `dist` 目录里的 `SharpWallpaper-Windows-x64.zip` 复制到另一台 64 位 Windows 电脑。在资源管理器中选择“全部解压缩”，解压到可写的短路径（例如 `D:\SharpWallpaper`）。双击解压目录里的 **空间壁纸生成器.exe**，即可拖入照片、选择目录并导出。包内已包含 Python、Node.js、SHARP 模型及推理依赖，制作过程可离线运行。将成品用作桌面壁纸时，在播放电脑上安装 Wallpaper Engine。

## 用原版生成器制作壁纸

启动便携包中的 `空间壁纸生成器.exe`，或启动从源码构建的 `sharp-wallpaper\WallpaperGenerator.exe`。在“制作壁纸”中把一张 JPG 或 PNG 拖进预览框，也可点击预览框选择文件。

1. 点击“裁切照片…”，可自由框选，也可选择 16:9、16:10、4:3、21:9、3:2、1:1、3:4 或 9:16。选定比例后会自动框出该比例能保留的最大区域，可直接应用，也可在照片上按该比例重新拖框。窗口显示选区的实际像素尺寸。“应用裁切”会将选区用于封面和三维场景。“取消”保留上次应用的选区和比例，“恢复全图”会切回自由裁切。
2. 选择导出目录、格式和“画布像素上限”。可选 720p、1080p（默认）、1440p、4K 或“原图像素”。前四档按对应 16:9 分辨率的总像素数计算，横屏、竖屏和超宽屏都会保持播放窗口的比例。所有档位最高使用裁切后照片的总像素数。
3. 点击“生成并导出”。完成后可点“打开导出位置”选中成品。下次启动会记住上次成功使用的目录。

例如，2560 × 1440 的照片裁成 2304 × 1296 后，选“原图像素”，在同为 16:9 且物理像素充足的屏幕上可渲染到 2304 × 1296。在 1920 × 1080 的全屏窗口中会渲染到 1920 × 1080。实际画布也受显卡支持的尺寸限制。这个设置控制播放时的渲染清晰度，SHARP 仍以 1536 × 1536 的内部输入尺寸重建场景。

- **ZIP 压缩包**包含一个以照片命名的完整项目文件夹，解压后即可使用。
- **Wallpaper Engine 项目文件夹**含入口 `index.html`、三维场景、渲染脚本、封面和 `project.json`。可双击 HTML 离线预览，或将整个文件夹复制到 Wallpaper Engine 的 `projects/myprojects`。

## 导入 Wallpaper Engine

1. Qt 工作台导出成功后点击“打开导出位置”；原版生成器也可从“导入指南”打开该位置。如果导出的是 ZIP，先全部解压，找到直接包含 `project.json` 的作品文件夹。
2. 在“导入指南”中点击“打开 myprojects 文件夹”。若工作台未找到安装目录，可在 Steam 库中右键 Wallpaper Engine，选择“管理 → 浏览本地文件”，在工作台里选中该安装目录。复制整个作品文件夹后，最终路径应为 `wallpaper_engine\projects\myprojects\作品名\project.json`。
3. 在 Wallpaper Engine 的“已安装”中按照片文件名找到并应用壁纸，可在右侧调整“鼠标视差强度”。只想先看效果时，也可用支持 WebGL 2 的浏览器打开作品中的 `index.html`。

同名输出会自动添加编号。模型推理在制作端本地完成，播放端只需要 Wallpaper Engine。

## 从源码构建（Windows x64）

安装 64 位 Python 3.12、Git 和 Node.js，在仓库根目录使用 PowerShell 执行以下命令。界面构建脚本调用 Windows 的 .NET Framework 4.x C# 编译器。最后一条命令生成 `sharp-wallpaper\WallpaperGenerator.exe`。制作端首次运行可在“模型管理”下载权重；若要构建自带模型的离线包，请先将官方权重保存为 `output\sharp-runtime\sharp.pt`。

```powershell
$runtime = "output/sharp-runtime"
py -3.12 -m venv "$runtime/venv"
git clone --depth 1 https://github.com/apple/ml-sharp.git "$runtime/source/ml-sharp-main"
& "$runtime/venv/Scripts/python.exe" -m pip install "$runtime/source/ml-sharp-main"
.\sharp-wallpaper\build-app.ps1
```

### 命令行导出照片

以下示例从转正后的原图左上角向右 128、向下 72 像素处，取宽 2304、高 1296 的区域。请使用能容纳该选区的照片。命令行默认读取 `output/sharp-runtime/sharp.pt`。如果模型是通过界面下载的，先将 `SHARP_WALLPAPER_MODEL` 指向已下载的文件，如下所示。

```powershell
$env:SHARP_WALLPAPER_MODEL = "$env:LOCALAPPDATA\SharpWallpaper\models\sharp_2572gikvuh.pt"
.\output\sharp-runtime\venv\Scripts\python.exe sharp-wallpaper/export_wallpaper.py "D:\照片\示例.jpg" "D:\壁纸" folder --crop 128 72 2304 1296 --quality original
```

导出格式可选 `folder` 或 `zip`；省略 `--crop` 会使用全图。`--quality` 支持 `720p`、`1080p`（默认）、`1440p`、`4k`、`original`。

### 构建便携包

在配置好上述环境的电脑上运行。打包脚本首次运行会下载匹配版本的嵌入式 Python 和 Node.js 许可文件，生成的 ZIP 位于仓库的 `dist` 目录。

```powershell
# 按需下载版
.\output\sharp-runtime\venv\Scripts\python.exe sharp-wallpaper/build-portable.py --without-model

# 自带模型版（如果已有 output/sharp-runtime/sharp.pt，可跳过下载）
curl.exe -fL https://ml-site.cdn-apple.com/models/sharp/sharp_2572gikvuh.pt -o output/sharp-runtime/sharp.pt
.\output\sharp-runtime\venv\Scripts\python.exe sharp-wallpaper/build-portable.py
```

## 庭院研究样片

这是一个观察单图重建和小幅平移视差的本地研究样片。鼠标移向两侧时，可以对照前景桌沿和远处砖墙的相对位移。把 Wallpaper Engine 的“鼠标视差强度”设为 0 可对照原始视角。

### 打开庭院样片

先按下节生成样片，再运行本目录的 `preview.cmd`，可在默认 Steam 安装路径打开 960 × 640 的 Wallpaper Engine 独立窗口。也可用支持 WebGL 2 的浏览器打开仓库中的 `output/sharp-trial/wallpaper/index.html`。Steam 库在其他位置时，可在 Wallpaper Engine 编辑器的“创建壁纸”入口选择打包后的 `index.html`。

### 从 PLY 制作样片

从仓库根目录运行，打包只依赖 Node.js，无需安装 npm 包。输出目录用于存放生成的网页壁纸文件。

```powershell
node sharp-wallpaper/build.mjs output/sharp-trial/courtyard.ply output/sharp-trial/wallpaper
```

示例输入来自社区 SHARP 演示的 [ETH3D 庭院预计算场景](https://huggingface.co/spaces/la1236567/ml-sharp/blob/main/assets/examples/ETH3D_courtyard_00000_0000-0001.ply)。重新下载时可核对 SHA-256 值 `282fe4719d2822ea66cf3ab02160ec6bc030c7a68bff8849033d679a9d522438`。示例 PLY 和生成的壁纸保存在仓库忽略的 `output/` 下。

## 换成自己的照片

在独立环境按苹果项目说明装好 `sharp`，将一张照片放在 `photos` 文件夹，然后从仓库根目录执行。第二条命令里的文件名换成实际生成的 PLY 名称。

```powershell
sharp predict -i photos -o output/my-sharp/ply
node sharp-wallpaper/build.mjs output/my-sharp/ply/照片名.ply output/my-sharp/wallpaper
.\sharp-wallpaper\preview.cmd "$PWD\output\my-sharp\wallpaper\project.json"
```

模型只在第一步使用。网页按 SHARP 写入的焦距和图像尺寸投影，以三维高斯椭圆渲染，按屏幕比例居中裁切。相机平移后仍沿原方向观察，画面稳定后暂停绘制。苹果的模型许可限定非商业科学研究和学术开发。[安装与推理说明](https://github.com/apple/ml-sharp) · [模型许可](https://github.com/apple/ml-sharp/blob/main/LICENSE_MODEL)
