using System;
using System.Runtime.InteropServices;
using System.Threading;

namespace ChromeAudioCapture {
static class Program {
  static readonly Guid IID_AC = new Guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2");
  static readonly Guid IID_CAP = new Guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317");

  [StructLayout(LayoutKind.Sequential)] struct PLP { public uint Pid; public int Mode; }
  [StructLayout(LayoutKind.Sequential)] struct AP { public int Type; public PLP Lb; }
  [StructLayout(LayoutKind.Sequential)] struct BLOB { public int Size; public IntPtr Data; }
  [StructLayout(LayoutKind.Explicit, Size = 24)] struct PV { [FieldOffset(0)] public ushort vt; [FieldOffset(8)] public BLOB b; }
  [StructLayout(LayoutKind.Sequential)] struct WFX { public ushort tag, ch; public uint sr, avg; public ushort ba, bps, cb; }

  [ComImport, Guid("72A22D78-CDE4-431D-B8CC-843A71199B6D"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IActOp { int GetActivateResult(out int hr, [MarshalAs(UnmanagedType.IUnknown)] out object itf); }

  [ComImport, Guid("41D949AB-9862-444A-80F6-C261334DA5EB"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IActHandler { int ActivateCompleted(IActOp op); }

  [ComImport, Guid("94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IAgileObject { }

  [ComImport, Guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IAudioClient {
    int Initialize(int sm, uint fl, long dur, long per, IntPtr fmt, IntPtr guid);
    int GetBufferSize(out uint n); int GetStreamLatency(out long l); int GetCurrentPadding(out uint n);
    int IsFormatSupported(int sm, IntPtr fmt, out IntPtr m); int GetMixFormat(out IntPtr fmt);
    int GetDevicePeriod(out long d, out long m); int Start(); int Stop(); int Reset();
    int SetEventHandle(IntPtr ev); int GetService(ref Guid iid, [MarshalAs(UnmanagedType.IUnknown)] out object ppv);
  }

  [ComImport, Guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IAudioCaptureClient {
    int GetBuffer(out IntPtr d, out uint n, out uint fl, out ulong dp, out ulong qp);
    int ReleaseBuffer(uint n); int GetNextPacketSize(out uint n);
  }

  [DllImport("mmdevapi.dll", CharSet = CharSet.Unicode)]
  static extern int ActivateAudioInterfaceAsync([MarshalAs(UnmanagedType.LPWStr)] string path, ref Guid iid, ref PV ap, IActHandler h, out IActOp op);

  [ComVisible(true)]
  class Handler : IActHandler, IAgileObject {
    public ManualResetEventSlim Done = new ManualResetEventSlim(false);
    public int Hr; public object Itf;
    public int ActivateCompleted(IActOp op) { op.GetActivateResult(out Hr, out Itf); Done.Set(); return 0; }
  }

  static int Fail(string m, int c, int hr) { Console.Error.WriteLine(m + ": 0x" + hr.ToString("X8")); return c; }

  [MTAThread]
  static int Main(string[] args) {
    uint pid = 0; if (args.Length > 0) uint.TryParse(args[0], out pid);
    if (pid == 0) { Console.Error.WriteLine("Missing target PID"); return 2; }

    var ap = new AP { Type = 1, Lb = new PLP { Pid = pid, Mode = 0 } };
    int sz = Marshal.SizeOf(ap); IntPtr bp = Marshal.AllocHGlobal(sz); Marshal.StructureToPtr(ap, bp, false);
    var pv = new PV { vt = 65, b = new BLOB { Size = sz, Data = bp } };
    var h = new Handler(); Guid iid = IID_AC; IActOp op;
    int hr = ActivateAudioInterfaceAsync("VAD\\Process_Loopback", ref iid, ref pv, h, out op);
    Marshal.FreeHGlobal(bp);
    if (hr < 0) return Fail("ActivateAudioInterfaceAsync failed", 3, hr);
    if (!h.Done.Wait(5000) || h.Hr < 0 || h.Itf == null) return Fail("ActivateCompleted failed", 4, h.Hr);

    var ac = (IAudioClient)h.Itf;
    var wfx = new WFX { tag = 1, ch = 1, sr = 16000, bps = 16, ba = 2, avg = 32000 };
    IntPtr wp = Marshal.AllocHGlobal(Marshal.SizeOf(wfx)); Marshal.StructureToPtr(wfx, wp, false);
    hr = ac.Initialize(0, 0x88020000u, 2000000, 0, wp, IntPtr.Zero);
    Marshal.FreeHGlobal(wp);
    if (hr < 0) return Fail("IAudioClient.Initialize failed", 5, hr);

    Guid ci = IID_CAP; object co;
    if ((hr = ac.GetService(ref ci, out co)) < 0) return Fail("GetService failed", 6, hr);
    var cap = (IAudioCaptureClient)co;
    if ((hr = ac.Start()) < 0) return Fail("Start failed", 7, hr);

    var stdout = Console.OpenStandardOutput();
    byte[] buf = new byte[16384], sil = new byte[16384];
    try {
      while (true) {
        uint pkt; cap.GetNextPacketSize(out pkt);
        if (pkt == 0) { Thread.Sleep(15); continue; }
        while (pkt > 0) {
          IntPtr dp; uint fr, fl; ulong p1, p2;
          if (cap.GetBuffer(out dp, out fr, out fl, out p1, out p2) < 0) break;
          int n = (int)(fr * 2);
          if (n > 0) {
            if ((fl & 2) != 0) { if (sil.Length < n) sil = new byte[n]; stdout.Write(sil, 0, n); }
            else { if (buf.Length < n) buf = new byte[n]; Marshal.Copy(dp, buf, 0, n); stdout.Write(buf, 0, n); }
            stdout.Flush();
          }
          cap.ReleaseBuffer(fr); cap.GetNextPacketSize(out pkt);
        }
      }
    } catch { } finally { try { ac.Stop(); } catch { } }
    return 0;
  }
}
}
