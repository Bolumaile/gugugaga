"""Offline service boundary. No provider, transport, recorder or credential is configured."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Event
from uuid import uuid4
from PySide6.QtCore import QObject, Qt, Signal, QTimer, Slot


ERRORS = dict(offline='暂时离线，可以稍后重试。', quota='额度不足，请先检查服务设置。',
              timeout='等待超时，可以重试。', denied='尚未授权，仍可使用本地功能。',
              unconfigured='服务未配置，请先使用本地体验。', failed='这次没有成功，请重试。')
NOTICES = dict(chat='仅处理你按发送提交的文字和明确允许的记忆，会话仅留在本次运行中。',
               recognize='仅按住期间接收模拟音频，松开得到可编辑文字，不保留原音频。',
               speech='只处理选中回复、音色和音量，不保存语音。',
               memory='仅把你主动保存的称呼和喜好存到本机。开启期间可用于下一次对话，随时可删。')


class Failure(Exception):
    pass


class Simulator:
    """Cooperative local test double, never logs or retains requests."""
    delay = .25

    def run(self, kind, payload, cancelled):
        if cancelled.wait(max(1.,self.delay) if kind=='speech' else self.delay):
            return None
        if kind=='chat':
            line = payload['text']
            memory = payload.get('memory',{})
            if '喜欢什么' in line and memory.get('likes'):
                return {'text':'你说过喜欢'+memory['likes']+'，我记着呢。'}
            if '叫我' in line and memory.get('nickname'):
                return {'text':memory['nickname']+'，我在呀。'}
            if '累' in line or '休息' in line:
                return {'text':'先歇一会儿吧。我就在这里。'}
            if '完成' in line or '做完' in line:
                return {'text':'我才没有偷偷替你高兴呢。好吧，有一点！','action':'quiet_applause'}
            return {'text':'嗯，我听着呢。今天想和我说点什么？','action':'wave'}
        if kind=='recognize':
            return '今天也一起加油吧。'
        if kind=='speech':
            return True
        raise Failure('unconfigured')


@dataclass
class Job:
    kind: str
    stop: Event
    timer: QTimer
    memory: dict


class Services(QObject):
    result = Signal(str,object,str)
    _done = Signal(str,object,str)
    timeout_ms = 15000

    def __init__(self, provider=None, parent=None):
        super().__init__(parent)
        self.provider = provider if provider is not None else Simulator()
        self._enabled = set()
        self._jobs = {}
        self.memory_reader = None
        self._pool = None
        self._closed = False
        self._done.connect(self._finish,Qt.QueuedConnection)

    @property
    def enabled(self):
        return frozenset(self._enabled)

    def notice(self, name):
        if name not in NOTICES:
            return '联网服务未配置。提供方、模型、数据保留和费用上限尚未确认。'
        return '本机模拟，不联网、不计费。'+NOTICES[name]

    def authorize(self, name, value, *, confirmed=False):
        if self._closed or name not in NOTICES or (value and not confirmed):
            return False
        if value:
            self._enabled.add(name)
        else:
            self._enabled.discard(name)
            self.cancel('chat' if name=='memory' else name)
        return True

    def request(self, kind, content, *, voice='soft', volume=50):
        if self._closed or kind not in self._enabled:
            return None
        if kind in ('chat','speech'):
            if type(content) is not str or not content.strip() or len(content)>4000:
                return None
            payload = dict(text=content.strip())
            if kind=='speech':
                if voice not in ('soft','bright') or type(volume) is not int or not 0<=volume<=100:
                    return None
                payload.update(voice=voice,volume=volume)
        elif kind=='recognize' and type(content) is bytearray and 0<len(content)<=1920000:
            payload = dict(audio=content)
        else:
            return None
        self.cancel(kind)
        key = uuid4().hex
        timer = QTimer(self)
        timer.setSingleShot(True)
        memory = {}
        if kind=='chat' and 'memory' in self._enabled and self.memory_reader:
            from .memory_widgets import valid
            values = self.memory_reader()
            if values and valid(values):
                memory.update(values)
                payload['memory'] = memory
        job = self._jobs[key] = Job(kind,Event(),timer,memory)
        timer.timeout.connect(lambda:self._finish(key,None,'timeout'))
        timer.start(self.timeout_ms)
        if self._pool is None:
            self._pool = ThreadPoolExecutor(max_workers=3,thread_name_prefix='gugu-service')
        self._pool.submit(self._run,key,kind,payload,job.stop)
        return key

    def _run(self, key, kind, payload, stop):
        error = ''
        value = None
        try:
            if not stop.is_set():
                value = self.provider.run(kind,payload,stop)
        except Failure as exc:
            error = str(exc) if str(exc) in ERRORS else 'failed'
        except Exception:
            # Arbitrary provider exception strings may contain private inputs.
            error = 'failed'
        finally:
            if kind=='recognize':
                payload['audio'].clear()
        if not stop.is_set():
            self._done.emit(key,value,error)

    def _drop(self, key):
        job = self._jobs.pop(key,None)
        if job:
            job.stop.set()
            job.memory.clear()
            job.timer.stop()
            job.timer.deleteLater()
        return job

    @Slot(str,object,str)
    def _finish(self, key, value, error):
        if self._drop(key) and not self._closed:
            self.result.emit(key,value,error)

    def cancel(self, kind=None):
        for key,job in list(self._jobs.items()):
            if kind is None or job.kind==kind:
                self._drop(key)

    def suspend(self):
        self.cancel()
        if self._pool is not None:
            self._pool.shutdown(wait=True)
            self._pool = None

    def close(self):
        self._closed = True
        self.memory_reader = None
        self._enabled.clear()
        self.suspend()
