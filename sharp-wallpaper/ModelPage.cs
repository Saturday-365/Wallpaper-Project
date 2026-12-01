using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Security.Cryptography;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace SharpWallpaper
{
    public sealed class ModelPage : TabPage
    {
        const long ModelSize = 2809738232L;
        const string Digest = "94211a75198c47f61fca7d739ba08a215418d8d398d48fddf023baccc24f073d";
        const string Url = "https://ml-site.cdn-apple.com/models/sharp/sharp_2572gikvuh.pt";
        readonly string bundled, cached;
        readonly Label state = new Label { AutoSize = true, Dock = DockStyle.Fill };
        readonly ProgressBar bar = new ProgressBar { Dock = DockStyle.Top, Maximum = 100 };
        readonly Button action = new Button { AutoSize = true, Text = "下载模型", Enabled = false };
        CancellationTokenSource transfer;
        public string ModelPath { get; private set; }

        public ModelPage(string runtime) : base("模型管理")
        {
            bundled = Path.Combine(runtime, "sharp.pt");
            cached = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "SharpWallpaper", "models", "sharp_2572gikvuh.pt");
            AutoScroll = true;
            var panel = new TableLayoutPanel { Dock = DockStyle.Top, AutoSize = true, ColumnCount = 1, Padding = new Padding(18) };
            panel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            panel.Controls.Add(new Label { Text = "SHARP 空间照片模型", AutoSize = true, Font = new Font("Microsoft YaHei UI", 12, FontStyle.Bold) });
            panel.Controls.Add(new Label { Text = "首次制作需要从苹果下载约 2.81 GB。下载完成后可离线生成壁纸。", AutoSize = true, Dock = DockStyle.Fill, Margin = new Padding(3, 8, 3, 12) });
            panel.Controls.Add(state);
            panel.Controls.Add(bar);
            panel.Controls.Add(action);
            Controls.Add(panel);
            state.Text = "正在检查本机模型…";
            action.Click += async delegate {
                if (transfer == null) await DownloadAsync();
                else { action.Enabled = false; transfer.Cancel(); }
            };
        }

        public bool HasCandidate { get { return File.Exists(bundled) || File.Exists(cached); } }

        static bool Verified(string path)
        {
            if (!File.Exists(path) || new FileInfo(path).Length != ModelSize) return false;
            using (var input = File.OpenRead(path))
            using (var sha = SHA256.Create())
                return BitConverter.ToString(sha.ComputeHash(input)).Replace("-", "").Equals(Digest, StringComparison.OrdinalIgnoreCase);
        }

        public async Task CheckLocalAsync()
        {
            try
            {
                string found = await Task.Run(() => Verified(bundled) ? bundled : Verified(cached) ? cached : null);
                if (IsDisposed) return;
                if (found != null) { SetReady(found); return; }
                state.Text = HasCandidate ? "现有模型未通过校验，请重新下载。" : "尚未安装模型。";
                if (File.Exists(cached + ".part")) state.Text += " 已有下载进度，点击可继续。";
            }
            catch (IOException ex) { if (!IsDisposed) state.Text = ex.Message; }
            catch (UnauthorizedAccessException ex) { if (!IsDisposed) state.Text = ex.Message; }
            if (!IsDisposed) action.Enabled = true;
        }

        void SetReady(string path)
        {
            ModelPath = path;
            bar.Value = 100;
            state.Text = "模型已就绪，可切换到“制作壁纸”。";
            action.Text = "已安装";
            action.Enabled = false;
        }

        async Task DownloadAsync()
        {
            var cancel = new CancellationTokenSource();
            transfer = cancel;
            action.Text = "取消下载";
            state.Text = "正在连接苹果服务器…";
            var updates = new Progress<long>(bytes => {
                if (IsDisposed || transfer != cancel) return;
                if (bytes == ModelSize) { state.Text = "正在校验模型…"; bar.Value = 100; }
                else {
                    bar.Value = (int)(100 * bytes / ModelSize);
                    state.Text = String.Format("已下载 {0:N0} / {1:N0} MiB（{2}%）", bytes / 1048576.0, ModelSize / 1048576.0, bar.Value);
                }
            });
            try {
                await Task.Run(() => Fetch(cancel.Token, updates));
                if (!IsDisposed) SetReady(cached);
            }
            catch (Exception ex) {
                if (!IsDisposed) state.Text = cancel.IsCancellationRequested
                    ? "已暂停，下次可继续下载。" : "下载未完成：" + ex.Message;
            }
            finally {
                transfer = null;
                cancel.Dispose();
                if (!IsDisposed && ModelPath == null) { action.Text = "继续或重试下载"; action.Enabled = true; }
            }
        }

        void Fetch(CancellationToken token, IProgress<long> progress)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(cached));
            string part = cached + ".part";
            // 同一用户的多个实例共用模型，写入和发布期间只允许一个下载者。
            using (var guard = new FileStream(cached + ".lock", FileMode.OpenOrCreate, FileAccess.Write, FileShare.None))
            {
                if (Verified(cached)) return;
                long start = File.Exists(part) ? new FileInfo(part).Length : 0;
                if (start > ModelSize) { File.Delete(part); start = 0; }
                if (start < ModelSize) Receive(part, start, token, progress);
                progress.Report(ModelSize);
                token.ThrowIfCancellationRequested();
                if (!Verified(part)) {
                    File.Delete(part);
                    throw new InvalidDataException("SHA-256 校验失败，请重新下载。");
                }
                token.ThrowIfCancellationRequested();
                if (File.Exists(cached)) File.Replace(part, cached, null);
                else File.Move(part, cached);
            }
        }

        static void Receive(string part, long start, CancellationToken token, IProgress<long> progress)
        {
            ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
            var request = (HttpWebRequest)WebRequest.Create(Url);
            request.Timeout = request.ReadWriteTimeout = 60000;
            if (start > 0) request.AddRange(start);
            using (token.Register(request.Abort))
            using (var response = (HttpWebResponse)request.GetResponse())
            {
                if (response.StatusCode == HttpStatusCode.PartialContent) {
                    string expected = String.Format(System.Globalization.CultureInfo.InvariantCulture,
                        "bytes {0}-{1}/{2}", start, ModelSize - 1, ModelSize);
                    if (response.Headers["Content-Range"] != expected)
                        throw new InvalidDataException("服务器返回的续传范围异常。");
                } else if (response.StatusCode == HttpStatusCode.OK) start = 0;
                else throw new IOException("服务器返回 " + (int)response.StatusCode);
                if (response.ContentLength >= 0 && response.ContentLength != ModelSize - start)
                    throw new InvalidDataException("服务器返回的模型大小与预期不符。");
                using (var input = response.GetResponseStream())
                using (var output = new FileStream(part, start == 0 ? FileMode.Create : FileMode.Append, FileAccess.Write, FileShare.Read))
                {
                    long total = start;
                    var buffer = new byte[262144];
                    var timer = Stopwatch.StartNew();
                    int count;
                    progress.Report(total);
                    while ((count = input.Read(buffer, 0, buffer.Length)) > 0) {
                        token.ThrowIfCancellationRequested();
                        total += count;
                        if (total > ModelSize) throw new InvalidDataException("下载内容超过预期大小。");
                        output.Write(buffer, 0, count);
                        if (timer.ElapsedMilliseconds >= 250) { progress.Report(total); timer.Restart(); }
                    }
                    if (total != ModelSize) throw new EndOfStreamException("连接提前结束，可重试续传。");
                }
            }
        }
    }
}
