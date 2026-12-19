"""Simulated push-to-talk and playback. No access to audio hardware."""
from PySide6.QtCore import QEvent, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QPushButton,
                               QSpinBox, QVBoxLayout, QWidget)
from .companion_services import ERRORS


class SimulatedInput:
    def __init__(self):
        self.active = False
        self.buffer = bytearray()

    def start(self):
        self.active = True
        self.buffer = bytearray(b'simulated')

    def stop(self):
        self.active = False
        data,self.buffer = self.buffer,bytearray()
        return data


class VoiceControls(QWidget):
    def __init__(self, chat):
        super().__init__()
        self.chat = chat
        self.services = chat.services
        self.services.result.connect(self.receive)
        self.device = SimulatedInput()
        self.recognizing = self.speaking = None
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        note = QLabel('语音流程演示 · 不使用麦克风或扬声器。松开后填入示例文字，可以编辑再发送。')
        note.setWordWrap(True)
        layout.addWidget(note)
        self.microphone = QCheckBox('模拟语音输入')
        self.microphone.setToolTip(self.services.notice('recognize'))
        self.hold = QPushButton('按住说话')
        self.hold.installEventFilter(self)
        self.cancel = QPushButton('取消输入')
        self.speech = QCheckBox('模拟朗读')
        self.speech.setToolTip(self.services.notice('speech'))
        self.auto = QCheckBox('自动读新回复')
        self.voices = QComboBox()
        self.voices.setAccessibleName('朗读音色')
        self.voices.addItem('轻柔','soft')
        self.voices.addItem('明亮','bright')
        self.volume = QSpinBox()
        self.volume.setAccessibleName('朗读音量')
        self.volume.setRange(0,100)
        self.volume.setValue(50)
        self.volume.setSuffix('%')
        self.read = QPushButton('读上一条')
        self.stop = QPushButton('停止朗读')
        for widgets in ((self.microphone,self.hold,self.cancel),(self.speech,self.auto),
                        (self.voices,self.volume,self.read,self.stop)):
            row = QHBoxLayout()
            for button in widgets:
                if isinstance(button,QPushButton):
                    button.setAutoDefault(False)
                row.addWidget(button)
            row.addStretch()
            layout.addLayout(row)
        layout.addWidget(self.status)
        self.hold.pressed.connect(self.begin)
        self.hold.released.connect(self.end)
        self.cancel.clicked.connect(self.abort)
        self.read.clicked.connect(self.speak)
        self.stop.clicked.connect(self.silence)
        self.microphone.toggled.connect(lambda on:self.toggle('recognize',on))
        self.speech.toggled.connect(lambda on:self.toggle('speech',on))
        self.limit = QTimer(self)
        self.limit.setSingleShot(True)
        self.limit.timeout.connect(self.abort)
        self.sync()

    def sync(self):
        self.hold.setEnabled(self.microphone.isChecked() and not self.recognizing)
        self.cancel.setEnabled(bool(self.device.active or self.recognizing))
        self.stop.setEnabled(bool(self.speaking))
        for widget in (self.voices,self.volume,self.auto,self.read):
            widget.setEnabled(self.speech.isChecked())

    def toggle(self, kind, on):
        self.services.authorize(kind,on,confirmed=True)
        if not on:
            if kind=='speech':
                self.silence()
                self.auto.setChecked(False)
            else:
                self.abort()
        self.sync()

    def eventFilter(self, target, event):
        if event.type()==QEvent.WindowDeactivate or (target is self.hold and
                event.type()==QEvent.FocusOut and self.device.active):
            self.abort()
        return super().eventFilter(target,event)

    def begin(self):
        if 'recognize' not in self.services.enabled or self.device.active or self.recognizing:
            return
        self.silence()
        try:
            self.device.start()
        except (PermissionError,OSError) as exc:
            self.abort()
            self.status.setText('没有输入权限。' if isinstance(exc,PermissionError) else '输入设备不可用。')
            return
        self.limit.start(60000)
        self.status.setText('模拟输入中，松开结束。')
        self.sync()

    def end(self):
        if not self.device.active:
            return
        self.limit.stop()
        data = self.device.stop()
        self.recognizing = self.services.request('recognize',data)
        if not self.recognizing:
            data.clear()
        self.status.setText('正在模拟识别…' if self.recognizing else '没有收到有效输入。')
        self.sync()

    def abort(self):
        self.limit.stop()
        if self.device.active or self.recognizing:
            self.status.clear()
        if self.device.active:
            self.device.stop().clear()
        self.services.cancel('recognize')
        self.recognizing = None
        self.sync()

    def autoread(self):
        if self.auto.isChecked() and self.chat.pet._context_allowed(ignore_action=True,text=False):
            self.speak()

    def speak(self):
        if not self.chat.reply or self.device.active or self.recognizing:
            return
        self.speaking = self.services.request('speech',self.chat.reply,
                        voice=self.voices.currentData(),volume=self.volume.value())
        if self.speaking:
            self.status.setText('模拟朗读中…')
        self.sync()

    def silence(self):
        if self.speaking:
            self.status.clear()
        self.services.cancel('speech')
        self.speaking = None
        self.sync()

    def receive(self, key, value, error):
        if key==self.recognizing:
            self.recognizing = None
            if not error and type(value) is str and value.strip():
                self.chat.input.insert(value.strip())
                self.status.setText('请核对文字，确认后点发送。')
            else:
                self.status.setText(ERRORS.get(error,'未识别到文字。'))
        elif key==self.speaking:
            self.speaking = None
            self.status.setText(ERRORS.get(error,'模拟朗读结束。'))
        self.sync()
