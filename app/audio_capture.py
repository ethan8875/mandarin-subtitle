"""Windows 音訊擷取模組：支援「僅擷取 Chrome 瀏覽器音訊」與「系統 WASAPI Loopback」。"""
from __future__ import annotations

from dataclasses import dataclass
from math import gcd
from pathlib import Path
import subprocess
import threading
import time
from typing import Callable

import numpy as np
from scipy.signal import resample_poly

from app.config import BASE_DIR
from app.window_tracker import find_target_chrome_window

try:
    import pyaudiowpatch as pyaudio
except ImportError:
    pyaudio = None  # type: ignore

TARGET_SAMPLE_RATE = 16000
CHROME_HELPER_PATH = BASE_DIR / "bin" / "chrome_audio.exe"
CREATE_NO_WINDOW = 0x08000000


@dataclass
class AudioDeviceInfo:
    index: int
    name: str
    sample_rate: int
    channels: int
    is_default: bool = False


def list_loopback_devices() -> list[AudioDeviceInfo]:
    """列出所有可用的 Windows WASAPI Loopback 輸出裝置。"""
    if pyaudio is None:
        return []
    devices: list[AudioDeviceInfo] = []
    p = pyaudio.PyAudio()
    try:
        default_idx = -1
        try:
            default_loopback = p.get_default_wasapi_loopback()
            default_idx = int(default_loopback["index"])
        except Exception:
            pass

        for dev in p.get_loopback_device_info_generator():
            idx = int(dev["index"])
            devices.append(
                AudioDeviceInfo(
                    index=idx,
                    name=str(dev["name"]),
                    sample_rate=int(dev["defaultSampleRate"]),
                    channels=max(1, int(dev["maxInputChannels"])),
                    is_default=(idx == default_idx),
                )
            )
    finally:
        p.terminate()
    return devices


class ChromeAudioCapture:
    """透過 Windows 11 Process Loopback (bin/chrome_audio.exe) 僅擷取 Chrome 瀏覽器音訊，排除遊戲與 Discord。"""

    def __init__(
        self,
        on_audio_chunk: Callable[[np.ndarray], None],
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.on_audio_chunk = on_audio_chunk
        self.on_error = on_error
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None
        self.active_device_name: str = "Chrome 瀏覽器專屬音訊"

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="ChromeAudioCapture", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._proc is not None:
            try:
                self._proc.terminate()
            except Exception:
                pass
            self._proc = None
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _run(self) -> None:
        if not CHROME_HELPER_PATH.exists():
            if self.on_error:
                self.on_error(f"找不到 Chrome 音訊擷取元件：{CHROME_HELPER_PATH}")
            return

        # 每次讀取約 64ms 的 16kHz int16 mono (1024 samples = 2048 bytes)
        chunk_bytes = 2048

        while not self._stop_event.is_set():
            win = find_target_chrome_window()
            if win is None or win.pid <= 0:
                if self.on_error:
                    self.on_error("等待 Chrome 瀏覽器開啟中...")
                time.sleep(1.5)
                continue

            try:
                self._proc = subprocess.Popen(
                    [str(CHROME_HELPER_PATH), str(win.pid)],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    creationflags=CREATE_NO_WINDOW,
                )
            except Exception as exc:
                if self.on_error:
                    self.on_error(f"無法啟動 Chrome 音訊擷取：{exc}")
                time.sleep(2.0)
                continue

            stdout = self._proc.stdout
            if stdout is None:
                break

            active_pid = win.pid
            last_pid_check = time.monotonic()

            while not self._stop_event.is_set():
                # 定期檢查是否切換到不同 Chrome 設定檔/獨立視窗的直播，若是則自動無縫重連
                now = time.monotonic()
                if now - last_pid_check >= 2.5:
                    last_pid_check = now
                    cur_win = find_target_chrome_window()
                    if cur_win is not None and cur_win.pid > 0 and cur_win.pid != active_pid:
                        break

                raw = stdout.read(chunk_bytes)
                if not raw:
                    break
                valid_len = (len(raw) // 2) * 2
                if valid_len <= 0:
                    continue
                samples = np.frombuffer(raw[:valid_len], dtype=np.int16).astype(np.float32) / 32768.0
                self.on_audio_chunk(samples)

            if self._proc is not None:
                try:
                    self._proc.terminate()
                except Exception:
                    pass
                self._proc = None

            if not self._stop_event.is_set():
                time.sleep(1.0)


class LoopbackAudioCapture:
    """從 Windows WASAPI Loopback 持續擷取系統播放音訊，並即時重採樣為 16kHz mono float32。"""

    def __init__(
        self,
        on_audio_chunk: Callable[[np.ndarray], None],
        device_index: int | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.on_audio_chunk = on_audio_chunk
        self.device_index = device_index
        self.on_error = on_error
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.active_device_name: str = ""

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="AudioCapture", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _run(self) -> None:
        if pyaudio is None:
            if self.on_error:
                self.on_error("未安裝 PyAudioWPatch，無法擷取系統音訊。")
            return

        p = pyaudio.PyAudio()
        stream = None
        try:
            if self.device_index is not None:
                dev = p.get_device_info_by_index(self.device_index)
            else:
                dev = p.get_default_wasapi_loopback()

            self.active_device_name = str(dev["name"])
            src_rate = int(dev["defaultSampleRate"])
            channels = max(1, int(dev["maxInputChannels"]))
            frames_per_buffer = max(512, int(src_rate * 0.064))

            stream = p.open(
                format=pyaudio.paInt16,
                channels=channels,
                rate=src_rate,
                input=True,
                input_device_index=int(dev["index"]),
                frames_per_buffer=frames_per_buffer,
            )

            g = gcd(src_rate, TARGET_SAMPLE_RATE)
            up = TARGET_SAMPLE_RATE // g
            down = src_rate // g

            while not self._stop_event.is_set():
                try:
                    raw = stream.read(frames_per_buffer, exception_on_overflow=False)
                except Exception as exc:
                    if not self._stop_event.is_set() and self.on_error:
                        self.on_error(f"音訊讀取中斷：{exc}")
                    break

                samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                if channels > 1:
                    samples = samples.reshape(-1, channels).mean(axis=1)

                if src_rate != TARGET_SAMPLE_RATE:
                    samples = resample_poly(samples, up, down).astype(np.float32)

                self.on_audio_chunk(samples)
        except Exception as exc:
            if self.on_error:
                self.on_error(f"無法開啟 WASAPI 音訊裝置：{exc}")
        finally:
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            p.terminate()
