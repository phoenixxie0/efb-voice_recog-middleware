# coding: utf-8
import logging
import copy
import threading
import time
import mimetypes
import os
from os import PathLike
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Dict, Optional, List
from concurrent.futures import ThreadPoolExecutor, as_completed

import yaml
import shutil

from ehforwarderbot import coordinator, Middleware, Message, MsgType
from ehforwarderbot.utils import get_config_path
from . import __version__ as version
from .engines.siliconflow import SiliconFlowSpeech


class VoiceRecogMiddleware(Middleware):
    """
    Middleware - Voice recognize middleware
    Convert voice mesage to text message.
    Author: Catbaron <https://github.com/catbaron>, 
            Eana Hufwe <https://1a23.com>
    """

    middleware_id: str = "phoenix.voice_recog"
    middleware_name: str = "Phoenix Voice Recognition Middleware (SiliconFlow)"
    __version__ = version.__version__
    logger: logging.Logger = logging.getLogger(
        "plugins.%s.VoiceRecogMiddleware" % middleware_id)

    voice_engines: List = []

    def __init__(self, instance_id: str = None):
        super().__init__()
        self.config: Dict[str: Any] = self.load_config()
        engines: Dict[str, Any] = self.config.get("speech_api", dict())
        _cfg_dir = str(get_config_path(self.middleware_id).parent)  # 配置目录(debug 日志写在此)
        if "siliconflow" in engines:
            _c = dict(engines["siliconflow"]); _c.setdefault("_config_dir", _cfg_dir)
            self.voice_engines.append(
                SiliconFlowSpeech(_c)
            )
        if "siliconflow_multi" in engines:
            # 懒加载：未启用该引擎时不导入其模块
            from .engines.siliconflow_multi import SiliconFlowMultiSpeech
            _c = dict(engines["siliconflow_multi"]); _c.setdefault("_config_dir", _cfg_dir)
            self.voice_engines.append(
                SiliconFlowMultiSpeech(_c)
            )
        # self.lang: str = self.config.get('language', 'zh')


    def load_config(self) -> Optional[Dict]:
        config_path: Path = get_config_path(self.middleware_id)
        if not config_path.exists():
            raise FileNotFoundError('The configure file does not exist!')
        with config_path.open('r') as f:
            d: Dict[str, Any] = yaml.load(f, Loader=yaml.SafeLoader)
            if not d:
                raise RuntimeError('Load configure file failed!')
                return
            return d

    def recognize(self, file: PathLike) -> List[str]:
        '''
        Recognize the audio file to text.
        :param file: An audio file. It should be FILE object in 'rb'
            mode or string of path to the audio file.
        '''
        with ThreadPoolExecutor(max_workers=5) as exe:
            futures = {
                exe.submit(e.recognize, file): (e.engine_name, e.lang)
                for e in self.voice_engines
            }
            show_label = bool(self.config.get('show_engine_label', False))
            results = []
            for future in as_completed(futures):
                engine_name, lang = futures[future]
                try:
                    data = "; ".join(future.result())
                    if len(data) > 1000:
                        data = data[:1000] + " ..."
                    results.append(f'\n{engine_name}({lang}): {data}' if show_label else data)
                except Exception as exc:
                    results.append((f'\n{engine_name}({lang}): {repr(exc)}') if show_label else repr(exc))
            return results

    @staticmethod
    def sent_by_master(message: Message) -> bool:
        return message.deliver_to != coordinator.master

    def process_message(self, message: Message) -> Optional[Message]:
        """
        Process a message with middleware
        Args:
            message (:obj:`.Message`): Message object to process
        Returns:
            Optional[:obj:`.Message`]: Processed message or None if discarded.
        """
        drop = False
        if self.sent_by_master(message) and message.text.startswith('recog`'):
            audio_msg = message.target
            drop = True
        elif not self.sent_by_master(message)\
                and self.config.get('auto', True):
            audio_msg = message
        else:
            return message

        try:
            if audio_msg.type != MsgType.Voice or audio_msg.edit:
                if not drop:
                    return message
        except Exception as e:
            print(f"{e}:, {audio_msg.__dict__}")
            raise e

        if not self.voice_engines:
            if not drop:
                return message

        audio: NamedTemporaryFile = NamedTemporaryFile(
            suffix=mimetypes.guess_extension(audio_msg.mime),
            # 自动识别系统：仅 Windows 需要 delete=False（O_TEMPORARY 独占，按文件名重开会 Permission denied）；
            # 其它系统保持默认 delete=True（可自动清理，且按文件名重开不受限）。
            delete=(os.name != "nt"),
        )
        shutil.copyfileobj(audio_msg.file, audio)
        audio.flush()
        audio.seek(0)
        audio_msg.file.seek(0)
        edited = copy.copy(audio_msg)

        # necessary because copy.copy can't deal with chat of replied message
        # Can be removed after the bug is fixed
        edited.chat = copy.copy(message.chat)
        if self.sent_by_master(message):
            edited.author = copy.copy(message.target.author)

        threading.Thread(
            target=self.process_audio,
            args=(edited, audio),
            name=f"VoiceRecog thread {audio_msg.uid}"
            ).start()
        if not drop:
            return message

    def process_audio(self, message: Message, audio: NamedTemporaryFile):
        try:
            # reply_text: str = '\n'.join(self.recognize(audio.name, self.lang))
            reply_text: str = '\n'.join(self.recognize(audio.name))
        except Exception:
            reply_text = 'Failed to recognize voice content.'
        if getattr(message, 'text', None) is None:
            message.text = ""
        message.text += reply_text
        message.text = message.text[:4000]

        # 避免与“原始语音消息入库”的竞态：稍等，并尽量等到该消息已在 master 数据库中再编辑，
        # 否则 telegram master 会提示 "Was supposed to edit ... does not exist in database"。
        delay = float(self.config.get('edit_delay', 1.0))
        if delay > 0:
            time.sleep(delay)
        try:
            deadline = time.time() + float(self.config.get('edit_wait_timeout', 2.0))
            while time.time() < deadline:
                try:
                    if coordinator.master.get_message_by_id(chat=message.chat, msg_id=message.uid) is not None:
                        break
                except NotImplementedError:
                    break
                except Exception:
                    pass
                time.sleep(0.15)
        except Exception:
            pass

        # message.file = None
        message.edit = True
        message.edit_media = False
        coordinator.send_message(message)

        try:
            audio.close()
        except Exception:
            pass
        if os.name == "nt":
            try:
                os.remove(audio.name)   # 仅 Windows 用了 delete=False，需手动清理
            except Exception:
                pass
