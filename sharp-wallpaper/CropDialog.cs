using System;
using System.Drawing;
using System.Windows.Forms;

namespace SharpWallpaper
{
    public sealed class CropDialog : Form
    {
        sealed class PhotoSurface : Panel
        {
            public PhotoSurface() { DoubleBuffered = true; ResizeRedraw = true; }
        }

        sealed class AspectPreset
        {
            readonly string label;
            public readonly Size Unit;

            public AspectPreset(string label, int width, int height)
            {
                this.label = label;
                Unit = new Size(width, height);
            }

            public override string ToString() { return label; }
        }

        static readonly AspectPreset[] presets = {
            new AspectPreset("自由裁切", 0, 0), new AspectPreset("16:9", 16, 9),
            new AspectPreset("16:10", 8, 5), new AspectPreset("4:3", 4, 3),
            new AspectPreset("21:9", 7, 3), new AspectPreset("3:2", 3, 2),
            new AspectPreset("1:1", 1, 1), new AspectPreset("3:4", 3, 4),
            new AspectPreset("9:16", 9, 16)
        };
        readonly PhotoSurface surface = new PhotoSurface();
        readonly ComboBox aspect = new ComboBox();
        readonly Label dimensions = new Label();
        readonly Image thumbnail;
        readonly Size sourceSize;
        Point anchor;
        bool dragging;
        public Rectangle Selection { get; private set; }
        public Size AspectUnit { get { return ((AspectPreset)aspect.SelectedItem).Unit; } }

