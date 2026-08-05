import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Dict, Generator, List, Optional, Set, Tuple

from modules.utils.paths import OUTPUT_DIR


PREFERRED_FFMPEG_PATH = r"D:\Tools\ffmpeg\bin\ffmpeg.exe"
SUPPORTED_VIDEO_EXTENSIONS = {".mp4", ".mkv", ".wmv", ".avi", ".mov", ".flv"}
SUPPORTED_SUBTITLE_EXTENSIONS = {".srt", ".vtt", ".ass"}
_ACTIVE_PROCESS_LOCK = threading.Lock()
_ACTIVE_PROCESS: Optional[subprocess.Popen] = None
_STOP_REQUESTED = False
_BATCH_STOP_REQUESTED = False
SUBTITLE_PRIORITY = {".ass": 0, ".srt": 1, ".vtt": 2}

PROFILE_X264_COMPAT = "CPU - libx264 兼容优先"
PROFILE_X264_EXTREME = "CPU - libx264 极致压缩"
PROFILE_X265_HQ = "CPU - libx265 高压缩"
PROFILE_X265_EXTREME = "CPU - libx265 极致压缩"
PROFILE_H264_NVENC_FAST = "GPU - h264_nvenc 快速"
PROFILE_H264_NVENC_HQ = "GPU - h264_nvenc 高质量"
PROFILE_HEVC_NVENC_HQ = "GPU - h265_nvenc 高压缩"
PROFILE_AV1_NVENC_EXTREME = "GPU - av1_nvenc 极致压缩"

DEFAULT_ENCODING_PROFILE = PROFILE_HEVC_NVENC_HQ
ENCODING_PROFILES = [
    PROFILE_X264_COMPAT,
    PROFILE_X264_EXTREME,
    PROFILE_X265_HQ,
    PROFILE_X265_EXTREME,
    PROFILE_H264_NVENC_FAST,
    PROFILE_H264_NVENC_HQ,
    PROFILE_HEVC_NVENC_HQ,
    PROFILE_AV1_NVENC_EXTREME,
]

CPU_COMPRESSION_LEVELS = ["快速", "平衡", "高压缩", "极致压缩"]
GPU_COMPRESSION_LEVELS = ["快速", "高质量", "高压缩", "极致压缩"]

PROFILE_CONFIG = {
    PROFILE_X264_COMPAT: {
        "encoder": "libx264",
        "quality_mode": "CRF",
        "quality": 23,
        "compression": "平衡",
        "suffix": "_h264_cpu_balanced",
        "description": "兼容性最好，适合任何播放器，速度较慢，文件体积中等。",
    },
    PROFILE_X264_EXTREME: {
        "encoder": "libx264",
        "quality_mode": "CRF",
        "quality": 23,
        "compression": "极致压缩",
        "suffix": "_h264_cpu_extreme",
        "description": "仍然输出 H.264，兼容性好，但编码很慢，文件通常比普通 x264 更小。",
    },
    PROFILE_X265_HQ: {
        "encoder": "libx265",
        "quality_mode": "CRF",
        "quality": 25,
        "compression": "高压缩",
        "suffix": "_h265_cpu_hq",
        "description": "H.265 压缩效率更好，文件通常更小，兼容性略低于 H.264。",
    },
    PROFILE_X265_EXTREME: {
        "encoder": "libx265",
        "quality_mode": "CRF",
        "quality": 26,
        "compression": "极致压缩",
        "suffix": "_h265_cpu_extreme",
        "description": "体积优先，速度很慢，适合重要视频长期归档。",
    },
    PROFILE_H264_NVENC_FAST: {
        "encoder": "h264_nvenc",
        "quality_mode": "CQ",
        "quality": 23,
        "compression": "快速",
        "suffix": "_h264_nvenc_fast",
        "description": "速度最快，适合快速生成，文件可能较大。",
    },
    PROFILE_H264_NVENC_HQ: {
        "encoder": "h264_nvenc",
        "quality_mode": "CQ",
        "quality": 23,
        "compression": "高质量",
        "suffix": "_h264_nvenc_hq",
        "description": "速度快，画质更稳，兼容性好，适合日常使用。",
    },
    PROFILE_HEVC_NVENC_HQ: {
        "encoder": "hevc_nvenc",
        "quality_mode": "CQ",
        "quality": 24,
        "compression": "高压缩",
        "suffix": "_h265_nvenc_hq",
        "description": "推荐课程归档，速度快，文件通常比 H.264 小，兼容性较好。",
    },
    PROFILE_AV1_NVENC_EXTREME: {
        "encoder": "av1_nvenc",
        "quality_mode": "CQ",
        "quality": 28,
        "compression": "极致压缩",
        "suffix": "_av1_nvenc_extreme",
        "description": "压缩效率高，推荐质量值 28~32 时文件通常更小。",
    },
}

