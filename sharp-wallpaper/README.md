# SHARP 空间照片壁纸试验

## 换电脑使用（Windows x64 便携包）

**按需下载版**：将 `SharpWallpaper-Windows-x64-Lite.zip` 解压到可写目录并运行生成器。首次打开会显示“模型管理”，点击“下载模型”即可从苹果官方下载约 2.81 GB 的权重。下载支持取消和续传，SHA-256 校验成功后即可切到“制作壁纸”。下载的模型保存在 `%LOCALAPPDATA%\SharpWallpaper\models`，同一 Windows 用户可在更换软件目录或升级后继续使用。带模型的便携包也可直接识别包内权重。

将打包机 `dist` 目录里的 `SharpWallpaper-Windows-x64.zip` 复制到另一台 64 位 Windows 电脑。在资源管理器中选择“全部解压缩”，解压到可写的短路径（例如 `D:\SharpWallpaper`）。双击解压目录里的 **空间壁纸生成器.exe**，即可拖入照片、选择目录并导出。包内已包含 Python、Node.js、SHARP 模型及推理依赖，制作过程可离线运行。将成品用作桌面壁纸时，在播放电脑上安装 Wallpaper Engine。

如需重新制作便携包，从已配置好 SHARP 的打包机上执行 `.\output\sharp-runtime\venv\Scripts\python.exe .\sharp-wallpaper\build-portable.py`。脚本使用当前模型和依赖，并缓存匹配版本的官方嵌入式 Python 与 Node.js 许可文件。

为上述打包命令追加 `--without-model` 即可生成按需下载版。

## Windows 拖放生成器

双击本目录的 `WallpaperGenerator.exe`。把一张 JPG 或 PNG 拖进预览框，选择导出目录和格式，然后点击“生成并导出”。生成期间可以查看当前阶段，完成后点“打开导出位置”即可选中成品。下次启动会记住上次成功使用的目录。

- **ZIP 压缩包**包含一个以照片命名的完整项目文件夹，解压后即可使用。
- **Wallpaper Engine 项目文件夹**含入口 `index.html`、三维场景、渲染脚本、封面和 `project.json`。可双击 HTML 离线预览，或将整个文件夹复制到 Wallpaper Engine 的 `projects/myprojects`。

窗口顶部的“导入指南”可随时打开。按页面提示定位成品、打开 Wallpaper Engine 的本地项目目录，再到“已安装”中选择作品。切回“制作壁纸”可继续当前操作。

同名输出会自动添加编号。模型推理在制作端本地完成，播放端只需要 Wallpaper Engine。

生成器依赖本机 Node.js 及仓库下的 `output/sharp-runtime`。这台机器已经配好。若从源码在另一台 Windows 电脑上构建，可在安装好 Python 3.12、Git 和 Node.js 后，从仓库根目录运行以下 PowerShell 命令准备环境。模型权重约 2.8 GB。

```powershell
$runtime = "output/sharp-runtime"
python -m venv "$runtime/venv"
git clone --depth 1 https://github.com/apple/ml-sharp.git "$runtime/source/ml-sharp-main"
& "$runtime/venv/Scripts/python.exe" -m pip install "$runtime/source/ml-sharp-main"
curl.exe -fL https://ml-site.cdn-apple.com/models/sharp/sharp_2572gikvuh.pt -o "$runtime/sharp.pt"
.\sharp-wallpaper\build-app.ps1
```

## 庭院研究样片

这是一个观察单图重建和小幅平移视差的本地研究样片。鼠标移向两侧时，可以对照前景桌沿和远处砖墙的相对位移。把 Wallpaper Engine 的“鼠标视差强度”设为 0 可对照原始视角。

## 打开庭院样片

在本次工作区双击 `preview.cmd`，会打开 960 × 640 的 Wallpaper Engine 独立窗口。也可以双击 `../output/sharp-trial/wallpaper/index.html` 用支持 WebGL 2 的浏览器离线预览。Steam 库在其他位置时，可在 Wallpaper Engine 编辑器的“创建壁纸”入口选择打包后的 `index.html`。

## 从 PLY 制作样片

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