        public CropDialog(Image thumbnail, Size sourceSize, Rectangle selection, Size aspectUnit)
        {
            this.thumbnail = thumbnail;
            this.sourceSize = sourceSize;
            Selection = selection;
            Text = "裁切照片";
            Font = new Font("Microsoft YaHei UI", 10);
            AutoScaleMode = AutoScaleMode.Dpi;
            ClientSize = new Size(820, 560);
            MinimumSize = new Size(520, 380);
            StartPosition = FormStartPosition.CenterParent;
            var grid = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 3, Padding = new Padding(12) };
            grid.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            grid.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            grid.RowStyles.Add(new RowStyle(SizeType.Absolute, 46));
            var toolbar = new FlowLayoutPanel { Dock = DockStyle.Fill, AutoSize = true };
            toolbar.Controls.Add(new Label { Text = "裁切比例", AutoSize = true, Margin = new Padding(3, 7, 5, 3) });
            aspect.DropDownStyle = ComboBoxStyle.DropDownList;
            aspect.Width = 108;
            foreach (var preset in presets)
            {
                if (preset.Unit.Width > sourceSize.Width || preset.Unit.Height > sourceSize.Height) continue;
                aspect.Items.Add(preset);
                if (preset.Unit == aspectUnit) aspect.SelectedItem = preset;
            }
            if (aspect.SelectedIndex < 0) aspect.SelectedIndex = 0;
            aspect.SelectedIndexChanged += delegate { FitPreset(); };
            toolbar.Controls.Add(aspect);
            toolbar.Controls.Add(new Label { Text = "拖动框选要保留的区域", AutoSize = true, Margin = new Padding(8, 7, 3, 3) });
            grid.Controls.Add(toolbar, 0, 0);
            surface.Dock = DockStyle.Fill;
            surface.BackColor = Color.FromArgb(33, 36, 39);
            surface.Cursor = Cursors.Cross;
            surface.Paint += PaintSelection;
            surface.MouseDown += delegate(object sender, MouseEventArgs e) {
                if (e.Button != MouseButtons.Left || !ImageBounds().Contains(e.Location)) return;
                anchor = SourcePoint(e.Location);
                dragging = true;
                surface.Capture = true;
            };
            surface.MouseMove += delegate(object sender, MouseEventArgs e) {
                if (dragging) SelectTo(e.Location);
            };
            surface.MouseUp += delegate(object sender, MouseEventArgs e) {
                if (!dragging || e.Button != MouseButtons.Left) return;
                SelectTo(e.Location);
                surface.Capture = false;
            };
            surface.MouseCaptureChanged += delegate { if (!surface.Capture) dragging = false; };
            grid.Controls.Add(surface, 0, 1);
            var buttons = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.RightToLeft };
            var apply = new Button { Text = "应用裁切", DialogResult = DialogResult.OK, AutoSize = true };
            var cancel = new Button { Text = "取消", DialogResult = DialogResult.Cancel, AutoSize = true };
            var reset = new Button { Text = "恢复全图", AutoSize = true };
            reset.Click += delegate {
                aspect.SelectedIndex = 0;
                Selection = new Rectangle(Point.Empty, sourceSize);
                UpdateSelection();
            };
            dimensions.AutoSize = true;
            dimensions.Margin = new Padding(5, 9, 12, 0);
            buttons.Controls.AddRange(new Control[] { apply, cancel, reset, dimensions });
            grid.Controls.Add(buttons, 0, 2);
            Controls.Add(grid);
            AcceptButton = apply;
            CancelButton = cancel;
            UpdateSelection();
        }

        Size FitSize(int width, int height)
        {
            var unit = AspectUnit;
            if (unit.IsEmpty) return new Size(width, height);
            // 使用最简整数比，使裁切后的原图像素精确符合预设。
            int multiple = Math.Min(width / unit.Width, height / unit.Height);
            return new Size(multiple * unit.Width, multiple * unit.Height);
        }

        void FitPreset()
        {
            if (AspectUnit.IsEmpty) return;
            var size = FitSize(sourceSize.Width, sourceSize.Height);
            // 尽量围绕当前选区中心取景，同时让新比例覆盖尽可能多的原图。
            int x = Selection.X + (Selection.Width - size.Width) / 2;
            int y = Selection.Y + (Selection.Height - size.Height) / 2;
            Selection = new Rectangle(Math.Max(0, Math.Min(x, sourceSize.Width - size.Width)),
                Math.Max(0, Math.Min(y, sourceSize.Height - size.Height)), size.Width, size.Height);
            UpdateSelection();
        }

        Rectangle ImageBounds()
        {
            var size = surface.ClientSize;
            double scale = Math.Min((double)size.Width/sourceSize.Width, (double)size.Height/sourceSize.Height);
            int w = Math.Max(1, (int)Math.Round(sourceSize.Width*scale));
            int h = Math.Max(1, (int)Math.Round(sourceSize.Height*scale));
            return new Rectangle((size.Width-w)/2, (size.Height-h)/2, w, h);
        }

        Point SourcePoint(Point screen)
        {
            // 先扣除等比预览的留白，再映射回原图边界（右、下边界为开区间）。
            Rectangle box = ImageBounds();
            int x = (int)Math.Round((screen.X-box.X)*(double)sourceSize.Width/box.Width);
            int y = (int)Math.Round((screen.Y-box.Y)*(double)sourceSize.Height/box.Height);
            return new Point(Math.Max(0, Math.Min(sourceSize.Width, x)), Math.Max(0, Math.Min(sourceSize.Height, y)));
        }

        void SelectTo(Point cursor)
        {
            Point end = SourcePoint(cursor);
            int dx = end.X - anchor.X, dy = end.Y - anchor.Y;
            var size = FitSize(Math.Abs(dx), Math.Abs(dy));
            if (size.Width == 0 || size.Height == 0) return;
            Selection = new Rectangle(dx < 0 ? anchor.X - size.Width : anchor.X,
                dy < 0 ? anchor.Y - size.Height : anchor.Y, size.Width, size.Height);
            UpdateSelection();
        }

        void UpdateSelection()
        {
            dimensions.Text = String.Format("{0} × {1} 像素", Selection.Width, Selection.Height);
            surface.Invalidate();
        }

        void PaintSelection(object sender, PaintEventArgs e)
        {
            Rectangle box = ImageBounds();
            e.Graphics.DrawImage(thumbnail, box);
            float sx = (float)box.Width/sourceSize.Width, sy = (float)box.Height/sourceSize.Height;
            var rect = new RectangleF(box.X + Selection.X*sx, box.Y + Selection.Y*sy, Selection.Width*sx, Selection.Height*sy);
            var original = e.Graphics.Save();
            e.Graphics.ExcludeClip(Rectangle.Round(rect));
            using (var shade = new SolidBrush(Color.FromArgb(145, Color.Black))) e.Graphics.FillRectangle(shade, box);
            e.Graphics.Restore(original);
            e.Graphics.DrawRectangle(Pens.White, rect.X, rect.Y, Math.Max(0, rect.Width-1), Math.Max(0, rect.Height-1));
        }
    }
}
