from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QCheckBox, QPushButton,
                               QComboBox, QLabel, QListWidget, QListWidgetItem, QMessageBox)
from .companion_records import AWARDS, FACTS, ITEMS


class RecordView(QWidget):
    def __init__(self, pet):
        super().__init__()
        self.pet = pet
        self.store = pet.records
        self.last = None
        self.switches = {}
        self.status = QLabel()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.addWidget(self.status)
        self.retry = QPushButton('有记录未保存，点此重试')
        self.retry.clicked.connect(lambda:self.saved(self.store.retry()))
        layout.addWidget(self.retry)
        for key,title in [('items','故事收藏'),('diary','生活日记'),('awards','隐藏成就')]:
            row = QHBoxLayout()
            check = self.switches[key] = QCheckBox('记录'+title)
            check.clicked.connect(lambda value,k=key:self.saved(self.store.enable(k,value)))
            clear = QPushButton('清空'+title)
            clear.clicked.connect(lambda _,k=key,t=title:self.erase(k,t))
            row.addWidget(check)
            row.addStretch()
            row.addWidget(clear)
            layout.addLayout(row)
            if key=='items':
                self.items = QListWidget()
                self.items.setFixedHeight(128)
                self.replay = QPushButton('回看选中故事')
                self.replay.clicked.connect(self.play)
                layout.addWidget(self.items)
                layout.addWidget(self.replay)
            elif key=='diary':
                self.days = QComboBox()
                self.days.setAccessibleName('日记日期')
                self.days.currentTextChanged.connect(self.show_day)
                self.delete = QPushButton('删除这一天')
                self.delete.clicked.connect(lambda:self.erase('diary',self.days.currentText(),self.days.currentText()))
                bar = QHBoxLayout()
                bar.addWidget(self.days,1)
                bar.addWidget(self.delete)
                layout.addLayout(bar)
                self.diary = QLabel()
                self.diary.setWordWrap(True)
                layout.addWidget(self.diary)
            else:
                self.awards = QLabel()
                layout.addWidget(self.awards)
        self.refresh()

    def play(self):
        selected = self.items.currentItem()
        if selected and not self.pet.replay_record(selected.data(Qt.UserRole)):
            self.status.setText('暂时不能回看，请等她醒着、可见时重试。')

    def erase(self, key, title, day=None):
        if title and QMessageBox.question(self,'清理相处记录',f'确认删除“{title}”的记录吗？删除后无法恢复。')==QMessageBox.Yes:
            self.saved(self.store.clear(key,day))

    def saved(self, ok):
        self.status.setText('' if ok else '保存失败，请重试。')
        self.last = None
        self.refresh()

    def show_day(self, day):
        keys = self.store.data['diary'].get(day,[])
        self.diary.setText(' '.join(FACTS[k] for k in keys) or '还没有日记。')
        self.delete.setEnabled(bool(keys))

    def refresh(self):
        doc = self.store.data
        self.retry.setVisible(bool(self.store.pending))
        if self.last is doc:
            return
        self.last = doc
        for key,check in self.switches.items():
            with QSignalBlocker(check):
                check.setChecked(doc['enabled'][key])
        self.items.clear()
        for key,day in doc['items'].items():
            title,source = ITEMS[key]
            item = QListWidgetItem(f'{title}  ·  {source}  ·  {day}')
            item.setData(Qt.UserRole,key)
            self.items.addItem(item)
        self.items.setCurrentRow(0)
        self.replay.setEnabled(bool(doc['items']))
        selected = self.days.currentText()
        self.days.clear()
        self.days.addItems(sorted(doc['diary'],reverse=True))
        self.days.setCurrentText(selected)
        self.show_day(self.days.currentText())
        self.awards.setText('\n'.join(f'{AWARDS[k]}  ·  {d}' for k,d in doc['awards'].items())
                            or '一起慢慢发现吧。')
