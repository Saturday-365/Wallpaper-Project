using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("空间壁纸工作台")]
[assembly: AssemblyProduct("空间壁纸工作台")]

internal static class Launcher
{
    [STAThread]
    private static int Main()
    {
        // 从程序目录定位解释器，安装路径可包含中文和空格。
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string script = Path.Combine(root, "qt_prototype.py");
        try
        {
            var info = new ProcessStartInfo(Path.Combine(root, @"runtime\python\pythonw.exe"),
                "-B -X utf8 \"" + script + "\"");
            info.WorkingDirectory = root;
            info.UseShellExecute = false;
            using (var process = Process.Start(info)) { }
            return 0;
        }
        catch (Exception error)
        {
            MessageBox.Show("无法启动工作台。请完整解压 ZIP 或重新安装。\n" + error.Message,
                "空间壁纸工作台", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
