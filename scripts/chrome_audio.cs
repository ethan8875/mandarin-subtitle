using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

namespace ChromeAudioCapture
{
    static class Program
    {
        const string VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK = "VAD\\Process_Loopback";
        const int AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK = 1;
        const int PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE = 0;

        const uint AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000;
        const uint AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM = 0x80000000;
        const uint AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY = 0x08000000;
        const uint AUDCLNT_BUFFERFLAGS_SILENT = 0x2;

        static readonly Guid IID_IAudioClient = new Guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2");
        static readonly Guid IID_IAudioCaptureClient = new Guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317");

        [StructLayout(LayoutKind.Sequential)]
        struct AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS
        {
            public uint TargetProcessId;
            public int ProcessLoopbackMode;
        }

        [StructLayout(LayoutKind.Sequential)]
        struct AUDIOCLIENT_ACTIVATION_PARAMS
        {
            public int ActivationType;
            public AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS ProcessLoopbackParams;
        }

        [StructLayout(LayoutKind.Sequential)]
        struct BLOB
        {
            public int cbSize;
            public IntPtr pBlobData;
        }

        [StructLayout(LayoutKind.Explicit, Size = 24)]
        struct PROPVARIANT
        {
            [FieldOffset(0)] public ushort vt;
            [FieldOffset(8)] public BLOB blob;
        }

        [StructLayout(LayoutKind.Sequential)]
        struct WAVEFORMATEX
        {
            public ushort wFormatTag;
            public ushort nChannels;
            public uint nSamplesPerSec;
            public uint nAvgBytesPerSec;
            public ushort nBlockAlign;
            public ushort wBitsPerSample;
            public ushort cbSize;
        }

