"""Two views of the same private notes, with explicit recovery of unsaved text."""
from PySide6.QtCore import QEvent, Qt, QTimer, QSignalBlocker
from PySide6.QtWidgets import (QWidget, QDialog, QVBoxLayout, QHBoxLayout, QPushButton,
    QLineEdit, QPlainTextEdit, QListWidget, QListWidgetItem, QLabel, QComboBox, QCheckBox)
from .window_geometry import clamp_position


def row(layout, *widgets):
    line = QHBoxLayout()
    for widget in widgets:
        line.addWidget(widget)
    layout.addLayout(line)


def fill(widget, pairs, selected=None):
    with QSignalBlocker(widget):
        widget.clear()
        for key, text in pairs:
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, key)
            widget.addItem(item)
            if key == selected:
                widget.setCurrentItem(item)


def listing(store, keys):
    return [(key, ('置顶 · ' if store.rows[key]['pinned'] else '')
             + ' '.join(store.rows[key]['body'].split())[:80]) for key in keys]


class NotesPage(QWidget):
    def __init__(self, pet):
        super().__init__()
        self.pet = pet
        self.store = pet.notes
        self.current = self.task_filter = None
        self.dirty = False
        self.timer = QTimer(self, singleShot=True, interval=550)
        self.timer.timeout.connect(self.flush)
        layout = QVBoxLayout(self)
        self.search = QLineEdit(placeholderText='搜索便签')
        self.archived = QCheckBox('已归档')
        self.new = QPushButton('新便签')
        row(layout,self.search,self.archived,self.new)
        self.filter_label = QPushButton('正在查看关联便签，点击看全部')
        self.filter_label.hide()
        layout.addWidget(self.filter_label)
        self.list = QListWidget()
        self.list.setMinimumHeight(116)
        layout.addWidget(self.list)
        self.body = QPlainTextEdit(placeholderText='记下一件事，停笔后自动保存。')
        self.body.setMinimumHeight(126)
        self.body.installEventFilter(self)
        layout.addWidget(self.body)
        self.link = QComboBox()
        self.jump = QPushButton('前往待办')
        row(layout,self.link,self.jump)
        self.pin = QCheckBox('置顶')
        self.archive = QCheckBox('归档')
        self.delete = QPushButton('删除')
        self.retry = QPushButton('保存 / 重试')
        row(layout,self.pin,self.archive,self.delete,self.retry)
        self.status = QLabel('便签仅保存在这台电脑上。')
        if self.store.store.recovered:
            self.status.setText('已从上次备份恢复便签。')
        layout.addWidget(self.status)
        self.list.currentItemChanged.connect(self._select)
        self.archived.toggled.connect(self.refresh)
        self.search.textChanged.connect(self.refresh)
        self.new.clicked.connect(lambda: self.open_note(None))
        self.filter_label.clicked.connect(lambda: self.for_task(None))
        self.body.textChanged.connect(self._edited)
        self.link.currentIndexChanged.connect(self._metadata)
        self.pin.toggled.connect(self._metadata)
        self.archive.toggled.connect(self._metadata)
        self.jump.clicked.connect(self._jump)
        self.delete.clicked.connect(self._remove)
        self.retry.clicked.connect(self.flush)
        self.store.changed.connect(self.refresh)
        self.refresh()
        self.open_note(None)

    def eventFilter(self, obj, event):
        if obj is self.body:
            if event.type() == QEvent.FocusIn:
                self.pet._editing_note = True
            elif event.type() == QEvent.FocusOut:
                self.pet._editing_note = False
                self.flush()
        return super().eventFilter(obj,event)

    def _edited(self):
        self.dirty = True
        self.timer.start()

    def _metadata(self):
        self.jump.setEnabled(bool(self.link.currentData()))
        if self.body.toPlainText().strip():
            self.dirty = True
            self.flush()

    def flush(self):
        self.timer.stop()
        if not self.dirty:
            return True
        text = self.body.toPlainText()
        if not text.strip():
            self.status.setText('内容为空，原文保留。要移除这条便签请用删除。')
            self.dirty = False
            return True
        key = self.store.put(text,self.current,task=self.link.currentData(),
                             pinned=self.pin.isChecked(),archived=self.archive.isChecked())
        if not key:
            self.status.setText('未保存，草稿还在。请检查保存目录后重试。')
            return False
        self.current, self.dirty = key, False
        self.status.setText('已保存到本机')
        self.refresh()
        return True

    def _remove(self):
        if self.current and not self.store.remove(self.current):
            self.status.setText('未删除，请重试。')
            return
        self.dirty = False
        self.open_note(None)

    def _select(self, item):
        if item:
            self.open_note(item.data(Qt.UserRole))

    def open_note(self, key):
        if not self.flush():
            self.refresh()
            return
        note = self.store.rows.get(key,{})
        self.current = key
        with QSignalBlocker(self.body), QSignalBlocker(self.pin), QSignalBlocker(self.archive), QSignalBlocker(self.link):
            self.body.setPlainText(note.get('body',''))
            self.pin.setChecked(note.get('pinned',False))
            self.archive.setChecked(note.get('archived',False))
            self.link.setCurrentIndex(max(0,self.link.findData(note.get('task',self.task_filter))))
        self.jump.setEnabled(bool(self.link.currentData()))
        self.refresh()

    def for_task(self, key):
        if not self.flush():
            return
        self.task_filter = key
        self.filter_label.setVisible(bool(key))
        self.search.clear()
        self.archived.setChecked(False)
        self.open_note(None)

    def refresh(self):
        tasks = self.pet.cfg['tasks']
        ids = {t['id'] for t in tasks}
        if self.task_filter not in ids:
            self.task_filter = None
            self.filter_label.hide()
        current = self.link.currentData()
        with QSignalBlocker(self.link):
            self.link.clear()
            self.link.addItem('不关联待办',None)
            for task in tasks:
                self.link.addItem(task['title'],task['id'])
            self.link.setCurrentIndex(max(0,self.link.findData(current)))
        self.jump.setEnabled(bool(self.link.currentData()))
        keys = self.store.find(self.search.text(),self.task_filter,self.archived.isChecked())
        fill(self.list,listing(self.store,keys),self.current)

    def _jump(self):
        key = self.link.currentData()
        if key and self.flush():
            panel = self.pet.open_controls('focus')
            for i in range(panel.task_list.count()):
                if panel.task_list.item(i).data(Qt.UserRole) == key:
                    panel.task_list.setCurrentRow(i)
                    break


