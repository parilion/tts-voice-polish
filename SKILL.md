---
name: tts-voice-polish
description: 对分句或单轨 TTS 合成干声做去 AI 真空感后处理：裁剪段首残音、自然微抖动压缩句间停顿、广播级 EQ/消齿音/动态压缩、双遍 EBU R128 响度对齐与房间底噪融合。当用户需要拼接润色配音干声、消除播报感或做数字人声音融合时使用；不用于文案写作、TTS 接口调用或视频剪辑。
license: MIT
compatibility: 脚本仅依赖 Python 3.10+ 标准库与系统 PATH 中的 ffmpeg / ffprobe；已在 Windows 实机验证，macOS 与 Linux 通用。
metadata:
  version: "0.2.0"
---

# tts-voice-polish

把分句或单轨 TTS 合成干声处理成贴近真实房间口播的成片音轨，提供 `pro`（广播级 6 步链，默认）与 `basic`（轻量 3 步链）两档预设，解决分句残音咔哒声、机械固定停顿、高频齿音/纸盒闷感、响度不均与停顿处真空感。

## 执行前检查

1. 确认输入源：多分句音频（文件列表或目录）还是单个干声文件，以及是否有真实环境底噪样本（Room Tone，可选）。
2. 确认输出路径不覆盖用户原始干声；默认输出 `48kHz` 无损 `.wav`（适合口型驱动与二次混音），按需可导出 `.mp3` / `.m4a`。
3. 确认预设选择：音色存在齿音刺耳或低频发闷时用 `--preset pro`（默认）；高素质无损复刻干声追求极简透明时可用 `--preset basic`。
4. 所有确定性音频处理统一调用 [polish_voice.py](scripts/polish_voice.py)，不手工拼凑长 FFmpeg 命令。

## 核心参数标准

| 处理环节 | 默认参数 | 推荐区间 | 解决的问题 |
| --- | --- | --- | --- |
| 处理预设 | `--preset pro` | `pro` / `basic` | `pro` 增加广播 EQ（80Hz/14kHz、-2.5dB@300Hz、+1.5dB@2.5kHz）、消齿音与 2.5:1 压缩 |
| 段首残音与淡化 | `--trim-head-ms 40 --fade-ms 12` | `20–100` ms / `8–20` ms | 切掉分句开头残音并消除硬切咔哒断音 |
| 自然抖动停顿 | `--pause-sec 0.30 --pause-jitter-ms 35` | `0.25–0.36` s / `20–50` ms | 消除机械节拍器感与超过 `0.6s` 的播报拖沓 |
| 双遍响度对齐 | `--target-lufs -15.0` | `-14.0 ~ -16.0` LUFS | EBU R128 线性对齐，防偏小声或削顶爆音 |
| 频段裁剪早反射 | `--echo-level 0.05` | `0.03–0.08` | 混响支路先切 `<300Hz` 与 `>5.5kHz`，补书房空间感且不放大齿音 |
| 环境底噪铺底 | `--room-tone-db -44.0` | `-48 ~ -40` dB | 铺入真实 Room Tone（或带限粉红底噪）消除死寂真空感 |

## 主流程

### 1. 多分句干声拼接润色（推荐）

```text
python <skill-dir>/scripts/polish_voice.py --input-dir "<clips-dir>" --output "<out>/voice_polished.wav" --preset pro --json
```

- 提供 1 秒以上真实环境底噪样本时附加 `--room-tone "<room-tone.wav>"`；未提供时自动合成 `80Hz–1800Hz` 柔和书房粉红底噪。
- 不需要房间声场与底噪时附加 `--no-room`。

### 2. 单轨干声润色

```text
python <skill-dir>/scripts/polish_voice.py --inputs "<raw-voice.wav>" --output "<out>/voice_polished.wav" --preset pro --json
```

### 3. 客观验收

读取脚本返回的 JSON 报告，核对三项客观指标后再交付：

- `ok` 为 `true` 且输出文件存在；
- `measured.lufs` 落在目标响度 `±2.0 LUFS` 区间内，且 `measured.true_peak_dbtp <= -1.0`；
- `measured.sample_rate` 为预期采样率（默认 `48000` Hz）。

## 停止条件与交付边界

- 缺少 `ffmpeg` 或 `ffprobe` 时立即停止，提示用户安装 FFmpeg 并配置 PATH。
- 本 Skill 只负责干声后处理与声场融合；合成新语音、驱动数字人口型或视频剪辑交由对应环节处理。
