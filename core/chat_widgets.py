"""User-submitted text only. History never leaves the modeless window."""
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QCheckBox,
    QLabel, QPushButton, QPlainTextEdit, QLineEdit)
from .companion_services import ERRORS, Services


def parse_reply(value):
    fallback = ('没听清，再和我说一次吧。',None)
    if type(value) is not dict or value.keys()-{'text','action'}:
        return fallback
    text,action = value.get('text'),value.get('action')
    if type(text) is not str or not text.strip() or len(text)>600:
        return fallback
    return text.strip(),action if type(action) is str else None


class ChatPage(QWidget):
    def __init__(self, pet):
        super().__init__()
        self.pet = pet
        self.services = Services(parent=self)
        self.services.result.connect(self.receive)
        self.pending = None
        self.last = ''
        self.reply = ''
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        notice = QLabel(self.services.notice('chat')+'回复是预设短句。'+self.services.notice('network'))
        notice.setWordWrap(True)
        layout.addWidget(notice)
        self.enable = QCheckBox('本次运行开启本地试聊')
        self.enable.toggled.connect(self.activate)
        layout.addWidget(self.enable)
        self.transcript = QPlainTextEdit()
        self.transcript.setReadOnly(True)
        self.transcript.setAccessibleName('本次聊天')
        self.transcript.setMaximumBlockCount(100)
        self.transcript.setMinimumHeight(155)
        self.transcript.setPlaceholderText('可以试试说“今天的事都做完了”。')
        layout.addWidget(self.transcript,1)
        row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setMaxLength(4000)
        self.input.setAccessibleName('输入聊天内容')
        self.input.setPlaceholderText('写好后按回车或点发送')
        self.input.returnPressed.connect(self.submit)
        self.send = QPushButton('发送')
        self.send.clicked.connect(self.submit)
        row.addWidget(self.input,1)
        row.addWidget(self.send)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.stop = QPushButton('中止')
        self.stop.clicked.connect(self.cancel)
        self.retry = QPushButton('重试')
        self.retry.clicked.connect(lambda:self.start(self.last))
        self.clear = QPushButton('清空对话')
        self.clear.clicked.connect(self.reset)
        for button in (self.send,self.stop,self.retry,self.clear):
            button.setAutoDefault(False)
            if button is not self.send:
                row.addWidget(button)
        layout.addLayout(row)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        from .voice_widgets import VoiceControls
        self.voice = VoiceControls(self)
        layout.addWidget(self.voice)
        from .memory_widgets import MemoryControls
        self.memory = MemoryControls(self,pet.records.path.parent)
        layout.addWidget(self.memory)
        self.sync()

    def activate(self, value):
        self.services.authorize('chat',value,confirmed=True)
        if not value:
            self.cancel()
        self.sync()

    def sync(self):
        active = 'chat' in self.services.enabled
        self.send.setEnabled(active and not self.pending)
        self.retry.setEnabled(bool(active and self.last and not self.pending))
        self.stop.setEnabled(bool(self.pending))

    def submit(self):
        text = self.input.text().strip()
        if self.start(text):
            self.last = text
            self.input.clear()
            self.transcript.appendPlainText('我　'+text)

    def start(self, text):
        if self.pending or not text:
            return False
        self.pending = self.services.request('chat',text)
        self.status.setText('在听呢…' if self.pending else ERRORS['denied'])
        self.sync()
        return bool(self.pending)

    def receive(self, key, value, error):
        if key!=self.pending:
            return
        self.pending = None
        self.status.setText(ERRORS.get(error,''))
        self.sync()
        if not error:
            self.reply,action = parse_reply(value)
            self.transcript.appendPlainText('咕咕嘎嘎　'+self.reply)
            if action:
                self.pet.chat_action(action)
            self.voice.autoread()

    def cancel(self):
        self.services.cancel('chat')
        self.pending = None
        self.status.clear()
        self.pet.cancel_chat_action()
        self.sync()

    def reset(self):
        self.suspend()
        self.last = self.reply = ''
        self.input.clear()
        self.transcript.clear()
        self.sync()

    def suspend(self):
        self.voice.abort()
        self.voice.silence()
        self.cancel()
        self.services.suspend()
