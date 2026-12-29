"""輕量級即時說話者自動辨識模組（<2ms CPU，使用 Log-Mel 聲紋統計 + 線上餘弦聚類，適合多人連動台）。"""
from __future__ import annotations

import numpy as np

SPEAKER_PALETTE = [
    ("A", "#FFFFFF"),
    ("B", "#7DD3FC"),
    ("C", "#86EFAC"),
    ("D", "#FDE047"),
    ("E", "#F9A8D4"),
]


class OnlineSpeakerDiarizer:
    """免額外模型下載的即時聲紋分群器，根據頻譜包絡與音色特徵自動區分不同說話者。"""

    def __init__(self, similarity_threshold: float = 0.86, max_speakers: int = 5) -> None:
        self.similarity_threshold = similarity_threshold
        self.max_speakers = min(max_speakers, len(SPEAKER_PALETTE))
        self._centroids: list[np.ndarray] = []
        self._counts: list[int] = []
        self._mel_fb = self._build_mel_filterbank(n_fft=512, sr=16000, n_mels=24)

    def reset(self) -> None:
        self._centroids.clear()
        self._counts.clear()

    @staticmethod
    def _build_mel_filterbank(n_fft: int, sr: int, n_mels: int) -> np.ndarray:
        def hz_to_mel(hz: float) -> float:
            return 2595.0 * np.log10(1.0 + hz / 700.0)

        def mel_to_hz(mel: np.ndarray) -> np.ndarray:
            return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)

        mels = np.linspace(hz_to_mel(80.0), hz_to_mel(7600.0), n_mels + 2)
        hz_pts = mel_to_hz(mels)
        bins = np.floor((n_fft + 1) * hz_pts / sr).astype(int)
        fb = np.zeros((n_mels, n_fft // 2 + 1), dtype=np.float32)
        for m in range(1, n_mels + 1):
            f_left, f_center, f_right = bins[m - 1], bins[m], bins[m + 1]
            if f_center > f_left:
                fb[m - 1, f_left:f_center] = (np.arange(f_left, f_center) - f_left) / (f_center - f_left)
            if f_right > f_center:
                fb[m - 1, f_center:f_right] = (f_right - np.arange(f_center, f_right)) / (f_right - f_center)
        return fb

    def _extract_embedding(self, audio_16k: np.ndarray) -> np.ndarray | None:
        if audio_16k.size < 3200:  # < 0.2s 太短無法穩定抽聲紋
            return None
        n_fft = 512
        hop = 256
        n_frames = 1 + (audio_16k.size - n_fft) // hop
        if n_frames < 4:
            return None

        window = np.hanning(n_fft).astype(np.float32)
        frames = np.lib.stride_tricks.as_strided(
            audio_16k,
            shape=(n_frames, n_fft),
            strides=(audio_16k.strides[0] * hop, audio_16k.strides[0]),
        )
        # 僅取有聲能量的幀，排除前後靜音
        energies = np.mean(frames * frames, axis=1)
        thresh = max(1e-6, float(np.percentile(energies, 35)))
        voiced = frames[energies >= thresh]
        if voiced.shape[0] < 3:
            voiced = frames

        spec = np.abs(np.fft.rfft(voiced * window, axis=1)) ** 2
        mel_e = np.dot(spec, self._mel_fb.T) + 1e-8
        log_mel = np.log(mel_e)

        # CMVN 去通道偏移，聚焦說話者音色本身
        mean_v = np.mean(log_mel, axis=0)
        std_v = np.std(log_mel, axis=0)
        feat = np.concatenate([mean_v - np.mean(mean_v), std_v]).astype(np.float32)
        norm = float(np.linalg.norm(feat))
        if norm < 1e-6:
            return None
        return feat / norm

    def identify(self, audio_16k: np.ndarray) -> tuple[str, str]:
        """回傳 (說話者代號如 'A', 對應顏色色碼)。"""
        emb = self._extract_embedding(audio_16k)
        if emb is None:
            return SPEAKER_PALETTE[0]

        if not self._centroids:
            self._centroids.append(emb)
            self._counts.append(1)
            return SPEAKER_PALETTE[0]

        sims = [float(np.dot(emb, c)) for c in self._centroids]
        best_idx = int(np.argmax(sims))
        best_sim = sims[best_idx]

        if best_sim >= self.similarity_threshold or len(self._centroids) >= self.max_speakers:
            # 滑動更新該說話者聲紋中心
            alpha = 0.15
            updated = (1.0 - alpha) * self._centroids[best_idx] + alpha * emb
            norm = float(np.linalg.norm(updated))
            if norm > 1e-6:
                self._centroids[best_idx] = updated / norm
            self._counts[best_idx] += 1
            return SPEAKER_PALETTE[best_idx]

        new_idx = len(self._centroids)
        self._centroids.append(emb)
        self._counts.append(1)
        return SPEAKER_PALETTE[new_idx]
