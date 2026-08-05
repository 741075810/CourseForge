import os
import argparse
import queue
import threading
import time
import gradio as gr
from gradio_i18n import Translate, gettext as _
import yaml

from modules.utils.paths import (FASTER_WHISPER_MODELS_DIR, DIARIZATION_MODELS_DIR, OUTPUT_DIR, WHISPER_MODELS_DIR,
                                 INSANELY_FAST_WHISPER_MODELS_DIR, NLLB_MODELS_DIR, DEFAULT_PARAMETERS_CONFIG_PATH,
                                 UVR_MODELS_DIR, I18N_YAML_PATH)
from modules.utils.files_manager import load_yaml, MEDIA_EXTENSION
from modules.whisper.whisper_factory import WhisperFactory
from modules.translation.nllb_inference import NLLBInference
from modules.ui.htmls import *
from modules.utils.cli_manager import str2bool
from modules.utils.youtube_manager import get_ytmetas
from modules.translation.deepl_api import DeepLAPI
from modules.whisper.data_classes import *
from modules.utils.logger import get_logger
from modules.subtitle_burner import (
    DEFAULT_ENCODING_PROFILE,
    ENCODING_PROFILES,
    burn_subtitles_batch,
    burn_subtitles_to_video_with_progress,
    format_duration,
    get_encoding_profile_ui,
    preview_batch_matches,
    stop_batch_subtitle_burn,
    stop_subtitle_burn,
)


logger = get_logger()

NOTRANSLATE_HEAD = """
<meta name="google" content="notranslate">
<meta http-equiv="Content-Language" content="zh-CN">
"""

NOTRANSLATE_JS = """
() => {
    const markNotranslate = () => {
        document.documentElement.setAttribute("translate", "no");
        document.documentElement.classList.add("notranslate");
        if (document.body) {
            document.body.setAttribute("translate", "no");
            document.body.classList.add("notranslate");
        }
        const root = document.querySelector(".gradio-container");
        if (root) {
            root.setAttribute("translate", "no");
            root.classList.add("notranslate");
        }
    };
    markNotranslate();
    new MutationObserver(markNotranslate).observe(document.documentElement, {
        childList: true,
        subtree: true
    });
}
"""

WORKBENCH_CSS = CSS + """
.notranslate {
    translate: no;
}

.gradio-container {
    width: 100% !important;
    max-width: 1280px !important;
    margin: 0 auto !important;
    padding: 20px 24px 32px !important;
}

.workbench-card {
    background: #ffffff;
    border: 1px solid #e5e7eb;
    border-radius: 16px;
    box-shadow: 0 8px 24px rgba(15, 23, 42, 0.06);
    padding: 16px;
}

.profile-card {
    background: #fff7ed;
    border: 1px solid #fed7aa;
    border-radius: 12px;
    padding: 10px 14px;
}

.profile-card .profile-title {
    color: #9a3412;
    font-size: 14px;
    font-weight: 700;
    margin-bottom: 6px;
}

.profile-card .profile-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 4px 18px;
    color: #475569;
    font-size: 13px;
    line-height: 1.5;
}

.profile-card .profile-grid strong {
    color: #1f2937;
}

.burn-actions {
    align-items: stretch;
    justify-content: center;
    margin: 4px 0 2px;
}

.burn-actions button {
    min-height: 44px;
    font-weight: 700;
}

.danger-button,
.danger-button button {
    background: #dc2626 !important;
    border-color: #dc2626 !important;
    color: #ffffff !important;
}

.danger-button:hover,
.danger-button button:hover {
    background: #b91c1c !important;
    border-color: #b91c1c !important;
}

.burn-results {
    align-items: stretch;
}

.result-card {
    background: #ffffff;
    border: 1px solid #e5e7eb;
    border-radius: 14px;
    box-shadow: 0 5px 18px rgba(15, 23, 42, 0.05);
    padding: 10px;
}

.result-card textarea {
    font-family: "Cascadia Mono", "Microsoft YaHei UI", monospace;
    font-size: 12px;
    line-height: 1.45;
}

.tabs > .tab-nav {
    border-bottom: 1px solid #e2e8f0;
    gap: 4px;
}

.tabs > .tab-nav button.selected {
    color: #c2410c;
    border-bottom-color: #f97316;
    font-weight: 700;
}

@media (max-width: 760px) {
    .gradio-container {
        padding: 12px !important;
    }

    .profile-card .profile-grid {
        grid-template-columns: 1fr;
    }
}
"""


