using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

namespace SharpWallpaper
{
    public sealed class GeneratorForm : Form
    {
        readonly string app = Path.GetDirectoryName(typeof(GeneratorForm).Assembly.Location);
        readonly string runtime;
        readonly string preference;
        readonly ModelPage modelPage;
        readonly PictureBox photoPreview = new PictureBox();
        readonly Label prompt = new Label();
        readonly Label fileName = new Label();
        readonly TextBox destination = new TextBox();
        readonly ComboBox format = new ComboBox();
        readonly ComboBox quality = new ComboBox();
        readonly Button cropButton = new Button();
        static readonly string[] QualityValues = { "720p", "1080p", "1440p", "4k", "original" };
        Bitmap sourcePreview;
        Size sourceSize;
        Rectangle crop;
        Size cropAspect;
        readonly Label status = new Label();
        readonly ProgressBar progress = new ProgressBar();
        readonly Button generate = new Button();
        readonly Button open = new Button();
        readonly Panel drop = new Panel();
        readonly Button browseFolder = new Button();
        readonly Button guideOpen = new Button();
        string photo, lastResult;
        bool busy, closeAfterExport;

        public GeneratorForm()
        {
            // 便携版随程序携带运行库，源码版使用项目中已配置的环境。
            var bundled = Path.Combine(app, "runtime");
            bool portable = Directory.Exists(bundled);
            runtime = portable ? bundled : Path.GetFullPath(Path.Combine(app, "..", "output", "sharp-runtime"));
            preference = Path.Combine(runtime, "export-directory.txt");
            Text = "空间壁纸生成器";
            Font = new Font("Microsoft YaHei UI", 10);
            AutoScaleMode = AutoScaleMode.Dpi;
            ClientSize = new Size(640, 590);
            MinimumSize = new Size(610, 580);
            StartPosition = FormStartPosition.CenterScreen;

            var layout = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(20),
                ColumnCount = 1, RowCount = 12 };
            foreach (float height in new float[] {34, 0, 38, 26, 38, 26, 38, 26, 38, 30, 12, 47})
                layout.RowStyles.Add(height == 0 ? new RowStyle(SizeType.Percent, 100) : new RowStyle(SizeType.Absolute, height));
            var tabs = new TabControl { Dock = DockStyle.Fill };
            var makePage = new TabPage("制作壁纸");
            var guidePage = new TabPage("导入指南") { AutoScroll = true };
            makePage.Controls.Add(layout);
            BuildImportGuide(guidePage);
            tabs.TabPages.Add(makePage);
            tabs.TabPages.Add(guidePage);
            modelPage = new ModelPage(runtime);
            tabs.TabPages.Add(modelPage);
            Shown += async delegate {
                if (!modelPage.HasCandidate) tabs.SelectedTab = modelPage;
                await modelPage.CheckLocalAsync();
            };
            tabs.SelectedIndexChanged += delegate { if (tabs.SelectedTab == guidePage) RefreshGuideLocation(); };
            Controls.Add(tabs);
            layout.Controls.Add(new Label { Text = "空间壁纸生成器", Dock = DockStyle.Fill,
                Font = new Font(Font, FontStyle.Bold), TextAlign = ContentAlignment.MiddleLeft }, 0, 0);
            drop.Dock = DockStyle.Fill;
            drop.BackColor = Color.FromArgb(232, 239, 242);
            drop.Cursor = Cursors.Hand;
            photoPreview.Dock = DockStyle.Fill;
            photoPreview.SizeMode = PictureBoxSizeMode.Zoom;
            prompt.Text = "将一张照片拖到这里，或点击选择\nJPG、PNG";
            prompt.Dock = DockStyle.Fill;
            prompt.TextAlign = ContentAlignment.MiddleCenter;
            drop.Controls.Add(photoPreview);
            drop.Controls.Add(prompt);
            prompt.BringToFront();
            // 子控件也接受投放，使选中照片后仍能直接拖入下一张。
            foreach (Control surface in new Control[] { drop, photoPreview, prompt })
            {
                surface.AllowDrop = true;
                surface.DragEnter += DragPhoto;
                surface.DragDrop += DropPhoto;
                surface.Click += delegate { ChoosePhoto(); };
            }
            layout.Controls.Add(drop, 0, 1);
            fileName.Text = "尚未选择照片";
            fileName.Dock = DockStyle.Fill;
            fileName.AutoEllipsis = true;
            fileName.TextAlign = ContentAlignment.MiddleLeft;
            fileName.UseMnemonic = false;
            var photoRow = new Panel { Dock = DockStyle.Fill };
            cropButton.Text = "裁切照片…";
            cropButton.Dock = DockStyle.Right;
            cropButton.Width = 102;
            cropButton.Enabled = false;
            cropButton.Click += delegate {
                using (var dialog = new CropDialog(sourcePreview, sourceSize, crop, cropAspect))
                    if (dialog.ShowDialog(this) == DialogResult.OK) {
                        crop = dialog.Selection;
                        cropAspect = dialog.AspectUnit;
                        RefreshPhoto();
                    }
            };
            photoRow.Controls.Add(fileName);
            photoRow.Controls.Add(cropButton);
            layout.Controls.Add(photoRow, 0, 2);
            layout.Controls.Add(FieldLabel("导出到"), 0, 3);

