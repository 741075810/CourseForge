# 视频/音频转文字部署说明

## 1. Whisper-WebUI 怎么启动

双击：

```bat
D:\Projects\start_whisper_webui.bat
```

启动后浏览器打开：

```text
http://localhost:7860
```

本机已检测到 FFmpeg：

```text
D:\Tools\ffmpeg\bin\ffmpeg.exe
```

启动脚本会自动把 `D:\Tools\ffmpeg\bin` 加入本次运行 PATH。如果你希望在任意 PowerShell 窗口直接使用 `ffmpeg`，可以再把 `D:\Tools\ffmpeg\bin` 加入系统 PATH。

如需重新安装 WebUI 依赖，可进入 `D:\Projects\Whisper-WebUI` 执行：

```bat
Install.bat
```

## 2. Whisper-WebUI 怎么上传视频并导出 txt / srt / vtt

1. 启动 WebUI 后打开 `http://localhost:7860`。
2. 在页面中选择上传音频或视频文件。
3. 选择识别模型、语言和输出格式。
4. 开始转写。
5. 完成后在页面下载 `txt`、`srt`、`vtt` 等字幕/文本文件。

## 3. WhisperX 怎么拖拽视频转文字

把 `mp4`、`mp3`、`wav`、`wmv`、`mkv` 文件拖到：

```bat
D:\Projects\transcribe_with_whisperx.bat
```

脚本默认参数：

```text
--model medium
--language zh
--output_format all
--output_dir D:\Projects\transcripts
```

如果检测到 NVIDIA GPU，会使用：

```text
--device cuda --compute_type float16
```

如果没有检测到 NVIDIA GPU，会使用：

```text
--device cpu --compute_type int8
```

## 4. WhisperX 命令行怎么手动运行

PowerShell 示例：

```powershell
& D:\Projects\whisperx_env\Scripts\whisperx.exe "D:\path\to\video.mp4" --model medium --language zh --output_format all --output_dir D:\Projects\transcripts --device cuda --compute_type float16
```

CPU 或显存不足时：

```powershell
& D:\Projects\whisperx_env\Scripts\whisperx.exe "D:\path\to\video.mp4" --model medium --language zh --output_format all --output_dir D:\Projects\transcripts --device cpu --compute_type int8
```

## 5. 输出文件在哪里

WhisperX 默认输出到：

```text
D:\Projects\transcripts
```

使用 `--output_format all` 时通常会生成 `txt`、`srt`、`vtt`、`json`、`tsv` 等文件。

## 6. GPU 不够怎么办

可以降低模型或改用 CPU：

```text
--model small
--device cpu
--compute_type int8
```

也可以继续用 GPU 但降低模型：

```text
--model small --device cuda --compute_type float16
```

模型大致从小到大为：`tiny`、`base`、`small`、`medium`、`large`。越大越慢、越占显存。

## 7. 如何开启说话人分离

WhisperX 支持说话人分离，增加：

```text
--diarize --hf_token 你的_Hugging_Face_Token
```

示例：

```powershell
& D:\Projects\whisperx_env\Scripts\whisperx.exe "D:\path\to\video.mp4" --model medium --language zh --output_format all --output_dir D:\Projects\transcripts --device cuda --compute_type float16 --diarize --hf_token 你的_Hugging_Face_Token
```

说话人分离依赖 Hugging Face 上的 PyAnnote 模型，可能需要登录、申请模型权限，并配置 token。

## 8. 常见报错

### 找不到 ffmpeg

现象：提示 `ffmpeg` 不是内部或外部命令，或无法读取音视频。

处理：本机已有 `D:\Tools\ffmpeg\bin\ffmpeg.exe`。启动脚本已自动加入运行 PATH；如果手动命令仍找不到，把 `D:\Tools\ffmpeg\bin` 加入系统 PATH。重新打开 PowerShell 后运行：

```powershell
ffmpeg -version
```

### Python 版本不匹配

Whisper-WebUI 推荐 Python 3.10 到 3.12。当前检测到 Python 3.12.7，版本符合推荐范围。

### CUDA / torch 安装失败

先确认显卡驱动可用：

```powershell
nvidia-smi
```

如果仍失败，可以先用 CPU 参数运行 WhisperX：

```text
--device cpu --compute_type int8
```

### 显存不足

现象：出现 CUDA out of memory 或显存不足。

处理：改小模型，例如 `small`，或改用：

```text
--device cpu --compute_type int8
```

### Hugging Face token 未配置

普通转写不一定需要 token；开启说话人分离时通常需要：

```text
--diarize --hf_token 你的_Hugging_Face_Token
```

如果提示无权限，请到 Hugging Face 登录并申请对应 PyAnnote 模型访问权限。
