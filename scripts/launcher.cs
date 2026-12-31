using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

static class Program {
  const string MUTEX = "Local\\LiveJPCaption_SingleInstance_Mutex";
  const string TITLE = "LiveJP Caption — 控制與設定面板";
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr FindWindow(string c, string t);
  [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int n);
  [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
  static void Fail(string m) { MessageBox.Show(m, "LiveJP Caption 啟動失敗", MessageBoxButtons.OK, MessageBoxIcon.Error); }

  [STAThread]
  static void Main() {
    Mutex ex;
    if (Mutex.TryOpenExisting(MUTEX, out ex)) {
      ex.Dispose();
      IntPtr h = FindWindow(null, TITLE);
      if (h != IntPtr.Zero) { ShowWindow(h, 9); SetForegroundWindow(h); }
      return;
    }
    string bd = AppDomain.CurrentDomain.BaseDirectory;
    string pw = Path.Combine(bd, ".venv", "Scripts", "pythonw.exe"), mp = Path.Combine(bd, "main.py");
    if (!File.Exists(pw)) { Fail("找不到 Python 虛擬環境：\n" + pw); return; }
    if (!File.Exists(mp)) { Fail("找不到主程式：\n" + mp); return; }
    try {
      Process.Start(new ProcessStartInfo { FileName = pw, Arguments = "\"" + mp + "\"", WorkingDirectory = bd, UseShellExecute = false, CreateNoWindow = true });
    } catch (Exception e) { Fail("無法啟動 LiveJP Caption：\n" + e.Message); }
  }
}