LEGACY_PROFILE_ALIASES = {
    "CPU - libx264": PROFILE_X264_COMPAT,
    "cpu": PROFILE_X264_COMPAT,
    "libx264": PROFILE_X264_COMPAT,
    "GPU - h264_nvenc": PROFILE_H264_NVENC_FAST,
    "gpu": PROFILE_H264_NVENC_FAST,
    "h264_nvenc": PROFILE_H264_NVENC_FAST,
}


def _resolve_ffmpeg() -> Optional[str]:
    if os.path.isfile(PREFERRED_FFMPEG_PATH):
        return PREFERRED_FFMPEG_PATH
    return shutil.which("ffmpeg")


def _normalize_uploaded_path(uploaded_file) -> Optional[str]:
    if uploaded_file is None:
        return None
    if isinstance(uploaded_file, str):
        return uploaded_file
    return getattr(uploaded_file, "name", None)


def _safe_output_prefix(output_prefix: str) -> str:
    output_prefix = (output_prefix or "burned_subtitles").strip()
    output_prefix = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", output_prefix)
    return output_prefix or "burned_subtitles"


def detect_supported_encoders(ffmpeg_path: str) -> Set[str]:
    completed = subprocess.run(
        [ffmpeg_path, "-hide_banner", "-encoders"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
    )
    output = f"{completed.stdout}\n{completed.stderr}"
    encoder_names = {"libx264", "libx265", "h264_nvenc", "hevc_nvenc", "av1_nvenc", "libsvtav1"}
    return {encoder for encoder in encoder_names if encoder in output}


def get_encoding_profile_ui(encoding_profile: str) -> Dict:
    profile = LEGACY_PROFILE_ALIASES.get(encoding_profile, encoding_profile)
    config = PROFILE_CONFIG.get(profile, PROFILE_CONFIG[DEFAULT_ENCODING_PROFILE])
    is_cpu = profile.startswith("CPU")
    compatibility_guide = (
        "腾讯视频、系统自带播放器、老设备：优先选择 CPU - libx264 兼容优先或 "
        "GPU - h264_nvenc 高质量。VLC、Chrome、Edge、现代设备：可选择 "
        "GPU - h265_nvenc 高压缩或 GPU - av1_nvenc 极致压缩。"
    )
    if "h264" in profile.lower():
        recommended_use = "日常播放与广泛分发"
        note = "文件通常比 H.265 或 AV1 更大"
    elif "av1" in profile.lower():
        recommended_use = "现代播放器、长期归档、追求更小体积"
        note = (
            "AV1 兼容性低于 H.264/H.265，部分播放器如腾讯视频可能无法播放；"
            "如需通用兼容，请选择 GPU - h264_nvenc 高质量或 CPU - libx264 兼容优先"
        )
    else:
        recommended_use = "课程视频归档"
        note = "兼容性略低于 H.264"
    return {
        "profile": profile,
        "quality": config["quality"],
        "compression_choices": CPU_COMPRESSION_LEVELS if is_cpu else GPU_COMPRESSION_LEVELS,
        "compression": config["compression"],
        "description": (
            '<div class="profile-title">编码方案说明</div>'
            '<div class="profile-grid">'
            f"<div><strong>当前方案：</strong>{profile}</div>"
            f"<div><strong>推荐用途：</strong>{recommended_use}</div>"
            f"<div><strong>优点：</strong>{config['description']}</div>"
            f"<div><strong>注意：</strong>{note}</div>"
            f"<div style='grid-column: 1 / -1'><strong>播放器建议：</strong>{compatibility_guide}</div>"
            "</div>"
        ),
    }


def _register_active_process(process: subprocess.Popen) -> None:
    global _ACTIVE_PROCESS, _STOP_REQUESTED
    with _ACTIVE_PROCESS_LOCK:
        _ACTIVE_PROCESS = process
        _STOP_REQUESTED = False


def _clear_active_process(process: subprocess.Popen) -> bool:
    global _ACTIVE_PROCESS, _STOP_REQUESTED
    with _ACTIVE_PROCESS_LOCK:
        if _ACTIVE_PROCESS is not process:
            return False
        stop_requested = _STOP_REQUESTED
        _ACTIVE_PROCESS = None
        _STOP_REQUESTED = False
        return stop_requested


def stop_subtitle_burn() -> str:
    global _STOP_REQUESTED
    with _ACTIVE_PROCESS_LOCK:
        process = _ACTIVE_PROCESS
        if process is None or process.poll() is not None:
            return "当前没有正在运行的硬字幕烧录任务。"
        _STOP_REQUESTED = True

    process.terminate()
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    return "已请求停止硬字幕烧录任务。"


def stop_batch_subtitle_burn() -> str:
    global _BATCH_STOP_REQUESTED, _STOP_REQUESTED
    with _ACTIVE_PROCESS_LOCK:
        _BATCH_STOP_REQUESTED = True
        process = _ACTIVE_PROCESS
        if process is None or process.poll() is not None:
            return "已请求停止批量硬字幕烧录任务。"
        _STOP_REQUESTED = True

    process.terminate()
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    return "已请求停止批量硬字幕烧录任务。"


def _normalize_uploaded_paths(uploaded_files) -> List[str]:
    if not uploaded_files:
        return []
    paths = []
    for uploaded_file in uploaded_files:
        path = _normalize_uploaded_path(uploaded_file)
        if path:
            paths.append(path)
    return paths


def match_video_subtitle_files(video_files, subtitle_files) -> Dict:
    video_paths = _normalize_uploaded_paths(video_files)
    subtitle_paths = _normalize_uploaded_paths(subtitle_files)
    videos = [
        path for path in video_paths
        if Path(path).suffix.lower() in SUPPORTED_VIDEO_EXTENSIONS
    ]
    valid_subtitles = [
        path for path in subtitle_paths
        if Path(path).suffix.lower() in SUPPORTED_SUBTITLE_EXTENSIONS
    ]
    txt_subtitles = [
        path for path in subtitle_paths
        if Path(path).suffix.lower() == ".txt"
    ]

    subtitles_by_stem = {}
    for subtitle_path in valid_subtitles:
        subtitles_by_stem.setdefault(Path(subtitle_path).stem.lower(), []).append(subtitle_path)

    matched_pairs = []
    unmatched_videos = []
    conflicts = []
    used_subtitles = set()
    for video_path in videos:
        stem_key = Path(video_path).stem.lower()
        candidates = subtitles_by_stem.get(stem_key, [])
        if not candidates:
            unmatched_videos.append(video_path)
            continue
        candidates = sorted(
            candidates,
            key=lambda path: (
                SUBTITLE_PRIORITY.get(Path(path).suffix.lower(), 99),
                Path(path).name.lower(),
            ),
        )
        selected = candidates[0]
        used_subtitles.add(selected)
        matched_pairs.append({
            "video": video_path,
            "subtitle": selected,
            "stem": Path(video_path).stem,
        })
        if len(candidates) > 1:
            conflicts.append({
                "stem": Path(video_path).stem,
                "candidates": candidates,
                "selected": selected,
            })

    unmatched_subtitles = [
        path for path in valid_subtitles
        if path not in used_subtitles
    ]
    lines = ["匹配成功："]
    if matched_pairs:
        lines.extend(
            f"{index}. {Path(pair['video']).name}  +  {Path(pair['subtitle']).name}"
            for index, pair in enumerate(matched_pairs, 1)
        )
    else:
        lines.append("无")

    lines.extend(["", "未匹配视频："])
    lines.extend(f"* {Path(path).name}" for path in unmatched_videos)
    if not unmatched_videos:
        lines.append("无")

    lines.extend(["", "未匹配字幕："])
    lines.extend(f"* {Path(path).name}" for path in unmatched_subtitles)
    if not unmatched_subtitles:
        lines.append("无")

    lines.extend(["", "冲突："])
    if conflicts:
        for conflict in conflicts:
            names = "、".join(Path(path).name for path in conflict["candidates"])
            lines.append(
                f"* {conflict['stem']} 存在多个字幕：{names}；"
                f"已按 ASS > SRT > VTT 选择 {Path(conflict['selected']).name}"
            )
    else:
        lines.append("无")

    if txt_subtitles:
        lines.extend([
            "",
            "TXT 提示：",
            "TXT 不包含时间戳，不能直接烧录硬字幕，请使用 SRT / VTT / ASS。",
        ])
        lines.extend(f"* {Path(path).name}" for path in txt_subtitles)

    return {
        "matched_pairs": matched_pairs,
        "unmatched_videos": unmatched_videos,
        "unmatched_subtitles": unmatched_subtitles,
        "conflicts": conflicts,
        "txt_subtitles": txt_subtitles,
        "preview_text": "\n".join(lines),
    }


def preview_batch_matches(video_files, subtitle_files) -> str:
    return match_video_subtitle_files(video_files, subtitle_files)["preview_text"]


def burn_subtitles_batch(
    video_files,
    subtitle_files,
    subtitle_position: str = "底部",
    font_size: int = 24,
    quality_value: int = 24,
    compression_level: str = "高压缩",
    encoding_profile: str = DEFAULT_ENCODING_PROFILE,
) -> Generator[Tuple[List[str], str, str], None, None]:
    global _BATCH_STOP_REQUESTED
    match_result = match_video_subtitle_files(video_files, subtitle_files)
    matched_pairs = match_result["matched_pairs"]
    if not matched_pairs:
        yield [], match_result["preview_text"], "批量任务：0 / 0\n当前阶段：没有可处理的匹配项"
        return

    with _ACTIVE_PROCESS_LOCK:
        _BATCH_STOP_REQUESTED = False

    started_at = time.time()
    successful_outputs = []
    failed_items = []
    item_logs = [match_result["preview_text"]]
    total = len(matched_pairs)
    attempted_count = 0

    for index, pair in enumerate(matched_pairs, 1):
        with _ACTIVE_PROCESS_LOCK:
            if _BATCH_STOP_REQUESTED:
                break

        video_name = Path(pair["video"]).name
        attempted_count = index
        item_logs.append(f"\n[{index}/{total}] 开始处理：{video_name}")
        final_output = None
        final_log = ""
        for output_path, log, progress in burn_subtitles_to_video_with_progress(
            pair["video"],
            pair["subtitle"],
            pair["stem"],
            subtitle_position,
            font_size,
            quality_value,
            compression_level,
            encoding_profile,
            avoid_overwrite=True,
        ):
            if output_path is not None:
                final_output = output_path
            if log:
                final_log = log
            current_progress = progress.replace("当前阶段：", "当前阶段：", 1)
            yield successful_outputs, "\n".join(item_logs), (
                f"批量任务：{index} / {total}\n"
                f"当前文件：{video_name}\n"
                f"{current_progress}\n"
                f"批量已用时间：{format_duration(time.time() - started_at)}"
            )

        with _ACTIVE_PROCESS_LOCK:
            batch_stopped = _BATCH_STOP_REQUESTED
        if batch_stopped:
            item_logs.append(f"[{index}/{total}] 已停止：{video_name}")
            break
        if final_output and os.path.isfile(final_output):
            successful_outputs.append(final_output)
            item_logs.append(f"[{index}/{total}] 成功：{Path(final_output).name}")
        else:
            failed_items.append(video_name)
            item_logs.append(f"[{index}/{total}] 失败：{video_name}\n{final_log}")

    with _ACTIVE_PROCESS_LOCK:
        batch_stopped = _BATCH_STOP_REQUESTED
        _BATCH_STOP_REQUESTED = False

    if batch_stopped:
        remaining = [
            Path(pair["video"]).name
            for pair in matched_pairs[attempted_count:]
        ]
        item_logs.append("\n已请求停止批量硬字幕烧录任务。")
        if remaining:
            item_logs.append("未处理文件：" + "、".join(remaining))
        stage = "批量硬字幕烧录已停止"
    else:
        stage = "批量硬字幕烧录完成"

    item_logs.append(
        f"\n汇总：成功 {len(successful_outputs)}，失败 {len(failed_items)}，总匹配 {total}"
    )
    yield successful_outputs, "\n".join(item_logs), (
        f"批量任务：{attempted_count} / {total}\n"
        f"当前阶段：{stage}\n"
        f"总用时：{format_duration(time.time() - started_at)}"
    )


def build_video_encoder_args(
    encoding_profile: str,
    quality_value: int,
    compression_level: str,
) -> List[str]:
    profile = LEGACY_PROFILE_ALIASES.get(encoding_profile, encoding_profile)
    if profile not in PROFILE_CONFIG:
        raise ValueError(f"不支持的编码方案：{encoding_profile}")

    config = PROFILE_CONFIG[profile]
    encoder = config["encoder"]
    quality_value = int(quality_value)

    if encoder in {"libx264", "libx265"}:
        cpu_presets = {
            "快速": "fast",
            "平衡": "medium",
            "高压缩": "slow",
            "极致压缩": "veryslow",
        }
        args = [
            "-c:v", encoder,
            "-crf", str(quality_value),
            "-preset", cpu_presets.get(compression_level, cpu_presets[config["compression"]]),
            "-pix_fmt", "yuv420p",
        ]
        if encoder == "libx265":
            args.extend(["-tag:v", "hvc1"])
        return args

    gpu_presets = {
        "快速": "p5",
        "高质量": "p7",
        "高压缩": "p7",
        "极致压缩": "p7",
    }
    args = [
        "-c:v", encoder,
        "-preset", gpu_presets.get(compression_level, "p7"),
        "-cq", str(quality_value),
    ]

    if profile in {PROFILE_H264_NVENC_HQ, PROFILE_HEVC_NVENC_HQ}:
        args.extend([
            "-tune", "hq",
            "-rc", "vbr",
            "-b:v", "0",
            "-spatial_aq", "1",
            "-temporal_aq", "1",
            "-aq-strength", "8",
            "-rc-lookahead", "32",
            "-bf", "3",
        ])
    elif profile == PROFILE_AV1_NVENC_EXTREME:
        args.extend([
            "-rc", "vbr",
            "-b:v", "0",
            "-spatial_aq", "1",
            "-temporal_aq", "1",
        ])

    args.extend(["-pix_fmt", "yuv420p"])
    if encoder == "hevc_nvenc":
        args.extend(["-tag:v", "hvc1"])
    return args


def format_duration(seconds: Optional[float]) -> str:
    if seconds is None or seconds < 0:
        return "计算中"
    total_seconds = int(seconds)
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def _get_video_duration(ffmpeg_path: str, video_path: str) -> Optional[float]:
    ffprobe_path = os.path.join(os.path.dirname(ffmpeg_path), "ffprobe.exe")
    if not os.path.isfile(ffprobe_path):
        ffprobe_path = shutil.which("ffprobe")
    if not ffprobe_path:
        return None

    completed = subprocess.run(
        [
            ffprobe_path,
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            video_path,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
    )
    try:
        return float(completed.stdout.strip()) if completed.returncode == 0 else None
    except ValueError:
        return None


def _unsupported_encoder_message(encoder: str) -> str:
    if encoder == "libx265":
        return "当前 FFmpeg 不支持 libx265，请改用 CPU - libx264 或 GPU - h265_nvenc。"
    if encoder == "av1_nvenc":
        return "当前 FFmpeg 不支持 av1_nvenc，请改用 GPU - h265_nvenc 高压缩。"
    return f"当前 FFmpeg 不支持 {encoder}，请改用其他编码方案。"


def burn_subtitles_to_video_with_progress(
    video_file,
    subtitle_file,
    output_prefix: str = "burned_subtitles",
    subtitle_position: str = "底部",
    font_size: int = 24,
    quality_value: int = 24,
    compression_level: str = "高压缩",
    encoding_profile: str = DEFAULT_ENCODING_PROFILE,
    avoid_overwrite: bool = True,
) -> Generator[Tuple[Optional[str], str, str], None, None]:
    start_time = time.time()
    ffmpeg_path = _resolve_ffmpeg()
    if not ffmpeg_path:
        error = f"找不到 FFmpeg，请确认 {PREFERRED_FFMPEG_PATH} 存在。"
        yield None, error, error
        return

    video_path = _normalize_uploaded_path(video_file)
    subtitle_path = _normalize_uploaded_path(subtitle_file)
    if not video_path or not subtitle_path:
        error = "视频文件不能为空。" if not video_path else "字幕文件不能为空。"
        yield None, error, "当前阶段：输入检查失败"
        return
    if not os.path.isfile(video_path) or not os.path.isfile(subtitle_path):
        missing_path = video_path if not os.path.isfile(video_path) else subtitle_path
        error = f"输入文件不存在：{missing_path}"
        yield None, error, "当前阶段：输入检查失败"
        return

    video_extension = Path(video_path).suffix.lower()
    subtitle_extension = Path(subtitle_path).suffix.lower()
    if video_extension not in SUPPORTED_VIDEO_EXTENSIONS:
        error = f"不支持的视频格式：{video_extension}"
        yield None, error, "当前阶段：输入检查失败"
        return
    if subtitle_extension not in SUPPORTED_SUBTITLE_EXTENSIONS:
        error = "字幕扩展名只能是 .srt、.vtt 或 .ass。"
        yield None, error, "当前阶段：输入检查失败"
        return

    profile = LEGACY_PROFILE_ALIASES.get(encoding_profile, encoding_profile)
    if profile not in PROFILE_CONFIG:
        error = f"不支持的编码方案：{encoding_profile}"
        yield None, error, "当前阶段：参数检查失败"
        return
    profile_config = PROFILE_CONFIG[profile]
    encoder = profile_config["encoder"]
    supported_encoders = detect_supported_encoders(ffmpeg_path)
    if encoder not in supported_encoders:
        error = _unsupported_encoder_message(encoder)
        yield None, error, "当前阶段：编码器检查失败"
        return

    font_size = max(12, min(60, int(font_size)))
    quality_value = max(0, min(51, int(quality_value)))
    quality_warnings = []
    if profile == PROFILE_AV1_NVENC_EXTREME and quality_value < 20:
        quality_value = PROFILE_CONFIG[PROFILE_AV1_NVENC_EXTREME]["quality"]
        quality_warnings.append("AV1 质量值过低会导致文件极大，已自动调整为 28。")
    elif quality_value < 18:
        quality_warnings.append(
            "质量值过低会导致文件非常大，H.264/H.265 建议使用 22~26。"
        )
    try:
        video_encoding_args = build_video_encoder_args(profile, quality_value, compression_level)
    except ValueError as error:
        yield None, str(error), "当前阶段：参数检查失败"
        return

    profile_dir_name = profile_config["suffix"].lstrip("_")
    output_dir = os.path.join(OUTPUT_DIR, "burned_subtitles", profile_dir_name)
    os.makedirs(output_dir, exist_ok=True)
    effective_prefix = (
        Path(video_path).stem
        if not output_prefix or output_prefix.strip() == "burned_subtitles"
        else output_prefix
    )
    output_name = f"{_safe_output_prefix(effective_prefix)}{profile_config['suffix']}.mp4"
    output_path = os.path.join(output_dir, output_name)
    if avoid_overwrite and os.path.exists(output_path):
        base_name = Path(output_name).stem
        index = 1
        while os.path.exists(os.path.join(output_dir, f"{base_name}_{index:03d}.mp4")):
            index += 1
        output_path = os.path.join(output_dir, f"{base_name}_{index:03d}.mp4")
    total_duration = _get_video_duration(ffmpeg_path, os.path.abspath(video_path))

    yield None, "", (
        "当前阶段：准备硬字幕烧录\n"
        "进度：0.0%\n"
        "已用时间：00:00:00\n"
        "预计剩余：计算中\n"
        f"编码方案：{profile}"
    )

    process = None
    stop_requested = False
    try:
        with tempfile.TemporaryDirectory(prefix="whisper_webui_burn_") as temp_dir:
            temporary_subtitle_name = f"subtitle{subtitle_extension}"
            shutil.copy2(subtitle_path, os.path.join(temp_dir, temporary_subtitle_name))

            if subtitle_extension == ".ass":
                video_filter = f"ass={temporary_subtitle_name}"
            else:
                alignment = 8 if subtitle_position == "顶部" else 2
                video_filter = (
                    f"subtitles={temporary_subtitle_name}:"
                    f"force_style='FontSize={font_size},Alignment={alignment}'"
                )

            command = [
                ffmpeg_path, "-y", "-i", os.path.abspath(video_path),
                "-vf", video_filter, *video_encoding_args,
                "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
                "-progress", "pipe:1", "-nostats", output_path,
            ]
            process = subprocess.Popen(
                command,
                cwd=temp_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
            )
            _register_active_process(process)
            log_lines = []
            for line in process.stdout:
                line = line.rstrip()
                log_lines.append(line)
                if not line.startswith("out_time_us="):
                    continue
                try:
                    processed_seconds = int(line.split("=", 1)[1]) / 1_000_000
                except ValueError:
                    continue

                elapsed = time.time() - start_time
                progress_value = None
                remaining = None
                if total_duration and total_duration > 0:
                    progress_value = min(processed_seconds / total_duration, 1.0)
                    if progress_value > 0:
                        remaining = max(elapsed / progress_value - elapsed, 0)
                progress_label = (
                    f"{progress_value * 100:.1f}%" if progress_value is not None else "计算中"
                )
                yield None, "", (
                    "当前阶段：硬字幕烧录中\n"
                    f"进度：{progress_label}\n"
                    f"已用时间：{format_duration(elapsed)}\n"
                    f"预计剩余：{format_duration(remaining)}\n"
                    f"编码方案：{profile}"
                )
            return_code = process.wait()
    except Exception as error:
        if process is not None:
            stop_requested = _clear_active_process(process)
        if stop_requested and os.path.isfile(output_path):
            os.remove(output_path)
        if stop_requested:
            yield None, "已请求停止硬字幕烧录任务。", (
                f"当前阶段：硬字幕烧录已停止\n已用时间：{format_duration(time.time() - start_time)}"
            )
            return
        message = f"硬字幕烧录失败：{error}"
        yield None, message, (
            f"当前阶段：硬字幕烧录失败\n已用时间：{format_duration(time.time() - start_time)}"
        )
        return
    finally:
        if process is not None:
            stop_requested = _clear_active_process(process) or stop_requested

    if stop_requested:
        if os.path.isfile(output_path):
            os.remove(output_path)
        yield None, "已请求停止硬字幕烧录任务。", (
            f"当前阶段：硬字幕烧录已停止\n已用时间：{format_duration(time.time() - start_time)}"
        )
        return

    command_text = subprocess.list2cmdline(command)
    log_parts = [
        f"当前编码方案：{profile}",
        f"实际视频编码器：{encoder}",
        f"质量模式：{profile_config['quality_mode']}",
        f"质量值：{quality_value}",
        f"压缩等级：{compression_level}",
        f"FFmpeg 参数：{subprocess.list2cmdline(video_encoding_args)}",
        f"完整命令：{command_text}",
        f"返回码：{return_code}",
        f"检测到的编码器：{', '.join(sorted(supported_encoders))}",
    ]
    log_parts.extend(quality_warnings)
    if "libsvtav1" in supported_encoders:
        log_parts.append("检测到 libsvtav1，本轮未加入 UI。")
    if encoder in {"libx265", "hevc_nvenc"}:
        log_parts.append("兼容性提示：H.265 兼容性略低于 H.264。")
    if encoder == "av1_nvenc":
        log_parts.append("兼容性提示：老播放器或老设备可能不支持 AV1。")

    process_output = "\n".join(log_lines).strip()
    if process_output:
        log_parts.append(f"FFmpeg 输出：\n{process_output}")

    if return_code != 0 or not os.path.isfile(output_path):
        log_parts.append("结果：硬字幕烧录失败。")
        yield None, "\n\n".join(log_parts), (
            f"当前阶段：硬字幕烧录失败\n已用时间：{format_duration(time.time() - start_time)}"
        )
        return

    log_parts.append(f"输出路径：{output_path}")
    log_parts.append(f"硬字幕视频输出目录：{output_dir}")
    elapsed = time.time() - start_time
    yield output_path, "\n\n".join(log_parts), (
        "当前阶段：硬字幕烧录完成\n"
        "进度：100.0%\n"
        f"已用时间：{format_duration(elapsed)}\n"
        "预计剩余：00:00:00\n"
        f"编码方案：{profile}"
    )


def burn_subtitles_to_video(
    video_file,
    subtitle_file,
    output_prefix: str = "burned_subtitles",
    subtitle_position: str = "底部",
    font_size: int = 24,
    quality_value: int = 24,
    compression_level: str = "高压缩",
    encoding_profile: str = DEFAULT_ENCODING_PROFILE,
) -> Tuple[Optional[str], str]:
    result = (None, "")
    for output_path, log, _ in burn_subtitles_to_video_with_progress(
        video_file,
        subtitle_file,
        output_prefix,
        subtitle_position,
        font_size,
        quality_value,
        compression_level,
        encoding_profile,
    ):
        if output_path is not None or log:
            result = output_path, log
    return result
