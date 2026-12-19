"""Two explicit local fields. No inferred context, draft persistence or backups."""
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QLabel, QCheckBox, QPushButton
from .local_store import LocalStore

LIMITS = dict(nickname=32,likes=200)


def valid(data):
    return isinstance(data,dict) and all(k in LIMITS and type(v) is str and
        0<len(v)<=LIMITS[k] and v.isprintable() for k,v in data.items())


class MemoryControls(QWidget):
    def __init__(self, chat, directory):
        super().__init__()
        self.chat = chat
        self.directory = directory
        self.allow = QCheckBox('本次运行允许使用长期记忆')
        self.allow.toggled.connect(self.toggle)
        self.fields,self.save,self.forget = {},{},{}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.addWidget(self.allow)
        details = QLabel(chat.services.notice('memory')+' 关闭后保留本机文件，重新启用才能读取。')
        details.setWordWrap(True)
        layout.addWidget(details)
        for key,label in [('nickname','怎么称呼你'),('likes','你喜欢什么')]:
            row = QHBoxLayout()
            field = self.fields[key] = QLineEdit()
            field.setPlaceholderText(label)
            field.setAccessibleName(label)
            field.setMaxLength(LIMITS[key])
            row.addWidget(field,1)
            save = self.save[key] = QPushButton('记住')
            forget = self.forget[key] = QPushButton('忘记')
            save.clicked.connect(lambda _,k=key:self.edit(k,self.fields[k].text().strip()))
            forget.clicked.connect(lambda _,k=key:self.edit(k,None))
            for button in (save,forget):
                button.setAutoDefault(False)
                button.setAccessibleName(button.text()+label)
                row.addWidget(button)
            layout.addLayout(row)
        self.clear = QPushButton('清空长期记忆')
        self.clear.setAutoDefault(False)
        self.clear.clicked.connect(lambda:self.edit(None,None))
        self.status = QLabel()
        layout.addWidget(self.clear)
        layout.addWidget(self.status)
        chat.services.memory_reader = self.read
        self.show_fields({})

    def store(self):
        return LocalStore(self.directory,'memory',{},valid,backup=False)

    def read(self):
        if 'memory' not in self.chat.services.enabled:
            return {}
        return self.store().data

    def show_fields(self, values):
        on = self.allow.isChecked()
        for key,field in self.fields.items():
            field.setText(values.get(key,''))
            for widget in (field,self.save[key],self.forget[key]):
                widget.setEnabled(on)
        self.clear.setEnabled(on)

    def toggle(self, value):
        self.chat.suspend()
        self.chat.services.authorize('memory',value,confirmed=True)
        self.show_fields(self.read() if value else {})
        self.status.clear()

    def edit(self, key, value):
        if 'memory' not in self.chat.services.enabled:
            return
        if value=='':
            self.status.setText('请填写内容，删除时点“忘记”。')
            return
        doc = self.store()
        updated = doc.data.copy()
        if key is None:
            updated.clear()
        elif value is None:
            updated.pop(key,None)
        else:
            updated[key] = value
        if not doc.commit(updated):
            self.status.setText('保存失败，原记忆仍在。请重试。')
            return
        self.chat.suspend()
        for name,field in self.fields.items():
            if key is None or name==key:
                field.setText(updated.get(name,''))
        self.status.setText('已更新本机记忆。')