class App:
    def __init__(self, args):
        self.args = args
        self.transcription_stop_event = threading.Event()
        os.makedirs(os.path.join(self.args.output_dir, "subtitles"), exist_ok=True)
        os.makedirs(os.path.join(self.args.output_dir, "burned_subtitles"), exist_ok=True)
        os.makedirs(os.path.join(self.args.output_dir, "logs"), exist_ok=True)
        theme = self.args.theme or gr.themes.Soft(
            primary_hue=gr.themes.colors.orange,
            neutral_hue=gr.themes.colors.slate,
        ).set(
            body_background_fill="#f4f6f8",
            body_background_fill_dark="#f4f6f8",
            body_text_color="#1f2937",
            body_text_color_dark="#1f2937",
            block_background_fill="#ffffff",
            block_background_fill_dark="#ffffff",
            block_label_background_fill="#ffffff",
            block_label_background_fill_dark="#ffffff",
            block_label_text_color="#475569",
            block_label_text_color_dark="#475569",
            input_background_fill="#ffffff",
            input_background_fill_dark="#ffffff",
            button_primary_background_fill="#f97316",
            button_primary_background_fill_dark="#f97316",
            button_primary_background_fill_hover="#ea580c",
            button_primary_background_fill_hover_dark="#ea580c",
        )
        # Check every 1 hour (3600) for cached files and delete them if older than 1 day (86400)
        self.app = gr.Blocks(
            css=WORKBENCH_CSS,
            theme=theme,
            js=NOTRANSLATE_JS,
            head=NOTRANSLATE_HEAD,
            delete_cache=(3600, 86400)
        )
        self.whisper_inf = WhisperFactory.create_whisper_inference(
            whisper_type=self.args.whisper_type,
            whisper_model_dir=self.args.whisper_model_dir,
            faster_whisper_model_dir=self.args.faster_whisper_model_dir,
            insanely_fast_whisper_model_dir=self.args.insanely_fast_whisper_model_dir,
            uvr_model_dir=self.args.uvr_model_dir,
            output_dir=self.args.output_dir,
        )
        self.nllb_inf = NLLBInference(
            model_dir=self.args.nllb_model_dir,
            output_dir=os.path.join(self.args.output_dir, "translations")
        )
        self.deepl_api = DeepLAPI(
            output_dir=os.path.join(self.args.output_dir, "translations")
        )
        self.i18n = load_yaml(I18N_YAML_PATH)
        self.default_params = load_yaml(DEFAULT_PARAMETERS_CONFIG_PATH)
        logger.info(f"Use \"{self.args.whisper_type}\" implementation\n"
                    f"Device \"{self.whisper_inf.device}\" is detected")

    def create_pipeline_inputs(self):
        whisper_params = self.default_params["whisper"]
        vad_params = self.default_params["vad"]
        diarization_params = self.default_params["diarization"]
        uvr_params = self.default_params["bgm_separation"]

        with gr.Row():
            dd_model = gr.Dropdown(choices=self.whisper_inf.available_models, value=whisper_params["model_size"],
                                   label=_("Model"), allow_custom_value=True)
            dd_lang = gr.Dropdown(choices=self.whisper_inf.available_langs + [AUTOMATIC_DETECTION],
                                  value=AUTOMATIC_DETECTION if whisper_params["lang"] == AUTOMATIC_DETECTION.unwrap()
                                  else whisper_params["lang"], label=_("Language"))
            dd_file_format = gr.CheckboxGroup(
                choices=[("TXT", "txt"), ("SRT", "srt"), ("WebVTT", "vtt"), ("LRC", "lrc")],
                value=["txt", "srt"],
                label=_("File Format")
            )
        with gr.Row():
            cb_translate = gr.Checkbox(value=whisper_params["is_translate"], label=_("Translate to English?"),
                                       interactive=True)
        with gr.Row():
            cb_timestamp = gr.Checkbox(value=whisper_params["add_timestamp"],
                                       label=_("Add a timestamp to the end of the filename"),
                                       interactive=True)

        with gr.Accordion(_("Advanced Parameters"), open=False):
            whisper_inputs = WhisperParams.to_gradio_inputs(defaults=whisper_params, only_advanced=True,
                                                            whisper_type=self.args.whisper_type,
                                                            available_compute_types=self.whisper_inf.available_compute_types,
                                                            compute_type=self.whisper_inf.current_compute_type)

        with gr.Accordion(_("Background Music Remover Filter"), open=False):
            uvr_inputs = BGMSeparationParams.to_gradio_input(defaults=uvr_params,
                                                             available_models=self.whisper_inf.music_separator.available_models,
                                                             available_devices=self.whisper_inf.music_separator.available_devices,
                                                             device=self.whisper_inf.music_separator.device)

        with gr.Accordion(_("Voice Detection Filter"), open=False):
            vad_inputs = VadParams.to_gradio_inputs(defaults=vad_params)

        with gr.Accordion(_("Diarization"), open=False):
            diarization_inputs = DiarizationParams.to_gradio_inputs(defaults=diarization_params,
                                                                    available_devices=self.whisper_inf.diarizer.available_device,
                                                                    device=self.whisper_inf.diarizer.device)

        pipeline_inputs = [dd_model, dd_lang, cb_translate] + whisper_inputs + vad_inputs + diarization_inputs + uvr_inputs

        return (
            pipeline_inputs,
            dd_file_format,
            cb_timestamp
        )

    def launch(self):
        translation_params = self.default_params["translation"]
        deepl_params = translation_params["deepl"]
        nllb_params = translation_params["nllb"]
        uvr_params = self.default_params["bgm_separation"]

        with self.app:
            lang = gr.Radio(choices=list(self.i18n.keys()),
                            label=_("Language"), interactive=True,
                            visible=False,  # Set it by development purpose.
                            )
            with Translate(self.i18n):  # Add `lang = lang` here to test dynamic change of the languages.
                with gr.Row():
                    with gr.Column():
                        gr.Markdown(MARKDOWN, elem_id="md_project")
                with gr.Tabs():
                    with gr.TabItem(_("File")):  # tab1
                        with gr.Column():
                            input_file = gr.Files(type="filepath", label=_("Upload File here"), file_types=MEDIA_EXTENSION)
                            tb_input_folder = gr.Textbox(label="Input Folder Path (Optional)",
                                                         info="Optional: Specify the folder path where the input files are located, if you prefer to use local files instead of uploading them."
                                                              " Leave this field empty if you do not wish to use a local path.",
                                                         visible=self.args.colab,
                                                         value="")
                            cb_include_subdirectory = gr.Checkbox(label="Include Subdirectory Files",
                                                                  info="When using Input Folder Path above, whether to include all files in the subdirectory or not.",
                                                                  visible=self.args.colab,
                                                                  value=False)
                            cb_save_same_dir = gr.Checkbox(label="Save outputs at same directory",
                                                           info="When using Input Folder Path above, whether to save output in the same directory as inputs or not, in addition to the original"
                                                                " output directory.",
                                                           visible=self.args.colab,
                                                           value=True)
                        pipeline_params, dd_file_format, cb_timestamp = self.create_pipeline_inputs()

                        with gr.Row(elem_classes=["burn-actions"]):
                            btn_run = gr.Button(
                                _("GENERATE SUBTITLE FILE"), variant="primary", scale=2
                            )
                            btn_stop_transcription = gr.Button(
                                "停止生成字幕",
                                variant="stop",
                                scale=1,
                                elem_classes=["danger-button"]
                            )
                            btn_open_transcription_folder = gr.Button(
                                "打开字幕输出文件夹", variant="secondary", scale=2
                            )
                        with gr.Row():
                            tb_indicator = gr.Textbox(label=_("Output"), scale=5)
                            files_subtitles = gr.Files(label=_("Downloadable output file"), scale=3, interactive=False)
                        with gr.Row():
                            transcription_progress = gr.Textbox(label="转写进度", lines=4, interactive=False)
                            btn_openfolder = gr.Button('📂', scale=1)

                        params = [input_file, tb_input_folder, cb_include_subdirectory, cb_save_same_dir,
                                  dd_file_format, cb_timestamp]
                        params = params + pipeline_params
                        transcribe_event = btn_run.click(
                            fn=self.transcribe_file_with_status,
                            inputs=params,
                            outputs=[tb_indicator, files_subtitles, transcription_progress]
                        )
                        btn_stop_transcription.click(
                            fn=self.stop_transcription,
                            inputs=None,
                            outputs=transcription_progress,
                            cancels=[transcribe_event],
                            queue=False
                        )
                        btn_open_transcription_folder.click(
                            fn=lambda: self.open_folder(os.path.join(self.args.output_dir, "subtitles")),
                            inputs=None,
                            outputs=transcription_progress
                        )
                        btn_openfolder.click(fn=lambda: self.open_folder("outputs"), inputs=None, outputs=None)

                    with gr.TabItem(_("Youtube")):  # tab2
                        with gr.Row():
                            tb_youtubelink = gr.Textbox(label=_("Youtube Link"))
                        with gr.Row(equal_height=True):
                            with gr.Column():
                                img_thumbnail = gr.Image(label=_("Youtube Thumbnail"))
                            with gr.Column():
                                tb_title = gr.Label(label=_("Youtube Title"))
                                tb_description = gr.Textbox(label=_("Youtube Description"), max_lines=15)

                        pipeline_params, dd_file_format, cb_timestamp = self.create_pipeline_inputs()

                        with gr.Row():
                            btn_run = gr.Button(_("GENERATE SUBTITLE FILE"), variant="primary")
                        with gr.Row():
                            tb_indicator = gr.Textbox(label=_("Output"), scale=5)
                            files_subtitles = gr.Files(label=_("Downloadable output file"), scale=3)
                            btn_openfolder = gr.Button('📂', scale=1)

                        params = [tb_youtubelink, dd_file_format, cb_timestamp]

                        btn_run.click(fn=self.whisper_inf.transcribe_youtube,
                                      inputs=params + pipeline_params,
                                      outputs=[tb_indicator, files_subtitles])
                        tb_youtubelink.change(get_ytmetas, inputs=[tb_youtubelink],
                                              outputs=[img_thumbnail, tb_title, tb_description])
                        btn_openfolder.click(fn=lambda: self.open_folder("outputs"), inputs=None, outputs=None)

                    with gr.TabItem(_("Mic")):  # tab3
                        with gr.Row():
                            mic_input = gr.Microphone(label=_("Record with Mic"), type="filepath", interactive=True,
                                                      show_download_button=True)

                        pipeline_params, dd_file_format, cb_timestamp = self.create_pipeline_inputs()

                        with gr.Row():
                            btn_run = gr.Button(_("GENERATE SUBTITLE FILE"), variant="primary")
                        with gr.Row():
                            tb_indicator = gr.Textbox(label=_("Output"), scale=5)
                            files_subtitles = gr.Files(label=_("Downloadable output file"), scale=3)
                            btn_openfolder = gr.Button('📂', scale=1)

                        params = [mic_input, dd_file_format, cb_timestamp]

                        btn_run.click(fn=self.whisper_inf.transcribe_mic,
                                      inputs=params + pipeline_params,
                                      outputs=[tb_indicator, files_subtitles])
                        btn_openfolder.click(fn=lambda: self.open_folder("outputs"), inputs=None, outputs=None)

                    with gr.TabItem(_("T2T Translation")):  # tab 4
                        with gr.Row():
                            file_subs = gr.Files(type="filepath", label=_("Upload Subtitle Files to translate here"))

                        with gr.TabItem(_("DeepL API")):  # sub tab1
                            with gr.Row():
                                tb_api_key = gr.Textbox(label=_("Your Auth Key (API KEY)"),
                                                        value=deepl_params["api_key"])
                            with gr.Row():
                                dd_source_lang = gr.Dropdown(label=_("Source Language"),
                                                             value=AUTOMATIC_DETECTION if deepl_params["source_lang"] == AUTOMATIC_DETECTION.unwrap()
                                                             else deepl_params["source_lang"],
                                                             choices=list(self.deepl_api.available_source_langs.keys()))
                                dd_target_lang = gr.Dropdown(label=_("Target Language"),
                                                             value=deepl_params["target_lang"],
                                                             choices=list(self.deepl_api.available_target_langs.keys()))
                            with gr.Row():
                                cb_is_pro = gr.Checkbox(label=_("Pro User?"), value=deepl_params["is_pro"])
                            with gr.Row():
                                cb_timestamp = gr.Checkbox(value=translation_params["add_timestamp"],
                                                           label=_("Add a timestamp to the end of the filename"),
                                                           interactive=True)
                            with gr.Row():
                                btn_run = gr.Button(_("TRANSLATE SUBTITLE FILE"), variant="primary")
                            with gr.Row():
                                tb_indicator = gr.Textbox(label=_("Output"), scale=5)
                                files_subtitles = gr.Files(label=_("Downloadable output file"), scale=3)
                                btn_openfolder = gr.Button('📂', scale=1)

                        btn_run.click(fn=self.deepl_api.translate_deepl,
                                      inputs=[tb_api_key, file_subs, dd_source_lang, dd_target_lang,
                                              cb_is_pro, cb_timestamp],
                                      outputs=[tb_indicator, files_subtitles])

                        btn_openfolder.click(
                            fn=lambda: self.open_folder(os.path.join(self.args.output_dir, "translations")),
                            inputs=None,
                            outputs=None)

                        with gr.TabItem(_("NLLB")):  # sub tab2
                            with gr.Row():
                                dd_model_size = gr.Dropdown(label=_("Model"), value=nllb_params["model_size"],
                                                            choices=self.nllb_inf.available_models)
                                dd_source_lang = gr.Dropdown(label=_("Source Language"),
                                                             value=nllb_params["source_lang"],
                                                             choices=self.nllb_inf.available_source_langs)
                                dd_target_lang = gr.Dropdown(label=_("Target Language"),
                                                             value=nllb_params["target_lang"],
                                                             choices=self.nllb_inf.available_target_langs)
                            with gr.Row():
                                nb_max_length = gr.Number(label="Max Length Per Line", value=nllb_params["max_length"],
                                                          precision=0)
                            with gr.Row():
                                cb_timestamp = gr.Checkbox(value=translation_params["add_timestamp"],
                                                           label=_("Add a timestamp to the end of the filename"),
                                                           interactive=True)
                            with gr.Row():
                                btn_run = gr.Button(_("TRANSLATE SUBTITLE FILE"), variant="primary")
                            with gr.Row():
                                tb_indicator = gr.Textbox(label=_("Output"), scale=5)
                                files_subtitles = gr.Files(label=_("Downloadable output file"), scale=3)
                                btn_openfolder = gr.Button('📂', scale=1)
                            with gr.Column():
                                md_vram_table = gr.HTML(NLLB_VRAM_TABLE, elem_id="md_nllb_vram_table")

                        btn_run.click(fn=self.nllb_inf.translate_file,
                                      inputs=[file_subs, dd_model_size, dd_source_lang, dd_target_lang,
                                              nb_max_length, cb_timestamp],
                                      outputs=[tb_indicator, files_subtitles])

                        btn_openfolder.click(
                            fn=lambda: self.open_folder(os.path.join(self.args.output_dir, "translations")),
                            inputs=None,
                            outputs=None)

                    with gr.TabItem(_("BGM Separation")):
                        files_audio = gr.Files(type="filepath", label=_("Upload Audio Files to separate background music"))
                        dd_uvr_device = gr.Dropdown(label=_("Device"), value=self.whisper_inf.music_separator.device,
                                                    choices=self.whisper_inf.music_separator.available_devices)
                        dd_uvr_model_size = gr.Dropdown(label=_("Model"), value=uvr_params["uvr_model_size"],
                                                        choices=self.whisper_inf.music_separator.available_models)
                        nb_uvr_segment_size = gr.Number(label="Segment Size", value=uvr_params["segment_size"],
                                                        precision=0)
                        cb_uvr_save_file = gr.Checkbox(label=_("Save separated files to output"),
                                                       value=True, visible=False)
                        btn_run = gr.Button(_("SEPARATE BACKGROUND MUSIC"), variant="primary")
                        with gr.Column():
                            with gr.Row():
                                ad_instrumental = gr.Audio(label=_("Instrumental"), scale=8)
                                btn_open_instrumental_folder = gr.Button('📂', scale=1)
                            with gr.Row():
                                ad_vocals = gr.Audio(label=_("Vocals"), scale=8)
                                btn_open_vocals_folder = gr.Button('📂', scale=1)

                        btn_run.click(fn=self.whisper_inf.music_separator.separate_files,
                                      inputs=[files_audio, dd_uvr_model_size, dd_uvr_device, nb_uvr_segment_size,
                                              cb_uvr_save_file],
                                      outputs=[ad_instrumental, ad_vocals])
                        btn_open_instrumental_folder.click(inputs=None,
                                                           outputs=None,
                                                           fn=lambda: self.open_folder(os.path.join(
                                                               self.args.output_dir, "UVR", "instrumental"
                                                           )))
                        btn_open_vocals_folder.click(inputs=None,
                                                     outputs=None,
                                                     fn=lambda: self.open_folder(os.path.join(
                                                         self.args.output_dir, "UVR", "vocals"
                                                     )))

                    with gr.TabItem("硬字幕烧录"):
                        with gr.Column(elem_classes=["workbench-card"]):
                            gr.Markdown(
                                "### 处理模式\n"
                                "请选择下方的 **单个视频烧录** 或 **批量视频烧录**。"
                            )
                            with gr.Row():
                                burn_output_prefix = gr.Textbox(
                                    label="输出文件名前缀",
                                    value="burned_subtitles"
                                )
                                burn_position = gr.Dropdown(
                                    label="字幕位置",
                                    choices=["底部", "顶部"],
                                    value="底部"
                                )
                                burn_encoding_profile = gr.Dropdown(
                                    label="编码方案",
                                    choices=ENCODING_PROFILES,
                                    value=DEFAULT_ENCODING_PROFILE
                                )
                            with gr.Row():
                                burn_font_size = gr.Slider(
                                    label="字体大小",
                                    minimum=12,
                                    maximum=60,
                                    step=1,
                                    value=24
                                )
                                burn_quality = gr.Slider(
                                    label="质量值",
                                    info=(
                                        "质量值说明：数值越小，画质越高、文件越大；"
                                        "数值越大，压缩越强、文件越小。"
                                        "H.264/H.265 推荐 22~26，AV1 推荐 26~32。"
                                        "不建议使用 1~10，除非明确需要超大体积的近无损视频。"
                                    ),
                                    minimum=0,
                                    maximum=51,
                                    step=1,
                                    value=24
                                )
                                burn_compression = gr.Dropdown(
                                    label="编码预设 / 压缩等级",
                                    choices=["快速", "高质量", "高压缩", "极致压缩"],
                                    value="高压缩"
                                )
                            burn_profile_description = gr.Markdown(
                                get_encoding_profile_ui(DEFAULT_ENCODING_PROFILE)["description"],
                                elem_classes=["profile-card"]
                            )

                        with gr.Tabs(selected="batch-burn-mode"):
                            with gr.Tab("单个视频烧录", id="single-burn-mode"):
                                gr.Markdown(
                                    "适合临时处理 **1 个视频 + 1 个字幕**。"
                                )
                                with gr.Row():
                                    burn_video = gr.File(
                                        type="filepath",
                                        label="上传视频文件",
                                        file_types=[".mp4", ".mkv", ".wmv", ".avi", ".mov", ".flv"]
                                    )
                                    burn_subtitle = gr.File(
                                        type="filepath",
                                        label="上传字幕文件",
                                        file_types=[".srt", ".vtt", ".ass"]
                                    )
                                with gr.Row(elem_classes=["burn-actions"]):
                                    burn_button = gr.Button(
                                        "开始烧录硬字幕", variant="primary", scale=2, min_width=220
                                    )
                                    burn_stop_button = gr.Button(
                                        "停止当前任务",
                                        variant="stop",
                                        scale=1,
                                        min_width=180,
                                        elem_classes=["danger-button"]
                                    )
                                    burn_open_folder = gr.Button(
                                        "打开硬字幕视频输出文件夹",
                                        variant="secondary",
                                        scale=2,
                                        min_width=220
                                    )
                                with gr.Row(elem_classes=["burn-results"]):
                                    with gr.Column(scale=2, min_width=220, elem_classes=["result-card"]):
                                        burn_output_file = gr.File(
                                            label="输出文件下载", interactive=False
                                        )
                                    with gr.Column(scale=4, min_width=320, elem_classes=["result-card"]):
                                        burn_log = gr.Textbox(
                                            label="日志输出", lines=8, interactive=False
                                        )
                                    with gr.Column(scale=3, min_width=280, elem_classes=["result-card"]):
                                        burn_progress = gr.Textbox(
                                            label="处理进展", lines=8, interactive=False
                                        )

                            with gr.Tab("批量视频烧录", id="batch-burn-mode"):
                                gr.Markdown(
                                    "### 批量硬字幕烧录：按同名视频和字幕自动匹配\n"
                                    "请上传多个视频文件和多个 SRT / VTT / ASS 字幕文件。"
                                    "系统会按照文件名主干自动匹配，例如："
                                    "`lesson01.mp4 + lesson01.srt`。\n\n"
                                    "TXT 纯文本没有时间戳，不能用于硬字幕烧录。\n\n"
                                    "> 如果文件名显示被自动翻译，请关闭浏览器对 "
                                    "127.0.0.1 的网页翻译，否则文件名和匹配预览可能显示不准确。",
                                    elem_classes=["notranslate"]
                                )
                                with gr.Row():
                                    batch_videos = gr.File(
                                        type="filepath",
                                        file_count="multiple",
                                        label="批量上传视频文件",
                                        file_types=[".mp4", ".mkv", ".wmv", ".avi", ".mov", ".flv"]
                                    )
                                    batch_subtitles = gr.File(
                                        type="filepath",
                                        file_count="multiple",
                                        label="批量上传字幕文件",
                                        file_types=[".srt", ".vtt", ".ass", ".txt"]
                                    )
                                batch_preview_button = gr.Button(
                                    "预览匹配结果", variant="secondary"
                                )
                                batch_match_result = gr.Textbox(
                                    label="匹配结果", lines=10, interactive=False
                                )
                                with gr.Row(elem_classes=["burn-actions"]):
                                    batch_start_button = gr.Button(
                                        "开始批量烧录硬字幕", variant="primary", scale=2
                                    )
                                    batch_stop_button = gr.Button(
                                        "停止批量任务",
                                        variant="stop",
                                        scale=1,
                                        elem_classes=["danger-button"]
                                    )
                                    batch_open_folder = gr.Button(
                                        "打开硬字幕视频输出文件夹", variant="secondary", scale=2
                                    )
                                with gr.Row(elem_classes=["burn-results"]):
                                    with gr.Column(scale=2, min_width=240, elem_classes=["result-card"]):
                                        batch_output_files = gr.Files(
                                            label="批量输出文件下载", interactive=False
                                        )
                                    with gr.Column(scale=4, min_width=320, elem_classes=["result-card"]):
                                        batch_log = gr.Textbox(
                                            label="批量日志输出", lines=10, interactive=False
                                        )
                                    with gr.Column(scale=3, min_width=280, elem_classes=["result-card"]):
                                        batch_progress = gr.Textbox(
                                            label="批量处理进度", lines=10, interactive=False
                                        )

                        burn_event = burn_button.click(
                            fn=burn_subtitles_to_video_with_progress,
                            inputs=[
                                burn_video,
                                burn_subtitle,
                                burn_output_prefix,
                                burn_position,
                                burn_font_size,
                                burn_quality,
                                burn_compression,
                                burn_encoding_profile
                            ],
                            outputs=[burn_output_file, burn_log, burn_progress]
                        )
                        burn_stop_button.click(
                            fn=stop_subtitle_burn,
                            inputs=None,
                            outputs=burn_log,
                            queue=False
                        )
                        burn_encoding_profile.change(
                            fn=self.update_burn_profile_ui,
                            inputs=burn_encoding_profile,
                            outputs=[burn_quality, burn_compression, burn_profile_description]
                        )
                        burn_open_folder.click(
                            fn=lambda: self.open_folder(os.path.join(self.args.output_dir, "burned_subtitles")),
                            inputs=None,
                            outputs=burn_log
                        )

                        batch_preview_button.click(
                            fn=preview_batch_matches,
                            inputs=[batch_videos, batch_subtitles],
                            outputs=batch_match_result
                        )
                        batch_start_button.click(
                            fn=burn_subtitles_batch,
                            inputs=[
                                batch_videos,
                                batch_subtitles,
                                burn_position,
                                burn_font_size,
                                burn_quality,
                                burn_compression,
                                burn_encoding_profile
                            ],
                            outputs=[batch_output_files, batch_log, batch_progress]
                        )
                        batch_stop_button.click(
                            fn=stop_batch_subtitle_burn,
                            inputs=None,
                            outputs=batch_log,
                            queue=False
                        )
                        batch_open_folder.click(
                            fn=lambda: self.open_folder(
                                os.path.join(self.args.output_dir, "burned_subtitles")
                            ),
                            inputs=None,
                            outputs=batch_log
                        )

        # Launch the app with optional gradio settings
        args = self.args
        self.app.queue(
            api_open=args.api_open
        ).launch(
            share=args.share,
            server_name=args.server_name,
            server_port=args.server_port,
            auth=(args.username, args.password) if args.username and args.password else None,
            root_path=args.root_path,
            inbrowser=args.inbrowser,
            ssl_verify=args.ssl_verify,
            ssl_keyfile=args.ssl_keyfile,
            ssl_keyfile_password=args.ssl_keyfile_password,
            ssl_certfile=args.ssl_certfile,
            allowed_paths=eval(args.allowed_paths) if args.allowed_paths else None
        )

    @staticmethod
    def update_burn_profile_ui(encoding_profile: str):
        config = get_encoding_profile_ui(encoding_profile)
        return (
            gr.update(value=config["quality"]),
            gr.update(
                choices=config["compression_choices"],
                value=config["compression"]
            ),
            config["description"]
        )

    def transcribe_file_with_status(self, *args):
        self.transcription_stop_event.clear()
        started_at = time.time()
        progress_events = queue.Queue()
        result = {}

        def status_callback(progress_value):
            progress_events.put(progress_value)

        def silent_progress(*_args, **_kwargs):
            pass

        def run_transcription():
            try:
                result["value"] = self.whisper_inf.transcribe_file(
                    *args[:6],
                    silent_progress,
                    *args[6:],
                    status_callback=status_callback,
                    stop_requested=self.transcription_stop_event.is_set
                )
            except Exception as error:
                result["error"] = error

        worker = threading.Thread(target=run_transcription, daemon=True)
        worker.start()
        current_progress = None
        yield "", None, (
            "当前阶段：准备转写\n"
            "已用时间：00:00:00\n"
            "预计剩余：计算中"
        )

        while worker.is_alive():
            try:
                while True:
                    current_progress = progress_events.get_nowait()
            except queue.Empty:
                pass

            elapsed = time.time() - started_at
            remaining = None
            if current_progress and current_progress > 0:
                remaining = max(elapsed / current_progress - elapsed, 0)
            progress_text = (
                "当前阶段：模型转写中\n"
                f"已用时间：{format_duration(elapsed)}\n"
                f"预计剩余：{format_duration(remaining)}"
            )
            if current_progress is not None:
                progress_text += f"\n进度：{current_progress * 100:.1f}%"
            yield gr.skip(), gr.skip(), progress_text
            time.sleep(1)

        worker.join()
        if "error" in result:
            raise result["error"]

        elapsed = time.time() - started_at
        result_text, result_files = result["value"]
        output_directories = sorted({os.path.dirname(path) for path in result_files})
        directory_text = "\n".join(
            f"字幕输出目录：{directory}" for directory in output_directories
        )
        yield result_text, result_files, (
            f"转写完成，总耗时：{format_duration(elapsed)}\n{directory_text}"
        )

    def stop_transcription(self):
        self.transcription_stop_event.set()
        return (
            "已请求停止生成字幕。\n"
            "如果当前任务正在模型推理中，可能需要等待当前片段或当前文件处理结束后停止。"
        )

    @staticmethod
    def open_folder(folder_path: str):
        try:
            os.makedirs(folder_path, exist_ok=True)
            os.startfile(folder_path)
            return f"已打开文件夹：{folder_path}"
        except Exception as error:
            return f"打开文件夹失败：{error}"


