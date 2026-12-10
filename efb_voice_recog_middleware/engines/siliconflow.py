# coding: utf-8
"""硅基流动(SiliconFlow) 语音转文字引擎。

接口：POST https://api.siliconflow.cn/v1/audio/transcriptions
鉴权：Header  Authorization: Bearer <API Key>
请求：multipart/form-data，file=<音频二进制>, model=<模型名>
返回：{"text": "...", "language": "...", "usage": {...}}

配置（中间件配置 config.yaml 的 speech_api.siliconflow）：
    api_key: "sk-...."                      # 必填：硅基流动 API Key
    model: "FunAudioLLM/SenseVoiceSmall"    # 模型名，可改（部分模型免费）
    lang: "zh"                              # 仅用于消息里显示的语种标签
    endpoint: "https://api.siliconflow.cn/v1/audio/transcriptions"  # 可选
    force_wav: false                        # 可选：强制转 16k 单声道 wav 再传(需 ffmpeg)
    timeout: 120                            # 可选：请求超时(秒)
    debug: false                            # 可选：true 时在配置目录写 debug.log
    debug_log_name: debug.log               # 可选：日志文件名
"""
import io
import os

import requests

from . import SpeechEngine
from ._debug import make_debug


class SiliconFlowSpeech(SpeechEngine):
    """硅基流动语音识别引擎。"""

    engine_name = "siliconflow"          # 消息样式：siliconflow(zh): 识别结果
    lang_list = ["zh", "en", "auto"]     # 仅用于展示/占位，接口会自动识别语言

    def __init__(self, cfg: dict):
        cfg = cfg or {}
        self.api_key = cfg.get("api_key") or cfg.get("apiKey")
        self.endpoint = cfg.get("endpoint", "https://api.siliconflow.cn/v1/audio/transcriptions")
        self.model = cfg.get("model", "FunAudioLLM/SenseVoiceSmall")   # 默认模型
        self.lang = cfg.get("lang", "zh")                              # 显示用语种
        self.force_wav = bool(cfg.get("force_wav", False))
        self.timeout = int(cfg.get("timeout", 120))
        if not self.api_key:
            raise ValueError("硅基流动引擎缺少 api_key（请在配置 speech_api.siliconflow.api_key 填写）")
        self.debug = make_debug(cfg)

    def _read_raw(self, file):
        # 读取音频原始字节（支持路径字符串或 'rb' 文件对象）
        if hasattr(file, "read"):
            try:
                file.seek(0)
            except Exception:
                pass
            return file.read()
        with open(file, "rb") as f:
            return f.read()

    def recognize(self, file, lang=""):
        try:
            # file 通常是音频文件路径(str)，也可能是 'rb' 文件对象
            name = getattr(file, "name", None) or (file if isinstance(file, str) else "audio")
            ext = os.path.splitext(str(name))[1].lower()
            supported = ext in (".mp3", ".wav", ".m4a", ".flac", ".ogg")

            if supported and not self.force_wav:
                audio_bytes = self._read_raw(file)
                fname = "audio" + ext
                mime = "audio/mpeg" if ext == ".mp3" else "application/octet-stream"
            else:
                import pydub
                seg = pydub.AudioSegment.from_file(file).set_frame_rate(16000).set_channels(1)
                buf = io.BytesIO()
                seg.export(buf, format="wav")
                audio_bytes = buf.getvalue()
                fname, mime = "audio.wav", "audio/wav"

            headers = {"Authorization": "Bearer %s" % self.api_key}
            files = {"file": (fname, audio_bytes, mime)}
            data = {"model": self.model}
            resp = requests.post(self.endpoint, headers=headers, files=files, data=data, timeout=self.timeout)
            resp.raise_for_status()
            j = resp.json()
            text = (j.get("text") if isinstance(j, dict) else "") or ""
            self.debug("[siliconflow] model=%s 音频=%s -> %r" % (self.model, name, text))
            return [text]  # 中间件会用 "; ".join(返回的列表)
        except Exception as e:
            self.debug("[siliconflow] model=%s 音频=%s 识别失败: %r" % (getattr(self, "model", "?"), file, e))
            raise