            var folderRow = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, Margin = Padding.Empty };
            folderRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            folderRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 98));
            destination.Dock = DockStyle.Fill;
            destination.Text = portable ? Path.Combine(app, "导出的壁纸")
                : Path.GetFullPath(Path.Combine(app, "..", "output", "导出的壁纸"));
            try { if (File.Exists(preference)) destination.Text = File.ReadAllText(preference); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            browseFolder.Text = "选择文件夹";
            browseFolder.Dock = DockStyle.Fill;
            browseFolder.Click += delegate {
                using (var dialog = new FolderBrowserDialog { Description = "选择壁纸导出目录", SelectedPath = destination.Text })
                    if (dialog.ShowDialog(this) == DialogResult.OK) destination.Text = dialog.SelectedPath;
            };
            folderRow.Controls.Add(destination, 0, 0);
            folderRow.Controls.Add(browseFolder, 1, 0);
            layout.Controls.Add(folderRow, 0, 4);
            layout.Controls.Add(FieldLabel("导出格式"), 0, 5);
            format.Dock = DockStyle.Fill;
            format.DropDownStyle = ComboBoxStyle.DropDownList;
            format.Items.AddRange(new object[] { "ZIP 压缩包", "Wallpaper Engine 项目文件夹" });
            format.SelectedIndex = 0;
            layout.Controls.Add(format, 0, 6);
            layout.Controls.Add(FieldLabel("画布像素上限"), 0, 7);
            quality.Dock = DockStyle.Fill;
            quality.DropDownStyle = ComboBoxStyle.DropDownList;
            quality.Items.AddRange(new object[] { "720p · 约 92 万像素", "1080p · 约 207 万像素",
                "1440p · 约 369 万像素", "4K · 约 829 万像素", "原图像素（按裁切后的尺寸）" });
            quality.SelectedIndex = 1;
            layout.Controls.Add(quality, 0, 8);
            status.Dock = DockStyle.Fill;
            status.AutoEllipsis = true;
            status.TextAlign = ContentAlignment.MiddleLeft;
            layout.Controls.Add(status, 0, 9);
            progress.Dock = DockStyle.Fill;
            layout.Controls.Add(progress, 0, 10);
            var actions = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.RightToLeft };
            generate.Text = "生成并导出";
            open.Text = "打开导出位置";
            foreach (Button button in new[] { generate, open })
            {
                button.Size = new Size(132, 35);
                actions.Controls.Add(button);
            }
            generate.Enabled = open.Enabled = false;
            generate.Click += async delegate { await GenerateAsync(); };
            open.Click += delegate { ShowExportLocation(); };
            layout.Controls.Add(actions, 0, 11);
            FormClosed += delegate {
                if (sourcePreview != null) sourcePreview.Dispose();
                if (photoPreview.Image != null) photoPreview.Image.Dispose();
            };
            FormClosing += delegate(object sender, FormClosingEventArgs e) {
                if (!busy || e.CloseReason != CloseReason.UserClosing) return;
                e.Cancel = true;
                if (MessageBox.Show(this, "生成仍在进行。要隐藏窗口并在导出完成后退出吗？", Text,
                    MessageBoxButtons.YesNo) == DialogResult.Yes) { closeAfterExport = true; Hide(); }
            };
        }

        static Label FieldLabel(string text)
        {
            return new Label { Text = text, Dock = DockStyle.Fill, TextAlign = ContentAlignment.BottomLeft };
        }

        void BuildImportGuide(TabPage page)
        {
            var guide = new TableLayoutPanel { Dock = DockStyle.Top, AutoSize = true,
                ColumnCount = 1, Padding = new Padding(18, 8, 18, 14) };
            guide.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            page.Controls.Add(guide);
            AddGuideStep(guide, "1　找到导出的作品",
                "ZIP 压缩包：右键点击 ZIP，选择“全部解压缩”。打开解压目录，找到直接包含 project.json 的文件夹。\n" +
                "项目文件夹：打开导出位置，找到包含 project.json 的作品文件夹。");
            guideOpen.Text = "打开导出位置";
            guideOpen.AutoSize = true;
            guideOpen.Click += delegate { ShowExportLocation(); };
            guide.Controls.Add(guideOpen);

            AddGuideStep(guide, "2　复制整个作品文件夹",
                "把这个文件夹复制到 Wallpaper Engine 安装目录下的 projects\\myprojects。复制后，文件应位于 myprojects\\作品名\\project.json。");
            var projects = new Button { Text = "打开 myprojects 文件夹", AutoSize = true };
            projects.Click += delegate { ShowProjectsFolder(); };
            guide.Controls.Add(projects);

            AddGuideStep(guide, "3　在 Wallpaper Engine 中应用",
                "打开“已安装”，按作品名（照片文件名）找到壁纸，选中后应用。可在右侧调整“鼠标视差强度”。\n" +
                "如果列表中还没有作品，先核对上一步的目录层级，再重新启动 Wallpaper Engine。");
        }

        void AddGuideStep(TableLayoutPanel guide, string title, string body)
        {
            guide.Controls.Add(new Label { Text = title, Font = new Font(Font, FontStyle.Bold),
                AutoSize = true, Margin = new Padding(3, 12, 3, 3) });
            guide.Controls.Add(new Label { Text = body, Dock = DockStyle.Fill, AutoSize = true,
                Margin = new Padding(3, 0, 3, 5), UseMnemonic = false });
        }

        void RefreshGuideLocation()
        {
            guideOpen.Enabled = Directory.Exists(lastResult) || File.Exists(lastResult)
                || Directory.Exists(destination.Text.Trim());
        }

        void ShowExportLocation()
        {
            if (File.Exists(lastResult) || Directory.Exists(lastResult))
                Process.Start("explorer.exe", "/select," + Quote(lastResult));
            else if (Directory.Exists(destination.Text.Trim()))
                Process.Start("explorer.exe", Quote(Path.GetFullPath(destination.Text.Trim())));
            else
                MessageBox.Show(this, "导出位置已移动或尚未创建，请在“制作壁纸”中选择目录。", Text);
        }

        static string FindProjectsFolder()
        {
            // Steam 的卸载信息通常记录了游戏库中的实际安装位置。
            foreach (var view in new[] { RegistryView.Registry64, RegistryView.Registry32 })
                using (var machine = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, view))
                using (var key = machine.OpenSubKey(@"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 431960"))
                {
                    string install = key == null ? null : key.GetValue("InstallLocation") as string;
                    if (String.IsNullOrEmpty(install)) continue;
                    string projects = Path.Combine(install, "projects", "myprojects");
                    if (Directory.Exists(projects)) return projects;
                }
            return null;
        }

        void ShowProjectsFolder()
        {
            string projects = FindProjectsFolder();
            if (projects == null)
            {
                using (var dialog = new FolderBrowserDialog {
                    Description = "在 Steam 库中右键 Wallpaper Engine，选“管理 → 浏览本地文件”，然后在此选择该安装文件夹。",
                    ShowNewFolderButton = false })
                {
                    if (dialog.ShowDialog(this) != DialogResult.OK) return;
                    projects = Path.Combine(dialog.SelectedPath, "projects", "myprojects");
                    if (!Directory.Exists(projects))
                    {
                        MessageBox.Show(this, "所选目录下没有 projects\\myprojects，请选择 wallpaper_engine 安装文件夹。", Text);
                        return;
                    }
                }
            }
            Process.Start("explorer.exe", Quote(projects));
        }

        static bool Supported(string file)
        {
            string ext = Path.GetExtension(file).ToLowerInvariant();
            return File.Exists(file) && (ext == ".jpg" || ext == ".jpeg" || ext == ".png");
        }

        static string DroppedPhoto(IDataObject data)
        {
            var files = data.GetData(DataFormats.FileDrop) as string[];
            return files != null && files.Length == 1 && Supported(files[0]) ? files[0] : null;
        }

        void DragPhoto(object sender, DragEventArgs e)
        {
            e.Effect = !busy && DroppedPhoto(e.Data) != null ? DragDropEffects.Copy : DragDropEffects.None;
        }

        void DropPhoto(object sender, DragEventArgs e)
        {
            string file = DroppedPhoto(e.Data);
            if (!busy && file != null) SetPhoto(file);
        }

        void ChoosePhoto()
        {
            using (var dialog = new OpenFileDialog { Filter = "照片|*.jpg;*.jpeg;*.png", Title = "选择照片" })
                if (dialog.ShowDialog(this) == DialogResult.OK) SetPhoto(dialog.FileName);
        }

        void SetPhoto(string file)
        {
            try
            {
                // 保存缩略图并释放文件句柄，原照片不会被界面锁定。
                using (var source = Image.FromFile(file))
                {
                    const int orientationTag = 0x0112;
                    if (Array.IndexOf(source.PropertyIdList, orientationTag) >= 0)
                    {
                        var rotations = new[] { RotateFlipType.RotateNoneFlipNone, RotateFlipType.RotateNoneFlipX,
                            RotateFlipType.Rotate180FlipNone, RotateFlipType.Rotate180FlipX, RotateFlipType.Rotate90FlipX,
                            RotateFlipType.Rotate90FlipNone, RotateFlipType.Rotate270FlipX, RotateFlipType.Rotate270FlipNone };
                        int value = source.GetPropertyItem(orientationTag).Value[0];
                        if (value >= 1 && value <= 8) source.RotateFlip(rotations[value - 1]);
                    }
                    double scale = Math.Min(1.0, 1440.0 / Math.Max(source.Width, source.Height));
                    var thumb = new Bitmap(source, new Size(Math.Max(1, (int)(source.Width*scale)),
                        Math.Max(1, (int)(source.Height*scale))));
                    if (sourcePreview != null) sourcePreview.Dispose();
                    sourcePreview = thumb;
                    sourceSize = source.Size;
                    crop = new Rectangle(Point.Empty, sourceSize);
                    cropAspect = Size.Empty;
                }
                photo = file;
                RefreshPhoto();
                prompt.Visible = false;
                cropButton.Enabled = generate.Enabled = true;
                status.Text = "";
            }
            catch (Exception ex) { MessageBox.Show(this, "无法读取照片。\n" + ex.Message, Text); }
        }

        void RefreshPhoto()
        {
            double scale = Math.Min(1.0, 720.0 / Math.Max(crop.Width, crop.Height));
            var preview = new Bitmap(Math.Max(1, (int)(crop.Width*scale)), Math.Max(1, (int)(crop.Height*scale)));
            float sx = (float)sourcePreview.Width/sourceSize.Width, sy = (float)sourcePreview.Height/sourceSize.Height;
            using (var g = Graphics.FromImage(preview))
                g.DrawImage(sourcePreview, new Rectangle(Point.Empty, preview.Size),
                    new RectangleF(crop.X*sx, crop.Y*sy, crop.Width*sx, crop.Height*sy), GraphicsUnit.Pixel);
            var previous = photoPreview.Image;
            photoPreview.Image = preview;
            if (previous != null) previous.Dispose();
            fileName.Text = String.Format("{0}　{1} × {2}", Path.GetFileName(photo), crop.Width, crop.Height);
        }

        // Windows 路径不能含引号；结束引号前的反斜杠必须加倍。
        static string Quote(string path)
        {
            return "\"" + path + new string('\\', path.Length - path.TrimEnd('\\').Length) + "\"";
        }

        string RunExport(string input, string folder, string mode, string options, IProgress<string> updates)
        {
            string python = Path.Combine(runtime, "python", "python.exe");
            if (!File.Exists(python)) python = Path.Combine(runtime, "venv", "Scripts", "python.exe");
            if (!File.Exists(python)) throw new FileNotFoundException("未找到本机 SHARP 推理环境：" + python);
            var info = new ProcessStartInfo(python, "-X utf8 " + Quote(Path.Combine(app, "export_wallpaper.py")) + " "
                + Quote(input) + " " + Quote(folder) + " " + mode + options) {
                WorkingDirectory = app, UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardOutput = true, RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
            };
            info.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            info.EnvironmentVariables["SHARP_WALLPAPER_MODEL"] = modelPage.ModelPath;
            using (var child = Process.Start(info))
            {
                var errors = child.StandardError.ReadToEndAsync();
                string line, result = null;
                while ((line = child.StandardOutput.ReadLine()) != null)
                {
                    if (line.StartsWith("STAGE\t")) updates.Report(line.Substring(6));
                    if (line.StartsWith("RESULT\t")) result = line.Substring(7);
                }
                child.WaitForExit();
                string error = errors.GetAwaiter().GetResult().Trim();
                if (child.ExitCode != 0 || result == null)
                    throw new IOException(error.Length > 0 ? error : "生成程序已退出，未返回导出位置。");
                return result;
            }
        }

        async Task GenerateAsync()
        {
            if (busy || photo == null) return;
            if (modelPage.ModelPath == null) {
                ((TabControl)modelPage.Parent).SelectedTab = modelPage;
                return;
            }
            string folder;
            try {
                string raw = destination.Text.Trim();
                if (raw.Length == 0 || !Path.IsPathRooted(raw)) throw new ArgumentException("请选择完整的导出目录。");
                folder = Path.GetFullPath(raw);
            }
            catch (Exception ex) { MessageBox.Show(this, ex.Message, Text); return; }
            string input = photo, mode = format.SelectedIndex == 0 ? "zip" : "folder";
            string options = " --quality " + QualityValues[quality.SelectedIndex];
            if (crop != new Rectangle(Point.Empty, sourceSize))
                options += String.Format(System.Globalization.CultureInfo.InvariantCulture,
                    " --crop {0} {1} {2} {3}", crop.X, crop.Y, crop.Width, crop.Height);
            busy = true;
            quality.Enabled = cropButton.Enabled = false;
            drop.Enabled = destination.Enabled = format.Enabled = browseFolder.Enabled = generate.Enabled = open.Enabled = false;
            progress.Value = 0;
            progress.Style = ProgressBarStyle.Marquee;
            status.Text = "正在启动生成程序…";
            var updates = new Progress<string>(message => { if (busy) status.Text = message; });
            try
            {
                lastResult = await Task.Run(() => RunExport(input, folder, mode, options, updates));
                RefreshGuideLocation();
                status.Text = "已导出：" + Path.GetFileName(lastResult);
                try { File.WriteAllText(preference, folder); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
                progress.Value = 100;
            }
            catch (Exception ex)
            {
                status.Text = "生成失败，可修改后重试。";
                closeAfterExport = false;
                Show();
                MessageBox.Show(this, ex.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            finally
            {
                busy = false;
                quality.Enabled = cropButton.Enabled = true;
                progress.Style = ProgressBarStyle.Blocks;
                drop.Enabled = destination.Enabled = format.Enabled = browseFolder.Enabled = generate.Enabled = true;
                open.Enabled = lastResult != null;
                if (closeAfterExport) Close();
            }
        }

        [STAThread]
        public static void Main()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new GeneratorForm());
        }
    }
}
