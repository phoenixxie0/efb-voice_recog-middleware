# coding: utf-8
"""硅基流动 多模型引擎：保真共识 + 可选 GSR 优先润色。

- models_transcribe：纯转写模型组合，短音频取“众数”、长音频取“相似度中心(medoid)”，得到忠实文本。
- gsr：生成式(语义优化)模型，作为可选开关；开启后作为**主输出(最高优先级)**，失败则回退保真共识。

配置示例（config.yaml 的 speech_api.siliconflow_multi）：
    api_key: "sk-....."
    lang: "zh"
    models_transcribe:
      - "FunAudioLLM/SenseVoiceSmall"
      - "XingChenAGI/XingChenASR-V3.2"
      - "Qwen/Qwen3-ASR-1.7B"
    short_threshold_sec: 10        # 音频 <= 该秒数视为短语音(众数)；否则长语音(medoid)
    short_threshold_chars: 20      # 拿不到时长时，用文本字数兜底判断
    timeout: 180
    fallback_model: "FunAudioLLM/SenseVoiceSmall"
    gsr:
      enable: false                # 总开关，默认关
      model: "XingChenAGI/XingChenGSR-V1.0"
      only_when: "long"            # any | long | short  —— 何时启用 GSR 优先
      timeout: 120
    show_both: false               # true 时同时给出“忠实/润色”两版
"""
from concurrent.futures import ThreadPoolExecutor

from . import SpeechEngine
from .siliconflow import SiliconFlowSpeech
from ._consensus import choose


class SiliconFlowMultiSpeech(SpeechEngine):
    engine_name = "siliconflow"          # 消息样式：siliconflow(zh): 结果
    lang_list = ["zh", "en", "auto"]

    def __init__(self, cfg: dict):
        cfg = cfg or {}
        self.api_key = cfg.get("api_key") or cfg.get("apiKey")
        if not self.api_key:
            raise ValueError("siliconflow_multi 缺少 api_key（请在 speech_api.siliconflow_multi.api_key 填写）")
        self.endpoint = cfg.get("endpoint", "https://api.siliconflow.cn/v1/audio/transcriptions")
        self.lang = cfg.get("lang", "zh")
        self.short_sec = float(cfg.get("short_threshold_sec", 10))
        self.short_chars = int(cfg.get("short_threshold_chars", 20))
        self.timeout = int(cfg.get("timeout", 180))
        self.models = list(cfg.get("models_transcribe") or ["FunAudioLLM/SenseVoiceSmall"])
        self.fallback_model = cfg.get("fallback_model", self.models[0] if self.models else "FunAudioLLM/SenseVoiceSmall")

        gsr = cfg.get("gsr") or {}
        self.gsr_enable = bool(gsr.get("enable", False))
        self.gsr_model = gsr.get("model", "XingChenAGI/XingChenGSR-V1.0")
        self.gsr_only_when = str(gsr.get("only_when", "long")).lower()
        self.gsr_timeout = int(gsr.get("timeout", 120))
        self.show_both = bool(cfg.get("show_both", False))

        # 每个转写模型建一个子引擎（复用单模型 SiliconFlowSpeech）
        self._engines = [SiliconFlowSpeech({
            "api_key": self.api_key, "model": m, "endpoint": self.endpoint,
            "lang": self.lang, "timeout": self.timeout}) for m in self.models]

    @staticmethod
    def _local_duration(file):
        """本地快速取音频时长(秒)，用 pydub(需 ffmpeg)；失败返回 None。"""
        try:
            import pydub
            return float(pydub.AudioSegment.from_file(file).duration_seconds)
        except Exception:
            return None

    def _run(self, engine, file):
        try:
            out = engine.recognize(file)
            return (getattr(engine, "model", "?"), (out[0] if out else ""), None)
        except Exception as e:
            return (getattr(engine, "model", "?"), None, repr(e))

    def _want_gsr(self, mode):
        # mode: 'short' | 'long' | None
        if not self.gsr_enable:
            return False
        if self.gsr_only_when == "any":
            return True
        if self.gsr_only_when == "long":
            return mode == "long"
        if self.gsr_only_when == "short":
            return mode == "short"
        return mode == "long"

    def recognize(self, file, lang=""):
        dur = self._local_duration(file)
        mode = None
        if dur is not None:
            mode = "short" if dur <= self.short_sec else "long"

        # 需要时把 GSR 一起并行跑（短音频在 only_when=long 时不会白等 GSR）
        if mode is not None:
            run_gsr_now = self._want_gsr(mode)
        else:
            run_gsr_now = self.gsr_enable and self.gsr_only_when == "any"
        gsr_engine = SiliconFlowSpeech({
            "api_key": self.api_key, "model": self.gsr_model,
            "endpoint": self.endpoint, "lang": self.lang, "timeout": self.gsr_timeout}) if run_gsr_now else None

        tasks = list(self._engines) + ([gsr_engine] if gsr_engine else [])
        with ThreadPoolExecutor(max_workers=max(1, len(tasks))) as ex:
            results = list(ex.map(lambda e: self._run(e, file), tasks))

        trans, gsr_text = [], None
        for eng, (name, txt, err) in zip(tasks, results):
            if eng is gsr_engine:
                if txt:
                    gsr_text = txt
            elif txt:
                trans.append(txt)

        if mode is None:
            maxlen = max([len(t) for t in trans], default=0)
            mode = "short" if maxlen <= self.short_chars else "long"

        faithful = choose(trans, short=(mode == "short"))

        # 时长未知、刚开始没并行跑 GSR，但当前判定需要 GSR → 补跑一次
        if gsr_text is None and not run_gsr_now and self._want_gsr(mode):
            try:
                ge = SiliconFlowSpeech({
                    "api_key": self.api_key, "model": self.gsr_model,
                    "endpoint": self.endpoint, "lang": self.lang, "timeout": self.gsr_timeout})
                out = ge.recognize(file)
                gsr_text = out[0] if out else None
            except Exception:
                gsr_text = None

        if self._want_gsr(mode) and gsr_text:
            if self.show_both and faithful:
                return ["忠实: %s\n润色(GSR): %s" % (faithful, gsr_text)]
            return [gsr_text]
        if faithful:
            return [faithful]
        if gsr_text:
            return [gsr_text]
        return ["[语音识别失败]"]