        [ComImport, Guid("72A22D78-CDE4-431D-B8CC-843A71199B6D"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IActivateAudioInterfaceAsyncOperation
        {
            int GetActivateResult(out int activateResult, [MarshalAs(UnmanagedType.IUnknown)] out object activatedInterface);
        }

        [ComImport, Guid("41D949AB-9862-444A-80F6-C261334DA5EB"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IActivateAudioInterfaceCompletionHandler
        {
            int ActivateCompleted(IActivateAudioInterfaceAsyncOperation activateOperation);
        }

        [ComImport, Guid("94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IAgileObject { }

        [ComImport, Guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IAudioClient
        {
            int Initialize(int ShareMode, uint StreamFlags, long hnsBufferDuration, long hnsPeriodicity, IntPtr pFormat, IntPtr AudioSessionGuid);
            int GetBufferSize(out uint pNumBufferFrames);
            int GetStreamLatency(out long phnsLatency);
            int GetCurrentPadding(out uint pNumPaddingFrames);
            int IsFormatSupported(int ShareMode, IntPtr pFormat, out IntPtr ppClosestMatch);
            int GetMixFormat(out IntPtr ppDeviceFormat);
            int GetDevicePeriod(out long phnsDefaultDevicePeriod, out long phnsMinimumDevicePeriod);
            int Start();
            int Stop();
            int Reset();
            int SetEventHandle(IntPtr eventHandle);
            int GetService(ref Guid riid, [MarshalAs(UnmanagedType.IUnknown)] out object ppv);
        }

        [ComImport, Guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IAudioCaptureClient
        {
            int GetBuffer(out IntPtr ppData, out uint pNumFramesToRead, out uint pdwFlags, out ulong pu64DevicePosition, out ulong pu64QPCPosition);
            int ReleaseBuffer(uint NumFramesRead);
            int GetNextPacketSize(out uint pNumFramesInNextPacket);
        }

        [DllImport("mmdevapi.dll", CharSet = CharSet.Unicode)]
        static extern int ActivateAudioInterfaceAsync(
            [MarshalAs(UnmanagedType.LPWStr)] string deviceInterfacePath,
            ref Guid riid,
            ref PROPVARIANT activationParams,
            IActivateAudioInterfaceCompletionHandler completionHandler,
            out IActivateAudioInterfaceAsyncOperation activationOperation);

        [ComVisible(true)]
        class CompletionHandler : IActivateAudioInterfaceCompletionHandler, IAgileObject
        {
            public ManualResetEventSlim Done = new ManualResetEventSlim(false);
            public int Hr;
            public object Interface;

            public int ActivateCompleted(IActivateAudioInterfaceAsyncOperation op)
            {
                op.GetActivateResult(out Hr, out Interface);
                Done.Set();
                return 0;
            }
        }

        [MTAThread]
        static int Main(string[] args)
        {
            uint targetPid = 0;
            if (args.Length >= 1)
                uint.TryParse(args[0], out targetPid);

            if (targetPid == 0)
            {
                Console.Error.WriteLine("Missing target PID");
                return 2;
            }

            var actParams = new AUDIOCLIENT_ACTIVATION_PARAMS
            {
                ActivationType = AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK,
                ProcessLoopbackParams = new AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS
                {
                    TargetProcessId = targetPid,
                    ProcessLoopbackMode = PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE
                }
            };

            int size = Marshal.SizeOf(actParams);
            IntPtr blobPtr = Marshal.AllocHGlobal(size);
            Marshal.StructureToPtr(actParams, blobPtr, false);

            var pv = new PROPVARIANT
            {
                vt = 65, // VT_BLOB
                blob = new BLOB { cbSize = size, pBlobData = blobPtr }
            };

            var handler = new CompletionHandler();
            Guid iid = IID_IAudioClient;
            IActivateAudioInterfaceAsyncOperation op;
            int hr = ActivateAudioInterfaceAsync(VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK, ref iid, ref pv, handler, out op);
            Marshal.FreeHGlobal(blobPtr);

            if (hr < 0)
            {
                Console.Error.WriteLine("ActivateAudioInterfaceAsync failed: 0x" + hr.ToString("X8"));
                return 3;
            }

            if (!handler.Done.Wait(5000) || handler.Hr < 0 || handler.Interface == null)
            {
                Console.Error.WriteLine("ActivateCompleted failed: 0x" + handler.Hr.ToString("X8"));
                return 4;
            }

            var audioClient = (IAudioClient)handler.Interface;

            // 16kHz, 16-bit signed PCM, mono — 直接輸出給 Silero VAD & Whisper，免重採樣！
            var wfx = new WAVEFORMATEX
            {
                wFormatTag = 1, // WAVE_FORMAT_PCM
                nChannels = 1,
                nSamplesPerSec = 16000,
                wBitsPerSample = 16,
                nBlockAlign = 2,
                nAvgBytesPerSec = 32000,
                cbSize = 0
            };

            IntPtr wfxPtr = Marshal.AllocHGlobal(Marshal.SizeOf(wfx));
            Marshal.StructureToPtr(wfx, wfxPtr, false);

            uint flags = AUDCLNT_STREAMFLAGS_LOOPBACK | AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY;
            hr = audioClient.Initialize(0, flags, 2000000, 0, wfxPtr, IntPtr.Zero);
            Marshal.FreeHGlobal(wfxPtr);

            if (hr < 0)
            {
                Console.Error.WriteLine("IAudioClient.Initialize failed: 0x" + hr.ToString("X8"));
                return 5;
            }

            Guid capIid = IID_IAudioCaptureClient;
            object capObj;
            hr = audioClient.GetService(ref capIid, out capObj);
            if (hr < 0)
            {
                Console.Error.WriteLine("GetService failed: 0x" + hr.ToString("X8"));
                return 6;
            }

            var capture = (IAudioCaptureClient)capObj;
            hr = audioClient.Start();
            if (hr < 0)
            {
                Console.Error.WriteLine("Start failed: 0x" + hr.ToString("X8"));
                return 7;
            }

            var stdout = Console.OpenStandardOutput();
            byte[] buf = new byte[16384];
            byte[] silence = new byte[16384];

            try
            {
                while (true)
                {
                    uint packetLen;
                    capture.GetNextPacketSize(out packetLen);
                    if (packetLen == 0)
                    {
                        Thread.Sleep(15);
                        continue;
                    }

                    while (packetLen > 0)
                    {
                        IntPtr dataPtr;
                        uint numFrames;
                        uint bufFlags;
                        ulong devPos, qpcPos;
                        hr = capture.GetBuffer(out dataPtr, out numFrames, out bufFlags, out devPos, out qpcPos);
                        if (hr < 0) break;

                        int byteCount = (int)(numFrames * 2);
                        if (byteCount > 0)
                        {
                            if ((bufFlags & AUDCLNT_BUFFERFLAGS_SILENT) != 0)
                            {
                                if (silence.Length < byteCount) silence = new byte[byteCount];
                                stdout.Write(silence, 0, byteCount);
                            }
                            else
                            {
                                if (buf.Length < byteCount) buf = new byte[byteCount];
                                Marshal.Copy(dataPtr, buf, 0, byteCount);
                                stdout.Write(buf, 0, byteCount);
                            }
                            stdout.Flush();
                        }

                        capture.ReleaseBuffer(numFrames);
                        capture.GetNextPacketSize(out packetLen);
                    }
                }
            }
            catch
            {
                // Pipe closed by parent
            }
            finally
            {
                try { audioClient.Stop(); } catch { }
            }
            return 0;
        }
    }
}
