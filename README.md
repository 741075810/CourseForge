# CourseForge（课影工坊）

一个面向本地课程视频的转写、字幕导出、批量匹配和硬字幕烧录工作台。项目基于 [Whisper-WebUI](https://github.com/jhj0517/Whisper-WebUI) 定制，保留原有 Whisper、faster-whisper、翻译、VAD、UVR 和说话人分离能力。

## 主要功能

- TXT / SRT / WebVTT 多格式同时导出，转写只执行一次
- 字幕按模型保存到 `outputs/subtitles/<model_name>/`
- 单个视频硬字幕烧录，支持 SRT / VTT / ASS
- 多视频与多字幕批量上传，按文件名主干自动匹配并逐个烧录
- CPU / NVIDIA GPU / AV1 共 8 种编码方案
- 单任务停止与批量停止，避免把未完成视频作为成功结果
- 输出文件自动添加编码方案后缀并防止覆盖
- 浅色课程视频处理工作台 UI，支持 1280px 居中布局
- 页面防自动翻译，避免浏览器污染文件名和匹配结果

## 编码方案

- CPU - libx264 兼容优先
- CPU - libx264 极致压缩
- CPU - libx265 高压缩
- CPU - libx265 极致压缩
- GPU - h264_nvenc 快速
- GPU - h264_nvenc 高质量
- GPU - h265_nvenc 高压缩
- GPU - av1_nvenc 极致压缩

AV1 压缩效率较高，但播放器兼容性低于 H.264/H.265。面向系统播放器、旧设备或通用分发时，优先选择 H.264。

## 环境要求

- Windows 10/11
- Python 3.10 至 3.12
- FFmpeg
- NVIDIA GPU 为可选项；CPU 编码和 CPU 转写仍可使用

依赖安装方式沿用上游项目。首次使用可运行 `Install.bat`，安装过程会在项目目录创建 `venv`。

## 启动

仓库内提供了本机启动脚本：

```bat
scripts\start_whisper_webui.bat
```

该脚本当前按本机环境使用：

```text
项目目录：D:\Projects\Whisper-WebUI
FFmpeg：D:\Tools\ffmpeg\bin
访问地址：http://127.0.0.1:7860
```

在其他目录或电脑使用时，请先调整脚本中的项目路径与 FFmpeg 路径。也可以使用上游通用入口 `start-webui.bat`。

## 输出目录

```text
outputs/
├─ subtitles/<model_name>/<source_stem>.txt|srt|vtt
├─ burned_subtitles/<encoding_profile_suffix>/*.mp4
└─ logs/
```

模型、虚拟环境、转写结果、烧录视频和测试媒体均通过 `.gitignore` 排除，不包含在仓库中。

## 文档

- [本地部署与使用说明](docs/video_transcribe_README.md)
- [定制功能说明](docs/customizations/Whisper-WebUI_custom_video_tool_README.md)
- [上游 Whisper-WebUI](https://github.com/jhj0517/Whisper-WebUI)

## 许可与致谢

本项目是 [jhj0517/Whisper-WebUI](https://github.com/jhj0517/Whisper-WebUI) 的定制版本，继续遵循仓库中的 [Apache License 2.0](LICENSE)。感谢上游项目及其贡献者。
