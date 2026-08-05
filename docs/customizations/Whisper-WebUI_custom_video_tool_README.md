# Whisper-WebUI 本地课程视频处理工具说明

## 1. 启动方式

运行：

```text
D:\Projects\start_whisper_webui.bat
```

访问：

```text
http://127.0.0.1:7860
```

## 2. 已新增功能

- TXT / SRT / WebVTT 多格式同时导出
- 硬字幕烧录标签页
- 支持 SRT / VTT / ASS 字幕
- 支持打开输出文件夹
- 支持停止当前硬字幕烧录任务
- 支持 CPU / GPU / AV1 多编码方案
- 已做浅色课程视频处理工作台 UI 美化

## 3. 支持的编码方案

- CPU - libx264 兼容优先
- CPU - libx264 极致压缩
- CPU - libx265 高压缩
- CPU - libx265 极致压缩
- GPU - h264_nvenc 快速
- GPU - h264_nvenc 高质量
- GPU - h265_nvenc 高压缩
- GPU - av1_nvenc 极致压缩

## 4. 推荐选择

### 日常课程归档

- 编码方案：GPU - h265_nvenc 高压缩
- 质量值：24

### 文件尽量小且播放器支持 AV1

- 编码方案：GPU - av1_nvenc 极致压缩
- 质量值：28

### 兼容性最强

- 编码方案：CPU - libx264 兼容优先
- 质量值：23

### 极致压缩且不怕慢

- 编码方案：CPU - libx265 极致压缩
- 质量值：25~27

## 5. 输出目录

字幕输出目录：

```text
D:\Projects\Whisper-WebUI\outputs\subtitles\<model_name>\<source_stem>.txt
D:\Projects\Whisper-WebUI\outputs\subtitles\<model_name>\<source_stem>.srt
D:\Projects\Whisper-WebUI\outputs\subtitles\<model_name>\<source_stem>.vtt
```

硬字幕视频输出目录：

```text
D:\Projects\Whisper-WebUI\outputs\burned_subtitles\<encoding_profile_suffix>
```

日志预留目录：

```text
D:\Projects\Whisper-WebUI\outputs\logs
```

- 字幕输出按模型分目录，方便比较 medium、large-v3-turbo、large-v3 等模型的识别结果。
- 同一模型的所有字幕直接放在模型文件夹下，不再为每个视频创建子文件夹。
- 文件名冲突时自动追加 `_001`、`_002`，不会覆盖已有文件。
- 硬字幕视频按编码方案分目录，方便区分 h265_nvenc_hq、av1_nvenc_extreme 等不同输出。
- 旧 `outputs` 中已有文件不会自动迁移。

## 6. 注意事项

- 后续执行 `git pull` 更新官方 Whisper-WebUI 时可能产生冲突。
- 更新官方代码前应保留 patch 文件。
- 如果本地改动丢失，可以尝试重新应用 patch。
- 模型缓存不要随意删除。
- `-bad` 结尾的旧损坏模型缓存确认不用后可以删除。

补丁文件：

```text
D:\Projects\Whisper-WebUI\docs\customizations\Whisper-WebUI_custom_video_tool_patch.diff
```

## 7. 文件整理后的路径

- 主启动脚本：
  `D:\Projects\Whisper-WebUI\scripts\start_whisper_webui.bat`
- 兼容启动入口：
  `D:\Projects\start_whisper_webui.bat`
- WhisperX 拖拽脚本：
  `D:\Projects\whisperX\scripts\transcribe_with_whisperx.bat`
- WhisperX 兼容拖拽入口：
  `D:\Projects\transcribe_with_whisperx.bat`
- 最新完整补丁：
  `D:\Projects\Whisper-WebUI\docs\customizations\Whisper-WebUI_custom_video_tool_patch.diff`
- 旧补丁归档：
  `D:\Projects\Whisper-WebUI\docs\customizations\archive`

## 8. UI 布局说明

- WebUI 主容器已水平居中。
- 页面最大宽度为 `1280px`，宽屏下不会贴靠浏览器左侧。
- 文件页和硬字幕烧录页均已居中。
- UI 使用浅色课程视频处理工作台风格。
- 本次 CSS 调整不影响转写、硬字幕烧录、多格式输出、批量烧录及 CPU/GPU/AV1 编码方案。
