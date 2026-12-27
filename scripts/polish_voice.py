#!/usr/bin/env python3
"""Post-process TTS dry voice clips to remove AI studio-vacuum feel (v0.2.0).

Presets:
- pro (default): Head trim + anti-click fade + jittered inter-sentence pauses +
  broadcast EQ (80Hz HPF, 14kHz LPF, -2.5dB@300Hz, +1.5dB@2.5kHz) + de-esser +
  gentle 2.5:1 compressor + band-limited room early reflections + two-pass EBU R128
  loudness normalization + real or synthetic Room Tone floor.
- basic: Lightweight 3-step chain (head trim & pause tightening + two-pass loudnorm +
  subtle room reflection & Room Tone floor).
"""
from __future__ import annotations

import argparse
import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac", ".opus"}


def _natural_key(path: Path) -> list[Any]:
    return [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", path.name)]


def _check_ffmpeg() -> None:
    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool) is None:
            raise RuntimeError(f"Required CLI '{tool}' not found in PATH. Install FFmpeg first.")


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore")
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd[:6])}...\n{proc.stderr[-600:]}")
    return proc


def _probe_audio(path: Path) -> dict[str, Any]:
    proc = _run([
        "ffprobe", "-v", "error",
        "-select_streams", "a:0",
        "-show_entries", "stream=sample_rate,channels,codec_name:format=duration",
        "-of", "json", str(path),
    ])
    info = json.loads(proc.stdout or "{}")
    stream = (info.get("streams") or [{}])[0]
    fmt = info.get("format") or {}
    return {
        "duration_sec": round(float(fmt.get("duration", 0.0)), 3),
        "sample_rate": int(stream.get("sample_rate", 0) or 0),
        "channels": int(stream.get("channels", 0) or 0),
        "codec": str(stream.get("codec_name", "")),
    }


def _measure_loudness(path: Path, target_lufs: float, target_tp: float = -1.5, target_lra: float = 11.0) -> dict[str, float]:
    proc = _run([
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
        "-af", f"loudnorm=I={target_lufs}:TP={target_tp}:LRA={target_lra}:print_format=json",
        "-f", "null", "-",
    ])
    matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", proc.stderr, flags=re.S)
    if not matches:
        raise RuntimeError("Failed to parse loudnorm measurement JSON from FFmpeg output.")
    data = json.loads(matches[-1])
    return {
        "input_i": float(data["input_i"]),
        "input_tp": float(data["input_tp"]),
        "input_lra": float(data["input_lra"]),
        "input_thresh": float(data["input_thresh"]),
        "target_offset": float(data.get("target_offset", 0.0)),
    }


def _collect_inputs(inputs: list[str] | None, input_dir: str | None) -> list[Path]:
    paths: list[Path] = []
    if input_dir:
        d = Path(input_dir)
        if not d.is_dir():
            raise FileNotFoundError(f"Input directory not found: {d}")
        paths.extend(sorted([p for p in d.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTS], key=_natural_key))
    if inputs:
        for item in inputs:
            p = Path(item)
            if not p.is_file():
                raise FileNotFoundError(f"Input audio file not found: {p}")
            paths.append(p)
    if not paths:
        raise ValueError("No input audio files provided. Pass --inputs or --input-dir.")
    return paths


def _process_clip(
    src: Path,
    dst: Path,
    trim_head_ms: float,
    fade_ms: float,
    sample_rate: int,
    trim_silence: bool,
) -> float:
    dur = _probe_audio(src)["duration_sec"]
    trim_sec = min(max(0.0, trim_head_ms / 1000.0), max(0.0, dur * 0.25))
    fade_sec = max(0.002, min(fade_ms / 1000.0, 0.05))

    filters = [f"aresample={sample_rate}", "aformat=channel_layouts=mono"]
    if trim_sec > 0:
        filters.append(f"atrim=start={trim_sec:.4f}")
        filters.append("asetpts=PTS-STARTPTS")
    if trim_silence:
        filters.append("silenceremove=start_periods=1:start_duration=0.02:start_threshold=-45dB")
        filters.append("areverse,silenceremove=start_periods=1:start_duration=0.03:start_threshold=-45dB,areverse")
    filters.append(f"afade=t=in:st=0:d={fade_sec:.4f}")

    _run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-i", str(src),
        "-af", ",".join(filters),
        "-c:a", "pcm_s16le", "-ar", str(sample_rate), "-ac", "1",
        str(dst),
    ])

    post_dur = _probe_audio(dst)["duration_sec"]
    if post_dur > fade_sec * 3:
        fade_out_start = max(0.0, post_dur - fade_sec)
        tmp_fade = dst.with_suffix(".fade.wav")
        _run([
            "ffmpeg", "-y", "-loglevel", "error",
            "-i", str(dst),
            "-af", f"afade=t=out:st={fade_out_start:.4f}:d={fade_sec:.4f}",
            "-c:a", "pcm_s16le", "-ar", str(sample_rate), "-ac", "1",
            str(tmp_fade),
        ])
        tmp_fade.replace(dst)
        return _probe_audio(dst)["duration_sec"]
    return post_dur


