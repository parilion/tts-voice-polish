import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "polish_voice.py"


def _make_tone(path: Path, freq: int, duration: float) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={duration}:sample_rate=48000",
            "-af", "volume=-18dB",
            "-c:a", "pcm_s16le", str(path),
        ],
        check=True,
    )


class TestPolishVoice(unittest.TestCase):
    def test_multi_clip_pro_preset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            clips = [td / "01.wav", td / "02.wav", td / "03.wav"]
            for i, c in enumerate(clips):
                _make_tone(c, 220 + i * 60, 0.8)
            out_wav = td / "polished_pro.wav"

            proc = subprocess.run(
                [
                    sys.executable, str(SCRIPT),
                    "--inputs", *[str(c) for c in clips],
                    "--output", str(out_wav),
                    "--preset", "pro",
                    "--trim-head-ms", "40",
                    "--pause-sec", "0.30",
                    "--pause-jitter-ms", "35",
                    "--target-lufs", "-15.0",
                    "--json",
                ],
                capture_output=True, text=True, check=True,
            )
            data = json.loads(proc.stdout)
            self.assertTrue(data["ok"])
            self.assertEqual(data["params"]["preset"], "pro")
            self.assertEqual(data["clips_count"], 3)
            self.assertEqual(data["measured"]["sample_rate"], 48000)
            self.assertTrue(out_wav.exists() and out_wav.stat().st_size > 10000)
            self.assertGreaterEqual(data["measured"]["lufs"], -17.0)
            self.assertLessEqual(data["measured"]["lufs"], -13.0)

    def test_single_track_basic_with_custom_room_tone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            src = td / "voice.wav"
            rt = td / "room.wav"
            _make_tone(src, 300, 1.5)
            subprocess.run(
                [
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-f", "lavfi", "-i", "anoisesrc=color=pink:r=48000:d=1.0",
                    "-c:a", "pcm_s16le", str(rt),
                ],
                check=True,
            )
            out_wav = td / "polished_basic.wav"

            proc = subprocess.run(
                [
                    sys.executable, str(SCRIPT),
                    "--inputs", str(src),
                    "--preset", "basic",
                    "--room-tone", str(rt),
                    "--output", str(out_wav),
                    "--json",
                ],
                capture_output=True, text=True, check=True,
            )
            data = json.loads(proc.stdout)
            self.assertTrue(data["ok"])
            self.assertEqual(data["params"]["preset"], "basic")
            self.assertEqual(data["mode"], "single_track")
            self.assertTrue(data["params"]["room_tone_mode"].startswith("custom:"))
            self.assertTrue(out_wav.exists())


if __name__ == "__main__":
    unittest.main()
