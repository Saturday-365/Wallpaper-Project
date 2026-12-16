# Qt 空间壁纸工作台

把一张 JPG 或 PNG 转成可随鼠标移动产生视差的 Wallpaper Engine 网页壁纸。照片在制作端本地重建，导出的项目可复制到另一台电脑播放。桌面制作界面统一使用 Qt。安装包和便携版都支持在软件内下载模型。[项目首页](../README.md) · [v1.4.3 下载与更新说明](https://github.com/Saturday-365/Wallpaper-Project/releases/tag/v1.4.3)

## 安装与升级 Qt 工作台

| 拿到的文件 | 使用方法 |
| --- | --- |
| [SharpWallpaper-Qt-1.4.3-Windows-x64-Setup.exe](https://github.com/Saturday-365/Wallpaper-Project/releases/download/v1.4.3/SharpWallpaper-Qt-1.4.3-Windows-x64-Setup.exe) | 在 Windows x64 上运行安装向导，按当前用户安装。完成后从开始菜单打开“空间壁纸工作台”。 |
| [SharpWallpaper-Qt-1.4.3-Windows-x64-Lite.zip](https://github.com/Saturday-365/Wallpaper-Project/releases/download/v1.4.3/SharpWallpaper-Qt-1.4.3-Windows-x64-Lite.zip) | 全部解压到单独目录，双击里面的“空间壁纸工作台.exe”。搬到另一台电脑时复制整个目录。 |

两种包均自带 Python、Node.js、Qt 和 CPU 推理依赖。打开“模型管理”检查本机模型；若尚未安装，点击“下载模型”，校验完成后即可离线制作。播放端只需 Wallpaper Engine 和导出的作品。

升级前先关闭工作台，再运行新版安装包。默认程序位置为 `%LOCALAPPDATA%\Programs\SharpWallpaperQt`，模型和设置单独存放在 `%LOCALAPPDATA%\SharpWallpaper`。可从 Windows“已安装的应用”卸载程序。使用默认路径时，升级和卸载都会保留下载的模型、导出设置及用户作品。

## Qt 制作界面

v1.4.3 支持按作品原比例预览壁纸。新导出的作品可以在 Wallpaper Engine 中调节颗粒抑制和原图纹理。

### 从照片到壁纸

1. 打开“空间壁纸工作台”（源码版可双击 [start-qt.cmd](start-qt.cmd)），将一张 JPG 或 PNG 拖到左侧画布，或点击“选择照片…”。
2. 选择“自由裁切”或固定比例，例如 16:9、16:10、4:3。拖动框内可移动选区，拖动四角可调整尺寸；按住 `Shift` 拖动可重新框选。“恢复全图”会清除本次裁切。滚轮和“适应窗口”只调整预览倍率，右侧“选区”显示实际用于导出的原图像素尺寸。
3. 选择画布像素上限（默认 1080p）。例如，4:3 选区为 1780 × 1335 时，选择“原图像素”会得到 2,376,300 像素的有效上限；实际播放尺寸还取决于窗口和显卡。
4. 在“导出设置”中确认“壁纸名称”，默认取照片文件名并去掉扩展名。可选填“固定后缀”，例如照片为 `庭院.jpg`、后缀为 `收藏` 时，“导出为”会显示 `庭院-收藏`。后缀自动保存，即使未选择照片或未导出就关闭软件，下次打开时仍会保留。清空后也会记住。作品标题、项目文件夹和 ZIP 都使用组合后的名称，同一目录下遇到重名会自动编号。
5. 选择项目文件夹或 ZIP，确认保存位置，点击“生成并导出”。成功后工作台会记住本次目录、画布档位和导出格式。

导出期间，窗口底部显示当前阶段和完成百分比。开始时显示“正在估算完成时间”，随后按本次处理速度更新预计完成的本地时刻。进度会随已完成的深度估计层和写入压缩包的数据量推进。制作页右上角的“打开导出位置”在首次成功导出后启用。换一张照片时，仍可通过这个按钮找到上次导出的作品。旁边的“打开 myprojects”可直接定位 Wallpaper Engine 的本地项目目录。

### 壁纸预览

切到“制作壁纸”右侧的“壁纸预览”。导出完成后首次切入会载入刚制作的作品，也可在右侧选择项目文件夹、`project.json`、`index.html` 或导出的 ZIP。ZIP 可直接预览。移动左侧画面中的鼠标可查看视差，右侧显示作品名称、场景尺寸、画布像素上限和高斯点数。拖动“鼠标视差强度”可调整本次预览的效果，设为 0 可查看正视画面。

在右侧切换“静态原图”和“视差动画”，可比较照片与重建效果。这里的选择只影响工作台预览。旧作品可继续预览三维场景，缺少原图时静态选项会变灰。预览无需下载 SHARP 模型，视差动画需要支持 OpenGL 3.3 的图形环境。

两种预览默认按作品的原始宽高比居中显示。调整窗口大小只会改变画面大小和深绿色留边，不会额外裁掉画面。预览框和画面保留圆角，鼠标移到留边时视差回到正中。视差动画沿用播放器固定的 4% 放大余量，避免移动时露出空边。

从 1.5.2 起，勾选“按屏幕比例预览”可按工作台所在显示器的宽高比查看铺满效果。拖动顶部的“显示区域”滑块选择保留哪一部分画面，点击“居中”恢复到 50%。作品与屏幕等比时滑块变灰。取消勾选即可回到原比例预览。工作台只做试看，不写回作品。要在桌面上使用同一取景，请在 Wallpaper Engine 中设置相同的百分比。

静态预览会根据窗口大小和屏幕缩放比例平滑缩小原图，减少大图在小窗口中出现的颗粒。升级后直接打开原有作品即可，无需重新导出。工作台预览的留边和圆角不会写入作品，Wallpaper Engine 仍按屏幕比例铺满。

“颗粒抑制”根据画布上的采样间距扩大较小的高斯点，并按面积变化降低不透明度。对比时可将“鼠标视差强度”和“原图纹理”设为 0，再调节“颗粒抑制”。新作品默认 60%。较高的数值会让背景更平滑，也可能柔化睫毛、发丝等细节。预览旧作品时，未提供的参数从 0 开始，调整不会写回作品。

从 1.3.4 起，开启颗粒抑制时，工作台和新版壁纸会在支持的设备上使用半精度浮点缓冲，减少颜色逐层叠加时的取整误差。画布超过 4K 像素总量或缓冲不可用时自动回退。关闭颗粒抑制可恢复普通混合并节省显存。

从 1.5.0 起，工作台和新导出的壁纸在融合原图纹理前会检查遮挡。鼠标侧移时，头发、人物或建筑背后新露出的背景会减少对前景颜色的采样，降低轮廓残影。原图纹理默认仍为 80%。单张照片没有记录被遮住的背景，深度估计不准时仍可能出现重影。可先降低“鼠标视差强度”，再降低“原图纹理”。

1.5.1 增加自适应纹理融合。当前后景在同一位置重叠时，视角偏移越大，轮廓附近使用的原图纹理越少。深度稳定的区域保留更多原片细节，视角回到正中时平滑恢复。仍用“原图纹理”滑块控制整体强度，设为 0 可关闭。工作台预览和新导出的网页壁纸共用此算法。

1.5.3 将原片颜色和亮度细节分开处理。利用照片纹理已有的不同分辨率层级提取亮度变化，在深度稳定的位置减弱微小颗粒，适度增强发丝、睫毛等中等对比度的细节。强对比边缘和遮挡交界处不额外增强。开启此功能会增加一次纹理采样，移动时的渲染开销会略有上升。

1.5.4 降低了开启“原图纹理”时的渲染开销。每帧只计算一次照片的采样层级。原图细节被遮挡或无需增强时，跳过额外的亮度采样。画布像素上限、视差幅度和纹理默认强度保持不变。

1.5.5 针对头发、人物和建筑等高反差轮廓减少重影。在前后景深度混杂、原片颜色又与场景明显不同的位置，视差拉开时会更快地淡出容易错位的纹理。回到正中恢复原有细节。

工作台可以直接预览包含原图的旧作品。若“原图纹理”为 0，请调高后再对比。要在 Wallpaper Engine 中使用新的纹理处理，请用源照片重新导出。无需下载新模型。

工作台直接从静态照片生成预览纹理。网页通过 `texture.js` 加载最长边 4096 像素的 JPEG 纹理，无需联网。两者可能有轻微的采样和压缩差异。静态原图仍保留裁切后的完整分辨率。复制作品时请保留所有文件，包括照片和纹理。

### 模型和启动问题

打开 Qt 的“模型管理”即可从苹果下载约 2.81 GB 的模型。点击“暂停下载”或关闭窗口会保留已写入的部分，下次可继续。下载完成后会校验文件大小和 SHA-256，通过后切回“制作壁纸”即可导出。

工作台启动时在后台依次检查环境变量 `SHARP_WALLPAPER_MODEL` 指向的文件、运行库的 `sharp.pt` 和当前用户的模型目录，采用首个校验通过的模型。“正在使用”显示实际路径。若已手动放入权重，可点击“重新检查”。

| 在哪里找 | 内容 |
| --- | --- |
| `%LOCALAPPDATA%\SharpWallpaper\models\` | 工作台下载的模型，升级后可继续使用。`.part` 文件保存可续传的下载进度。 |
| `%LOCALAPPDATA%\SharpWallpaper\settings.ini` | 固定后缀，以及上次成功导出的目录、画布档位、格式和作品路径。 |
| `%LOCALAPPDATA%\SharpWallpaper\cache\matplotlib\` | 推理时使用的默认 Matplotlib 缓存。 |

### 画布与导出文件

例如，2560 × 1440 的照片裁成 2304 × 1296 后，选“原图像素”，在同为 16:9 且物理像素充足的屏幕上可渲染到 2304 × 1296。在 1920 × 1080 的全屏窗口中会渲染到 1920 × 1080。实际画布也受显卡支持的尺寸限制。这个设置控制播放时的渲染清晰度，SHARP 仍以 1536 × 1536 的内部输入尺寸重建场景。

- **ZIP 压缩包**包含一个以壁纸名称命名的完整项目文件夹，解压后即可导入 Wallpaper Engine。
- **Wallpaper Engine 项目文件夹**含入口 `index.html`、三维场景、渲染脚本、封面和 `project.json`。可双击 HTML 离线预览，或将整个文件夹复制到 Wallpaper Engine 的 `projects/myprojects`。

## 导入 Wallpaper Engine

1. 工作台导出成功后点击“打开导出位置”。如果导出的是 ZIP，先全部解压，找到直接包含 `project.json` 的作品文件夹。
2. 在“制作壁纸”右上角点击“打开 myprojects”，或使用“导入指南”中的同一入口。若工作台未找到安装目录，可在 Steam 库中右键 Wallpaper Engine，选择“管理 → 浏览本地文件”，在工作台里选中该安装目录。复制整个作品文件夹后，最终路径应为 `wallpaper_engine\projects\myprojects\作品名\project.json`。
3. 在 Wallpaper Engine 的“已安装”中按壁纸名称找到并应用壁纸。在右侧属性的“显示模式”中选择“视差动画”或“静态原图”，切换后即时生效。

默认使用“视差动画”，可调整“鼠标视差强度”。选择“静态原图”后，播放器暂停三维绘制，按屏幕比例铺满照片。新作品中的 `original.png` 保留转正和裁切后的实际像素尺寸，独立于三维画布像素上限。复制或分享作品时，这张图片也随项目一起提供。用旧版本导出的作品需从源照片重新制作才能使用双模式。

使用 1.5.2 及以上版本导出的壁纸，在右侧属性里拖动“显示区域”即可取景。两种显示模式共用该位置，调节时不会改变鼠标视差强度或裁切原图。

| 作品与屏幕的宽高比 | 0% | 50%（默认） | 100% |
| --- | --- | --- | --- |
| 作品更宽 | 靠左 | 居中 | 靠右 |
| 作品更窄或更高 | 靠上 | 居中 | 靠下 |
| 宽高比相同 | 无需移动 | 无需移动 | 无需移动 |

当前源码与本地构建为 1.5.5。旧作品使用自带的播放器，若要在 Wallpaper Engine 中使用“显示区域”，请用源照片重新导出。使用 1.4.0 及以上版本导出的作品，在“视差动画”下还可调整以下三项。

| 参数 | 默认值 | 调节建议 |
| --- | --- | --- |
| 鼠标视差强度 | 50% | 数值越大，前后景移动越明显。设为 0 后移动鼠标不会触发重绘。 |
| 颗粒抑制 | 60% | 背景颗粒明显时调高，发丝偏软时调低。 |
| 原图纹理 | 80% | 调高可补充原片细节。设为 0 可关闭纹理融合并释放纹理显存。 |

开启原图纹理后，播放器根据场景生成一张原视角深度图，最长边不超过 2048 像素。1.5.1 会一并记录逆深度的平方，用于估算同一位置的深度差异。1920 × 1080 的深度图约占 16 MiB 显存，比 1.5.0 多约 8 MiB。移动鼠标时复用深度图，调整颗粒抑制后重新绘制。显卡不支持所需的半精度深度图或分配失败时，自动使用高斯场景。关闭原图纹理会释放照片纹理和深度图。切换到静态原图还会释放高精度混合缓冲。

同名输出会自动添加编号。模型推理在制作端本地完成，播放端只需要 Wallpaper Engine。

## 从源码构建（Windows x64）

安装 64 位 Python 3.12、Git 和 Node.js，在仓库根目录打开 PowerShell。先安装 Qt 界面依赖，再配置推理环境，最后启动工作台。

```powershell
py -3.12 -m venv output/sharp-qt-env
.\output\sharp-qt-env\Scripts\python.exe -m pip install "PySide6-Essentials>=6.7,<7" "Pillow>=10,<13"

$runtime = "output/sharp-runtime"
py -3.12 -m venv "$runtime/venv"
git clone --depth 1 https://github.com/apple/ml-sharp.git "$runtime/source/ml-sharp-main"
& "$runtime/venv/Scripts/python.exe" -m pip install "$runtime/source/ml-sharp-main"
.\sharp-wallpaper\start-qt.cmd
```

若双击后看不到窗口，可从仓库根目录运行下面的命令查看启动错误。提示找不到 `PySide6` 或 `PIL` 时，使用上方安装界面依赖的命令补齐界面环境。若窗口能打开，但导出时提示“无法启动 SHARP 推理环境”，请检查 `output\sharp-runtime\venv\Scripts\python.exe` 是否存在。

```powershell
.\output\sharp-qt-env\Scripts\python.exe .\sharp-wallpaper\qt_prototype.py
```

以下离线测试覆盖固定后缀的保存与清空、模型下载、导出进度和完成时刻估算，也会检查导出失败时的进度。

```powershell
.\output\sharp-qt-env\Scripts\python.exe -m unittest discover -s sharp-wallpaper/tests -v
node --test sharp-wallpaper/tests/viewer.test.cjs
```

### 命令行导出照片

以下示例从转正后的原图左上角向右 128、向下 72 像素处，取宽 2304、高 1296 的区域。请使用能容纳该选区的照片。命令行默认读取 `output/sharp-runtime/sharp.pt`。如果模型是通过界面下载的，先将 `SHARP_WALLPAPER_MODEL` 指向已下载的文件，如下所示。

```powershell
$env:SHARP_WALLPAPER_MODEL = "$env:LOCALAPPDATA\SharpWallpaper\models\sharp_2572gikvuh.pt"
.\output\sharp-runtime\venv\Scripts\python.exe sharp-wallpaper/export_wallpaper.py "D:\照片\示例.jpg" "D:\壁纸" folder --crop 128 72 2304 1296 --quality original
```

导出格式可选 `folder` 或 `zip`。使用 `--name "我的壁纸"` 可指定作品名称，省略时使用照片名称。省略 `--crop` 会使用全图。`--quality` 支持 `720p`、`1080p`（默认）、`1440p`、`4k`、`original`。

### 构建 Qt 安装包和便携 ZIP

在 Windows x64 打包机配置好上文的 SHARP 环境和 Qt 环境后，安装 Inno Setup 6（推荐 6.7.3）。打包脚本从 PATH 或默认安装目录查找 `ISCC.exe`，自定义位置可通过环境变量 `ISCC` 指定。在仓库根目录执行：

```powershell
.\output\sharp-runtime\venv\Scripts\python.exe sharp-wallpaper/build-qt-release.py --version 1.5.5
```

脚本将运行库、Windows Qt 平台插件和应用源码组装到同一个临时发布目录，再生成安装包和 ZIP 到 `dist`。两者均按需下载模型。首次构建会缓存嵌入式 Python、安装向导中文翻译和依赖许可文件。新版本使用同一安装标识，并通过 `--version` 同步设置安装包、启动器和产物文件名的版本。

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