parser = argparse.ArgumentParser()
parser.add_argument('--whisper_type', type=str, default=WhisperImpl.FASTER_WHISPER.value,
                    choices=[item.value for item in WhisperImpl],
                    help='A type of the whisper implementation (Github repo name)')
parser.add_argument('--share', type=str2bool, default=False, nargs='?', const=True, help='Gradio share value')
parser.add_argument('--server_name', type=str, default=None, help='Gradio server host')
parser.add_argument('--server_port', type=int, default=None, help='Gradio server port')
parser.add_argument('--root_path', type=str, default=None, help='Gradio root path')
parser.add_argument('--username', type=str, default=None, help='Gradio authentication username')
parser.add_argument('--password', type=str, default=None, help='Gradio authentication password')
parser.add_argument('--theme', type=str, default=None, help='Gradio Blocks theme')
parser.add_argument('--colab', type=str2bool, default=False, nargs='?', const=True, help='Is colab user or not')
parser.add_argument('--api_open', type=str2bool, default=False, nargs='?', const=True,
                    help='Enable api or not in Gradio')
parser.add_argument('--allowed_paths', type=str, default=None, help='Gradio allowed paths')
parser.add_argument('--inbrowser', type=str2bool, default=True, nargs='?', const=True,
                    help='Whether to automatically start Gradio app or not')