def _make_silence(dst: Path, duration_sec: float, sample_rate: int) -> None:
    _run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "lavfi", "-i", f"anullsrc=r={sample_rate}:cl=mono",
        "-t", f"{duration_sec:.4f}",
        "-c:a", "pcm_s16le", str(dst),
    ])


def polish_voice(args: argparse.Namespace) -> dict[str, Any]:
    _check_ffmpeg()
    input_paths = _collect_inputs(args.inputs, args.input_dir)
    out_path = Path(args.output).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    sample_rate = int(args.sample_rate)
    target_lufs = float(args.target_lufs)
    pause_sec = float(args.pause_sec)
    pause_jitter_sec = max(0.0, float(args.pause_jitter_ms) / 1000.0)
    trim_head_ms = float(args.trim_head_ms)
    fade_ms = float(args.fade_ms)
    preset = str(args.preset)
    rng = random.Random(int(args.seed))

    with tempfile.TemporaryDirectory(prefix="tts_polish_") as tmp_str:
        tmp = Path(tmp_str)
        stitched = tmp / "stitched.wav"

        if len(input_paths) == 1:
            single_clean = tmp / "single_clean.wav"
            _process_clip(input_paths[0], single_clean, trim_head_ms, fade_ms, sample_rate, trim_silence=False)
            if args.compress_single_pauses:
                _run([
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-i", str(single_clean),
                    "-af", (
                        f"silenceremove=stop_periods=-1:stop_duration={pause_sec:.3f}"
                        ":stop_threshold=-42dB:stop_silence=0.22"
                    ),
                    "-c:a", "pcm_s16le", "-ar", str(sample_rate), "-ac", "1",
                    str(stitched),
                ])
            else:
                shutil.copy2(single_clean, stitched)
        else:
            concat_lines: list[str] = []
            for idx, src in enumerate(input_paths):
                clip_out = tmp / f"clip_{idx:04d}.wav"
                _process_clip(src, clip_out, trim_head_ms, fade_ms, sample_rate, trim_silence=not args.keep_clip_silence)
                p_str = str(clip_out).replace("\\", "/").replace("'", "'\\''")
                concat_lines.append(f"file '{p_str}'")
                if pause_sec > 0 and idx < len(input_paths) - 1:
                    jitter = rng.uniform(-pause_jitter_sec, pause_jitter_sec) if pause_jitter_sec > 0 else 0.0
                    cur_pause = max(0.12, pause_sec + jitter)
                    sil = tmp / f"pause_{idx:04d}.wav"
                    _make_silence(sil, cur_pause, sample_rate)
                    s_str = str(sil).replace("\\", "/").replace("'", "'\\''")
                    concat_lines.append(f"file '{s_str}'")

            concat_list = tmp / "concat.txt"
            concat_list.write_text("\n".join(concat_lines), encoding="utf-8")
            _run([
                "ffmpeg", "-y", "-loglevel", "error",
                "-f", "concat", "-safe", "0", "-i", str(concat_list),
                "-c:a", "pcm_s16le", "-ar", str(sample_rate), "-ac", "1",
                str(stitched),
            ])

        # Step 3: Broadcast vocal shaping (pro preset) + band-limited room early reflection
        echo_gain = 0.0 if args.no_room else max(0.0, min(0.15, float(args.echo_level)))
        pre_norm = tmp / "pre_norm.wav"

        if preset == "pro":
            vocal_chain = (
                "highpass=f=80,lowpass=f=14000,"
                "equalizer=f=300:width_type=o:w=1.0:g=-2.5,"
                "equalizer=f=2500:width_type=o:w=1.5:g=1.5,"
                "deesser=i=0.4:m=0.5:f=0.5:s=o,"
                "acompressor=threshold=-20dB:ratio=2.5:attack=15:release=150:makeup=1.5"
            )
            if echo_gain > 0:
                _run([
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-i", str(stitched),
                    "-filter_complex", (
                        f"[0:a]{vocal_chain},asplit=2[dryv][wetin];"
                        f"[wetin]highpass=f=300,lowpass=f=5500,aecho=0.9:0.9:16|31:{echo_gain:.3f}|{echo_gain * 0.5:.3f},volume=-10dB[wetv];"
                        "[dryv][wetv]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[out]"
                    ),
                    "-map", "[out]", "-c:a", "pcm_s16le", "-ar", str(sample_rate), "-ac", "1",
                    str(pre_norm),
                ])
            else:
                _run([
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-i", str(stitched),
                    "-af", vocal_chain,
                    "-c:a", "pcm_s16le", "-ar", str(sample_rate), "-ac", "1",
                    str(pre_norm),
                ])
        else:
            if echo_gain > 0:
                _run([
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-i", str(stitched),
                    "-af", f"aecho=0.95:0.95:18|35:{echo_gain:.3f}|{echo_gain * 0.5:.3f}",
                    "-c:a", "pcm_s16le", "-ar", str(sample_rate), "-ac", "1",
                    str(pre_norm),
                ])
            else:
                shutil.copy2(stitched, pre_norm)

        # Step 4: Two-pass EBU R128 loudness normalization
        measured_pre = _measure_loudness(pre_norm, target_lufs)
        normalized = tmp / "normalized.wav"
        ln_filter = (
            f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11.0:"
            f"measured_I={measured_pre['input_i']}:measured_TP={measured_pre['input_tp']}:"
            f"measured_LRA={measured_pre['input_lra']}:measured_thresh={measured_pre['input_thresh']}:"
            f"offset={measured_pre['target_offset']}:linear=true"
        )
        _run([
            "ffmpeg", "-y", "-loglevel", "error",
            "-i", str(pre_norm),
            "-af", ln_filter,
            "-c:a", "pcm_s16le", "-ar", str(sample_rate), "-ac", "1",
            str(normalized),
        ])

        # Step 5: Subtle Room Tone ambience bed
        final_wav = tmp / "final.wav"
        room_tone_mode = "disabled"
        if args.no_room:
            shutil.copy2(normalized, final_wav)
        else:
            norm_dur = _probe_audio(normalized)["duration_sec"]
            room_db = float(args.room_tone_db)

            if args.room_tone:
                rt_path = Path(args.room_tone)
                if not rt_path.is_file():
                    raise FileNotFoundError(f"Room tone file not found: {rt_path}")
                room_tone_mode = f"custom:{rt_path.name}"
                _run([
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-i", str(normalized),
                    "-stream_loop", "-1", "-i", str(rt_path),
                    "-filter_complex", (
                        f"[1:a]aresample={sample_rate},aformat=channel_layouts=mono,"
                        f"atrim=0:{norm_dur:.4f},asetpts=PTS-STARTPTS,"
                        f"highpass=f=70,lowpass=f=2400,volume={room_db:.1f}dB[n];"
                        "[0:a][n]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[out]"
                    ),
                    "-map", "[out]",
                    "-c:a", "pcm_s16le", "-ar", str(sample_rate), "-ac", "1",
                    str(final_wav),
                ])
            else:
                room_tone_mode = "synthetic_pink"
                _run([
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-i", str(normalized),
                    "-f", "lavfi", "-i", f"anoisesrc=color=pink:r={sample_rate}:d={norm_dur + 0.5:.4f}",
                    "-filter_complex", (
                        f"[1:a]aformat=channel_layouts=mono,atrim=0:{norm_dur:.4f},"
                        f"highpass=f=80,lowpass=f=1800,volume={room_db:.1f}dB[n];"
                        "[0:a][n]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[out]"
                    ),
                    "-map", "[out]",
                    "-c:a", "pcm_s16le", "-ar", str(sample_rate), "-ac", "1",
                    str(final_wav),
                ])

        # Step 6: Export to target format
        ext = out_path.suffix.lower()
        if ext == ".mp3":
            _run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(final_wav), "-b:a", "192k", "-ar", str(sample_rate), str(out_path)])
        elif ext in (".m4a", ".aac"):
            _run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(final_wav), "-c:a", "aac", "-b:a", "192k", "-ar", str(sample_rate), str(out_path)])
        else:
            shutil.copy2(final_wav, out_path)

    final_probe = _probe_audio(out_path)
    final_loudness = _measure_loudness(out_path, target_lufs)

    return {
        "ok": True,
        "output": str(out_path),
        "clips_count": len(input_paths),
        "mode": "single_track" if len(input_paths) == 1 else "multi_clip",
        "params": {
            "preset": preset,
            "trim_head_ms": trim_head_ms,
            "fade_ms": fade_ms,
            "pause_sec": pause_sec,
            "pause_jitter_ms": float(args.pause_jitter_ms),
            "target_lufs": target_lufs,
            "room_tone_mode": room_tone_mode,
            "room_tone_db": None if args.no_room else float(args.room_tone_db),
            "echo_level": 0.0 if args.no_room else float(args.echo_level),
        },
        "measured": {
            "duration_sec": final_probe["duration_sec"],
            "sample_rate": final_probe["sample_rate"],
            "channels": final_probe["channels"],
            "lufs": round(final_loudness["input_i"], 2),
            "true_peak_dbtp": round(final_loudness["input_tp"], 2),
            "lra_lu": round(final_loudness["input_lra"], 2),
        },
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Polish TTS dry voice audio: broadcast EQ, de-esser, pause tightening, EBU R128 loudnorm, and room ambience.")
    p.add_argument("--inputs", nargs="+", help="One or more input audio files in order.")
    p.add_argument("--input-dir", help="Directory containing sentence clips (sorted naturally by filename).")
    p.add_argument("--output", required=True, help="Output audio path (recommended .wav for 48kHz lossless).")
    p.add_argument("--preset", choices=["basic", "pro"], default="pro", help="Processing preset: 'pro' (broadcast EQ/de-esser/compressor + damped room) or 'basic' (3-step light chain).")
    p.add_argument("--trim-head-ms", type=float, default=40.0, help="Trim leading artifact per clip in ms (default: 40; typical 20-100).")
    p.add_argument("--fade-ms", type=float, default=12.0, help="Anti-click micro fade-in/out in ms (default: 12).")
    p.add_argument("--pause-sec", type=float, default=0.30, help="Inter-sentence pause in seconds (default: 0.30; typical 0.25-0.36).")
    p.add_argument("--pause-jitter-ms", type=float, default=35.0, help="Natural +/- random jitter in ms for multi-clip pauses (default: 35).")
    p.add_argument("--seed", type=int, default=42, help="Random seed for deterministic pause jitter (default: 42).")
    p.add_argument("--target-lufs", type=float, default=-15.0, help="Target integrated loudness in LUFS (default: -15.0; typical -14 to -16).")
    p.add_argument("--sample-rate", type=int, default=48000, help="Output sample rate in Hz (default: 48000).")
    p.add_argument("--room-tone", help="Optional path to a 1s+ real room-tone audio sample to loop as ambient floor.")
    p.add_argument("--room-tone-db", type=float, default=-44.0, help="Ambient room tone gain in dB (default: -44.0).")
    p.add_argument("--echo-level", type=float, default=0.05, help="Subtle small-room early reflection gain 0.0-0.15 (default: 0.05).")
    p.add_argument("--no-room", action="store_true", help="Skip room reflection and ambient room-tone bed.")
    p.add_argument("--keep-clip-silence", action="store_true", help="Do not trim leading/trailing silence before stitching clips.")
    p.add_argument("--compress-single-pauses", action="store_true", default=True, help="Compress long >0.6s pauses in single-track mode.")
    p.add_argument("--json", action="store_true", help="Print structured JSON summary.")
    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        report = polish_voice(args)
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        m = report["measured"]
        print(
            f"OK [{report['params']['preset']}]: {report['output']} | clips={report['clips_count']} | "
            f"{m['duration_sec']}s | {m['sample_rate']}Hz | {m['lufs']} LUFS (TP {m['true_peak_dbtp']} dBTP)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
