# tts-voice-polish (v0.2.0)

把分句或单轨 AI TTS 干声处理成贴近真实房间口播的 Agent Skill 与零依赖 FFmpeg 音频后处理工具。

## 为什么做这个工具（v0.2.0 升级亮点）

很多 AI 克隆声音听起来假，问题往往不在音色本身，而在**声学细节**：分句开头有微弱杂音、句间停顿死板、高频齿音刺耳、整体响度偏低，以及停顿处像真空录音棚一样死寂。

`tts-voice-polish` 提供两档预设：
- **`--preset pro`（默认，广播级 6 步链）**：段首残音裁剪 + 防咔哒微淡化 + 带随机微抖动的自然句间停顿（打破机械节拍器感）+ 广播级 EQ（80Hz 高通 / 14kHz 低通 / 衰减 300Hz 纸盒闷感 / 微提 2.5kHz 清晰度）+ 专用消齿音（`deesser`）+ 2.5:1 温和动态压缩 + 频段裁剪小书房早反射（混响前切 `<300Hz` 与 `>5.5kHz` 防放大齿音）+ 双遍 EBU R128 响度对齐（默认 `-15 LUFS`）+ 真实/合成 Room Tone 底噪铺底。
- **`--preset basic`（轻量 3 步链）**：仅做段首裁剪与停顿压顺 + 双遍响度对齐 + 微弱房间底噪，适合本身素质极高的 48kHz 无损复刻干声。

## 安装与配置

- 将本仓库放入任意支持 `SKILL.md` 的 Agent Skill 目录即可使用，也可以直接当独立命令行工具运行 `scripts/polish_voice.py`。
- **零配置要求**：无需 API Key、环境变量或额外配置文件，只要本机已安装 Python 3.10+ 和 `ffmpeg` / `ffprobe` 即可直接运行。

## 依赖与兼容范围

- Python 3.10+（仅使用标准库，零第三方依赖）
- 系统 PATH 中可用的 `ffmpeg` 与 `ffprobe`
- 已在 Windows（FFmpeg 9.1 / Python 3.12）实机通过自动化测试；macOS 与 Linux 通用

## 快速使用

```bash
# 1. 多分句干声拼接润色（默认 pro 预设，带 ±35ms 自然停顿微抖动）
python scripts/polish_voice.py --input-dir ./clips --output ./voice_polished.wav --json

# 2. 轻量 3 步预设（适合高质量无损复刻干声）
python scripts/polish_voice.py --inputs ./raw.wav --preset basic --output ./voice_basic.wav --json

# 3. 叠入 1 秒真实书房环境底噪（Room Tone）
python scripts/polish_voice.py --inputs ./raw.wav --room-tone ./room_tone.wav --output ./voice_room.wav --json
```

## 数据边界与输出

- 全程在本地调用 FFmpeg 处理，不联网、不上传任何音频文件，也不读写外部密钥。
- 默认输出 `48kHz` 单声道无损 `.wav`（也可按输出后缀导出 `.mp3` / `.m4a`），并可通过 `--json` 输出实测时长、采样率、LUFS 响度、LRA 与 True Peak 客观验收报告。