parser.add_argument('--ssl_verify', type=str2bool, default=True, nargs='?', const=True,
                    help='Whether to verify SSL or not')
parser.add_argument('--ssl_keyfile', type=str, default=None, help='SSL Key file location')
parser.add_argument('--ssl_keyfile_password', type=str, default=None, help='SSL Key file password')
parser.add_argument('--ssl_certfile', type=str, default=None, help='SSL cert file location')
parser.add_argument('--whisper_model_dir', type=str, default=WHISPER_MODELS_DIR,
                    help='Directory path of the whisper model')
parser.add_argument('--faster_whisper_model_dir', type=str, default=FASTER_WHISPER_MODELS_DIR,
                    help='Directory path of the faster-whisper model')
parser.add_argument('--insanely_fast_whisper_model_dir', type=str,
                    default=INSANELY_FAST_WHISPER_MODELS_DIR,
                    help='Directory path of the insanely-fast-whisper model')
parser.add_argument('--diarization_model_dir', type=str, default=DIARIZATION_MODELS_DIR,
                    help='Directory path of the diarization model')
parser.add_argument('--nllb_model_dir', type=str, default=NLLB_MODELS_DIR,
                    help='Directory path of the Facebook NLLB model')
parser.add_argument('--uvr_model_dir', type=str, default=UVR_MODELS_DIR,
                    help='Directory path of the UVR model')
parser.add_argument('--output_dir', type=str, default=OUTPUT_DIR, help='Directory path of the outputs')
_args = parser.parse_args()

if __name__ == "__main__":
    app = App(args=_args)
    app.launch()
