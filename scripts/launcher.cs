using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

namespace LiveJPCaptionLauncher
{
    static class Program
    {
        const string MUTEX_NAME = "Local\\LiveJPCaption_SingleInstance_Mutex";
        const string SETTINGS_TITLE = "LiveJP Caption — 控制與設定面板";
        const int SW_RESTORE = 9;

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        static extern IntPtr FindWindow(string lpClassName, string lpWindowName);

        [DllImport("user32.dll")]
        static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

        [DllImport("user32.dll")]
        static extern bool SetForegroundWindow(IntPtr hWnd);

        [STAThread]
        static void Main()
        {
            // 防呆機制：若程式已經在執行中，直接喚起原視窗而不重複啟動
            Mutex existing;
            if (Mutex.TryOpenExisting(MUTEX_NAME, out existing))
            {
                existing.Dispose();
                IntPtr hwnd = FindWindow(null, SETTINGS_TITLE);
                if (hwnd != IntPtr.Zero)
                {
                    ShowWindow(hwnd, SW_RESTORE);
                    SetForegroundWindow(hwnd);
                }
                return;
            }

            string baseDir = AppDomain.CurrentDomain.BaseDirectory;
            string pythonw = Path.Combine(baseDir, ".venv", "Scripts", "pythonw.exe");
            string mainPy = Path.Combine(baseDir, "main.py");

            if (!File.Exists(pythonw))
            {
                MessageBox.Show(
                    "找不到 Python 虛擬環境：\n" + pythonw,
                    "LiveJP Caption 啟動失敗",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return;
            }
            if (!File.Exists(mainPy))
            {
                MessageBox.Show(
                    "找不到主程式：\n" + mainPy,
                    "LiveJP Caption 啟動失敗",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return;
            }

            try
            {
                ProcessStartInfo psi = new ProcessStartInfo();
                psi.FileName = pythonw;
                psi.Arguments = "\"" + mainPy + "\"";
                psi.WorkingDirectory = baseDir;
                psi.UseShellExecute = false;
                psi.CreateNoWindow = true;
                Process.Start(psi);
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "無法啟動 LiveJP Caption：\n" + ex.Message,
                    "LiveJP Caption 啟動失敗",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
            }
        }
    }
}