class QuickNotes(QDialog):
    def __init__(self, pet):
        super().__init__(pet, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.pet = pet
        self.setStyleSheet('QDialog {background:#fbf9ff;border:1px solid #bdaed4;} QWidget {font-size:14px;}')
        self.setFixedSize(300,280)
        layout = QVBoxLayout(self)
        self.open_all = QPushButton('打开全部便签')
        close = QPushButton('收起')
        row(layout,self.open_all,close)
        close.clicked.connect(self.close)
        self.input = QLineEdit(placeholderText='回车记下便签')
        self.save = QPushButton('保存')
        row(layout,self.input,self.save)
        self.status = QLabel('近期事项')
        layout.addWidget(self.status)
        self.recent = QListWidget()
        layout.addWidget(self.recent)
        self.open_all.clicked.connect(lambda: self.pet.open_controls('notes'))
        self.save.clicked.connect(self.submit)
        self.input.returnPressed.connect(self.submit)
        self.recent.itemActivated.connect(self._open)
        self.pet.notes.changed.connect(self.refresh)
        self.refresh()

    def _open(self,item):
        kind,key = item.data(Qt.UserRole)
        if kind == 'note':
            self.pet.open_controls('notes').notes.open_note(key)
        else:
            panel = self.pet.open_controls('focus')
            for i in range(panel.task_list.count()):
                if panel.task_list.item(i).data(Qt.UserRole) == key:
                    panel.task_list.setCurrentRow(i)

    def refresh(self):
        tasks = [(('task',t['id']),'待办 · '+t['title']) for t in self.pet.cfg['tasks'] if not t['done']]
        store = self.pet.notes
        notes = [(('note',key),text) for key,text in listing(store,store.find()[:6])]
        fill(self.recent,notes+tasks[:4])

    def submit(self):
        body = self.input.text()
        if body.strip():
            if self.pet.notes.put(body):
                self.input.clear()
                self.status.setText('已保存 · 近期事项')
            else:
                self.status.setText('保存失败，请重试')

    def follow(self):
        area, rect = self.pet._screen_at(),self.pet.geometry()
        x = rect.right()+6
        if x+self.width() > area.right()+1:
            x = rect.left()-self.width()-6
        self.move(*clamp_position(area.getRect(),(self.width(),self.height()),(x,rect.top())))

    def showEvent(self,event):
        super().showEvent(event)
        self.pet._editing_note = True
        self.follow()

    def hideEvent(self,event):
        self.submit()
        self.pet._editing_note = False
        super().hideEvent(event)
