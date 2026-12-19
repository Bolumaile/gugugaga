"""One modeless window for animation browsing, preferences and focus sessions."""
import math
import time
from PySide6.QtCore import Qt, QTimer, QSize, QEvent, QDateTime, QSignalBlocker
from PySide6.QtWidgets import QDateTimeEdit
from PySide6.QtGui import QImage, QPixmap, QIcon, QPainter, QColor
from PySide6.QtWidgets import (QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QTabWidget, QListWidget, QListWidgetItem, QLineEdit, QCheckBox,
    QSpinBox, QDoubleSpinBox, QFormLayout, QComboBox, QScrollArea, QSizePolicy)
from . import actions_skel as A
from .anim_skel import FrameSeq, SkelEngine, IdleDrive
from .motion_preferences import PRESETS as MOTION_PRESETS, RANGES as MOTION_RANGES
from .sequence_catalog import CATEGORIES, SPECS


def update_control(widget, setter, value):
    blocked = widget.blockSignals(True)
    try:
        getattr(widget, setter)(value)
    finally:
        widget.blockSignals(blocked)


class ControlCenter(QDialog):
    def __init__(self, pet):
        super().__init__(pet, Qt.Window)
        self.pet = pet
        self.setWindowTitle('咕咕嘎嘎 · 陪伴小屋')
        self.setMinimumSize(460, 360)
        area = self.screen().availableGeometry()
        self.resize(min(760, area.width()-32), min(730, area.height()-48))
        self.setStyleSheet('''
            QDialog, QScrollArea, QScrollArea > QWidget > QWidget { background: #f7f5fb; }
            QWidget { color: #292638; font-family: "Microsoft YaHei UI"; font-size: 14px; }
            QLabel#heading { font-size: 24px; font-weight: 600; }
            QLabel#clock { font-size: 48px; font-weight: 600; color: #59429c; }
            QPushButton { background: #ede7fa; border: 1px solid #c6b8e1; border-radius: 7px; padding: 8px 12px; min-height: 20px; }
            QPushButton:hover { background: #e0d6f3; }
            QPushButton:checked { background: #674ca4; color: white; border-color: #59429c; }
            QPushButton:disabled { color: #77717f; background: #efedf1; border-color: #d6d2dc; }
            QPushButton:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QListWidget:focus { border: 2px solid #7355af; }
            QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QListWidget { background: white; border: 1px solid #c9c3d3; border-radius: 5px; padding: 6px; }
            QListWidget::item { min-height: 40px; padding: 5px; }
            QListWidget::item:selected { background: #e8dff7; color: #302144; }
            QCheckBox { spacing: 8px; min-height: 32px; }
            QTabBar::tab { padding: 10px 18px; }
            QTabBar::tab:selected { color: #59429c; font-weight: 600; }
        ''')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        heading = QLabel('陪伴小屋'); heading.setObjectName('heading')
        layout.addWidget(heading)
        layout.addWidget(QLabel('选一个动作，调整她的习惯，或一起专心做点事。'))
        self.tabs = QTabWidget()
        self.pages = {}
        self._flex_rows = []
        layout.addWidget(self.tabs, 1)
        self.factories = {factory().name: (label, factory) for label, factory in pet.action_menu}
        self.preview_action = None
        self.preview_engine = SkelEngine(IdleDrive(H=pet.height_px, seed=7))
        self.preview_timer = QTimer(self)
        self.preview_timer.setInterval(33)
        self.preview_timer.timeout.connect(self._preview_tick)
        self._preview_time = time.monotonic()
        self.preview_phase = 'complete'
        self._preview_phase_time = 0.
        self._preview_paused = False
        self._preview_pixmap = None
        self._actions_page()
        self._settings_page()
        self._focus_page()
        study = QCheckBox('专注时播放学习故事（需要完整学习素材）')
        study.setEnabled('story_study' in self.pet.stories)
        study.toggled.connect(lambda value:self.pet.apply_preferences({'visual_focus':value}))
        self.settings['visual_focus'] = study
        self.pages['focus'].widget().layout().insertWidget(2,study)
        from .note_widgets import NotesPage
        self.notes = NotesPage(self.pet)
        self._page('便签','notes').addWidget(self.notes)
        self._records_page()
        from .chat_widgets import ChatPage
        self.chat = ChatPage(pet)
        self._page('聊天','chat').addWidget(self.chat)
        self.installEventFilter(self.chat.voice)
        self.save_status = QLabel('偏好会自动保存'); self.save_status.setWordWrap(True)
        layout.addWidget(self.save_status)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(500)
        self.refresh_timer.timeout.connect(self.refresh)
        self.tabs.currentChanged.connect(self._tab_changed)
        self._populate_actions()

    def _flex_row(self):
        row = QHBoxLayout()
        self._flex_rows.append(row)
        return row

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Reserve space for the tab frame and the vertical scrollbar.
        direction = (QHBoxLayout.TopToBottom if event.size().width()<560
                     else QHBoxLayout.LeftToRight)
        for row in self._flex_rows:
            if row.direction()!=direction:
                row.setDirection(direction)

    def _page(self, title, key):
        page = QWidget()
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidget(page)
        self.pages[key] = scroll
        self.tabs.addTab(scroll, title)
        layout = QVBoxLayout(page); layout.setSpacing(12)
        return layout

    def _records_page(self):
        layout = self._page('相处记录','records')
        layout.addWidget(QLabel('种子开花送给你'))
        self.garden_label = QLabel()
        self.garden_button = QPushButton()
        self.garden_status = QLabel('每个见面的日子长一步，错过几天也不会枯萎。')
        self.garden_status.setWordWrap(True)
        self.garden_button.clicked.connect(self._garden_action)
        for widget in (self.garden_label,self.garden_button,self.garden_status):
            layout.addWidget(widget)
        from .record_widgets import RecordView
        self.records_view = RecordView(self.pet)
        layout.addWidget(self.records_view)
        layout.addStretch()

    def _garden_action(self):
        self.garden_status.setText(self.pet.garden_action())
        self._garden_refresh()

    def _garden_refresh(self):
        plant = self.pet.plant
        data = plant.data
        text,button = '花盆还是空的','种下种子'
        if data:
            text,button = plant.titles[data['stage']],'浇水'
            if data['delivered']:
                text,button = '一朵亲手送给你的花','已送达'
            elif plant.pending:
                button = '收下这朵花'
            elif data['watered']:
                button = '今天已经浇过水了'
        self.garden_label.setText(text)
        self.garden_button.setText(button)
        self.garden_button.setEnabled(plant.pending or not (data.get('delivered') or data.get('watered')))

    def _actions_page(self):
        layout = self._page('动作','actions')
        self.search = QLineEdit(); self.search.setPlaceholderText('搜索动作名称')
        self.search.setAccessibleName('搜索动作')
        self.only_favorites = QCheckBox('只看收藏')
        bar = QHBoxLayout(); bar.addWidget(self.search, 1); bar.addWidget(self.only_favorites)
        layout.addLayout(bar)
        categories = self._flex_row()
        self.category_filter = QComboBox()
        self.category_filter.setAccessibleName('筛选动作分类')
        self.category_filter.addItem('全部分类', None)
        for key, label in CATEGORIES.items():
            self.category_filter.addItem(label, key)
        self.category_weight = QDoubleSpinBox()
        self.category_weight.setAccessibleName('当前分类的轮播偏好')
        self.category_weight.setRange(.25, 4.)
        self.category_weight.setSingleStep(.25)
        self.category_weight.setKeyboardTracking(False)
        self.category_weight.setSuffix(' 倍')
        self.reset_category = QPushButton('重置本类')
        categories.addWidget(self.category_filter, 1)
        weights = QHBoxLayout()
        weights.addWidget(QLabel('轮播偏好'))
        weights.addWidget(self.category_weight)
        weights.addWidget(self.reset_category)
        categories.addLayout(weights)
        layout.addLayout(categories)
        self.category_hint = QLabel()
        self.category_hint.setWordWrap(True)
        layout.addWidget(self.category_hint)
        row = self._flex_row()
        self.action_list = QListWidget(); self.action_list.setAccessibleName('动作列表')
        self.action_list.setMinimumHeight(124)
        self.action_list.setIconSize(QSize(42, 42)); self.action_list.setMinimumWidth(160)
        row.addWidget(self.action_list, 1)
        right = QVBoxLayout(); right.setSpacing(8)
        self.preview = QLabel('选择一个动作预览'); self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(180, 180)
        self.preview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.preview.installEventFilter(self)
        self.preview.setStyleSheet('background: #eeeaf4; border-radius: 12px;')
        self.preview_status = QLabel(); self.preview_status.setWordWrap(True)
        right.addWidget(self.preview, 1); right.addWidget(self.preview_status)
        self.favorite = QCheckBox('收藏这个动作')
        self.auto_action = QCheckBox('参与自动播放')
        self.play_desktop = QPushButton('让桌宠做这个动作')
        self.replay = QPushButton('重新预览 / 重试加载')
        self.preview_chain = QCheckBox('检查待机 → 动作 → 待机（仅预览）')
        self.preview_chain.setChecked(not self.pet.cfg.get('continuous_play', True))
        right.addWidget(self.preview_chain)
        options = QHBoxLayout()
        self.preview_speed = QComboBox(); self.preview_speed.setAccessibleName('预览速度')
        for label, speed in [('正常速度', 1.), ('半速', .5), ('四分之一速', .25)]:
            self.preview_speed.addItem(label, speed)
        self.preview_background = QComboBox(); self.preview_background.setAccessibleName('预览背景')
        self.preview_background.addItems(['淡紫底', '白底', '黑底', '棋盘底'])
        options.addWidget(self.preview_speed); options.addWidget(self.preview_background); right.addLayout(options)
        self.branch = QComboBox()
        self.branch.setAccessibleName('预览结局')
        self.branch.currentIndexChanged.connect(self._retry_preview)
        right.addWidget(self.branch)
        controls = QHBoxLayout()
        self.pause_preview = QPushButton('暂停预览'); self.step_preview = QPushButton('前进 1/30 秒')
        controls.addWidget(self.pause_preview); controls.addWidget(self.step_preview); right.addLayout(controls)
        row.addLayout(right, 1); layout.addLayout(row, 1)
        preferences = QHBoxLayout(); preferences.addWidget(self.favorite); preferences.addWidget(self.auto_action)
        layout.addLayout(preferences)
        buttons = QHBoxLayout(); buttons.addWidget(self.play_desktop); buttons.addWidget(self.replay)
        layout.addLayout(buttons)
        note = QLabel('预览不会打断桌宠，可选择喜欢的动作在桌面播放。'); note.setWordWrap(True)
        layout.addWidget(note)
        self.search.textChanged.connect(self._populate_actions)
        self.only_favorites.toggled.connect(self._populate_actions)
        self.category_filter.currentIndexChanged.connect(self._populate_actions)
        self.category_weight.valueChanged.connect(self._set_category_weight)
        self.reset_category.clicked.connect(lambda: self.category_weight.setValue(1.))
        self.action_list.currentItemChanged.connect(self._select_action)
        self.favorite.toggled.connect(lambda enabled: self._change_action_list('favorite_actions', enabled))
        self.auto_action.toggled.connect(lambda enabled: self._change_action_list('disabled_auto_actions', not enabled))
        self.play_desktop.clicked.connect(self._play_desktop)
        self.replay.clicked.connect(self._retry_preview)
        self.preview_chain.toggled.connect(self._select_action)
        self.preview_background.currentIndexChanged.connect(self._paint_preview)
        self.pause_preview.clicked.connect(self._toggle_preview_pause)
        self.step_preview.clicked.connect(lambda: self._preview_tick(step_seconds=1/30))

    def _selected(self):
        item = self.action_list.currentItem()
        return item.data(Qt.UserRole) if item is not None else None

    def _sync_category_weight(self):
        key = self.category_filter.currentData()
        value = self.pet.cfg.get('category_weights', {}).get(key, 1.)
        self.category_weight.setEnabled(key is not None)
        update_control(self.category_weight, 'setValue', value)
        self.reset_category.setEnabled(key is not None and value != 1.)

    def _set_category_weight(self, value):
        key = self.category_filter.currentData()
        if key is None:
            return
        weights = dict(self.pet.cfg.get('category_weights', {}))
        if value == 1.:
            weights.pop(key, None)
        else:
            weights[key] = value
        self.pet.apply_preferences({'category_weights': weights})
        self._sync_category_weight()

    def _populate_actions(self, *_):
        selected = self._selected()
        category = self.category_filter.currentData()
        self._sync_category_weight()
        self.category_hint.setText('选择分类后，可以调整这类动作在每轮里的出场顺序。'
                                   if category is None else
                                   '偏好越高，越可能先播放。每轮仍会播完已启用的动作。')
        self.action_list.blockSignals(True)
        self.action_list.clear()
        favorites = self.pet.cfg.get('favorite_actions', [])
        for name, (label, _) in self.factories.items():
            # Menu-only procedural actions, such as blinking, have no sequence.
            spec = SPECS.get(name)
            group = spec.category if spec else 'daily'
            if category is not None and category != group:
                continue
            if self.search.text().strip().casefold() not in label.casefold():
                continue
            if self.only_favorites.isChecked() and name not in favorites:
                continue
            item = QListWidgetItem(('已收藏 · ' if name in favorites else '') + label)
            item.setData(Qt.UserRole, name)
            self.action_list.addItem(item)
            if name == selected:
                self.action_list.setCurrentItem(item)
        if self.action_list.currentRow() < 0 and self.action_list.count():
            self.action_list.setCurrentRow(0)
        self.action_list.blockSignals(False)
        self._select_action()

    def _select_action(self, *_):
        self._release_preview()
        self.preview_engine = SkelEngine(IdleDrive(H=self.pet.height_px, seed=7))
        self._preview_paused = False
        self.pause_preview.setText('暂停预览')
        self.pause_preview.setEnabled(False); self.step_preview.setEnabled(False)
        self._preview_pixmap = None
        name = self._selected()
        bundle = self.pet.stories.get(name)
        with QSignalBlocker(self.branch):
            keep = self.branch.currentData()
            self.branch.clear()
            if bundle:
                from .story_catalog import CARDS
                self.branch.addItem('随机结局', None)
                for ending in CARDS[bundle.key].endings:
                    names = {'fish':'小鱼','boot':'旧鞋','nothing':'空手','heart':'爱心',
                             'empty':'倒空袋子','hide':'藏起零食','close':'合书',
                             'upside_down':'书拿反了','win':'胜利','lose':'失败',
                             'picture':'展示作品','nod':'点头','stretch':'伸懒腰','wake':'起床'}
                    self.branch.addItem(names[ending],ending)
                self.branch.setCurrentIndex(max(0,self.branch.findData(keep)))
            self.branch.setVisible(bool(bundle))
        for widget in (self.favorite, self.play_desktop, self.replay):
            widget.setEnabled(name is not None)
        pool = self.pet.CONTINUOUS_PLAY_SEQS if self.pet.cfg.get('continuous_play', True) else self.pet.AUTO_PLAY_SEQS
        self.auto_action.setEnabled(name in {n for n, _ in pool})
        update_control(self.favorite, 'setChecked', name in self.pet.cfg.get('favorite_actions', []))
        update_control(self.auto_action, 'setChecked', self.auto_action.isEnabled()
                       and name not in self.pet.cfg.get('disabled_auto_actions', []))
        self.auto_action.setToolTip('还需在设置页开启自主动作。' if self.auto_action.isEnabled() else '此动作只支持手动播放。')
        self.preview.clear()
        if name is None:
            self.preview.setText('没有匹配的动作'); self.preview_status.setText('试试其他分类、关键词或取消“只看收藏”。')
            return
        if self.isVisible() and self.tabs.currentIndex() == 0:
            self.preview_timer.start()
            self._preview_time = time.monotonic()
            self._preview_tick()

    def _preview_tick(self, step_seconds=None):
        name = self._selected()
        if name is None or not self.isVisible() or self.tabs.currentIndex() != 0:
            self._release_preview(); return
        if self._preview_paused and step_seconds is None:
            return
        action = self.factories[name][1]() if self.preview_action is None else self.preview_action
        if name in self.pet.stories and self.preview_action is None:
            from .story_player import StoryAction
            action = StoryAction(self.pet.stories[name],self.branch.currentData(),preview=True)
        if isinstance(action, FrameSeq):
            self.pet._preview_sequence = name
            self.pet._protect_sequence_cache()
            status = self.pet._loader.request(name, priority=50)
            if status == 'failed':
                self.preview_status.setText('素材读取失败，请重试加载。')
                self.play_desktop.setEnabled(False); self.preview_timer.stop(); return
            if status != 'ready':
                self.preview_status.setText('正在准备预览…'); return
        if self.preview_action is None:
            self.preview_action = action
            self.preview_phase = 'before' if self.preview_chain.isChecked() else 'action'
            self._preview_phase_time = 0.
            if self.preview_phase == 'action':
                self.preview_engine.play(action, force=True)
            self.pause_preview.setEnabled(True)
            self._preview_time = time.monotonic()
        now = time.monotonic()
        dt = step_seconds if step_seconds is not None else min(.1, max(0, now-self._preview_time)) * self.preview_speed.currentData()
        if self.preview_phase == 'complete':
            return
        self.preview_engine.idle.scale(self.pet.height_px)
        self.preview_engine.idle.motion_enabled = self.pet.cfg.get('idle_motion', True)
        self.preview_engine.step(dt)
        self._preview_phase_time += dt
        if self.preview_phase == 'before' and self._preview_phase_time >= 1:
            self.preview_phase = 'action'; self._preview_phase_time = 0.
            self.preview_engine.play(action, force=True)
            self.preview_engine.step(0)
        elif self.preview_phase == 'action' and action.finished:
            self.preview_phase = 'after' if self.preview_chain.isChecked() else 'complete'
            self._preview_phase_time = 0.
        elif self.preview_phase == 'after' and self._preview_phase_time >= 1:
            self.preview_phase = 'complete'
        self._preview_time = now
        im = self.pet.rig.render(self.preview_engine.nested())
        qi = QImage(im.tobytes(), im.width, im.height, im.width*4, QImage.Format_RGBA8888).copy()
        pixmap = QPixmap.fromImage(qi)
        self._preview_pixmap = pixmap
        self._paint_preview()
        item = self.action_list.currentItem()
        if item is not None and item.icon().isNull():
            thumbnail = pixmap.scaled(self.action_list.iconSize(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            item.setIcon(QIcon(thumbnail))
        status = '可播放'
        phase = {'before': '动作前待机', 'action': '动作播放中', 'after': '动作后待机', 'complete': '预览结束'}[self.preview_phase]
        self.preview_status.setText(status + ' · ' + phase)
        self.play_desktop.setEnabled(True)
        if self.preview_phase == 'complete':
            self.preview_timer.stop()
            self.pause_preview.setEnabled(False); self.step_preview.setEnabled(False)

    def _paint_preview(self, *_):
        if self._preview_pixmap is None:
            return
        background = self.preview_background.currentText()
        canvas = QPixmap(self.preview.size())
        canvas.fill(QColor({'白底': '#ffffff', '黑底': '#000000', '棋盘底': '#ffffff'}.get(background, '#eeeaf4')))
        painter = QPainter(canvas)
        if background == '棋盘底':
            for y in range(0, canvas.height(), 12):
                for x in range(0, canvas.width(), 12):
                    if (x//12 + y//12) % 2:
                        painter.fillRect(x, y, 12, 12, QColor('#c8c8c8'))
        image = self._preview_pixmap.scaled(canvas.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        painter.drawPixmap((canvas.width()-image.width())//2, (canvas.height()-image.height())//2, image)
        painter.end()
        self.preview.setPixmap(canvas)

    def eventFilter(self, watched, event):
        if watched is self.preview and event.type() == QEvent.Resize:
            self._paint_preview()
        return super().eventFilter(watched, event)

    def _toggle_preview_pause(self):
        self._preview_paused = not self._preview_paused
        self.pause_preview.setText('继续预览' if self._preview_paused else '暂停预览')
        self.step_preview.setEnabled(self._preview_paused)
        self._preview_time = time.monotonic()
        self.preview_timer.stop() if self._preview_paused else self.preview_timer.start()

    def _retry_preview(self):
        name = self._selected()
        if name is not None:
            if name in SPECS:
                self.pet._loader.request(name, priority=50, retry=True)
            self._select_action()

    def _release_preview(self):
        self.preview_timer.stop()
        self.preview_action = None
        self.preview_phase = 'complete'
        self.preview_engine.stop_action()
        self.pet._preview_sequence = None
        self.pet._protect_sequence_cache()

    def _change_action_list(self, key, enabled):
        name = self._selected()
        if name is None:
            return
        values = set(self.pet.cfg.get(key, []))
        values.add(name) if enabled else values.discard(name)
        self.pet.apply_preferences({key: sorted(values)})
        if key == 'favorite_actions':
            self._populate_actions()

    def _play_desktop(self):
        name = self._selected()
        if name in self.pet.stories and self.branch.currentData() is not None:
            from functools import partial
            from .story_player import StoryAction
            self.pet.do_action(partial(StoryAction, self.pet.stories[name], self.branch.currentData()))
        elif name:
            self.pet.do_action(self.factories[name][1])

    def _settings_page(self):
        layout = self._page('设置','settings')
        presets = QHBoxLayout()
        for label, values in (
            ('安静陪伴', dict(auto_play=False, idle_talk=False, companion=False, context_companion=False, idle_speed=.55)),
            ('日常', dict(auto_play=True, idle_talk=True, companion=True, context_companion=True, idle_speed=1, auto_play_after=24)),
            ('活泼', dict(auto_play=True, idle_talk=True, companion=True, context_companion=True, idle_speed=1.6, auto_play_after=24))):
            button = QPushButton(label)
            button.clicked.connect(lambda _=False, v=values: self.pet.apply_preferences(v))
            presets.addWidget(button)
        layout.addLayout(presets)
        form = QFormLayout()
        form.addRow('角色大小', QLabel('小尺寸 · 180 px'))
        self.speed = QDoubleSpinBox(); self.speed.setRange(.1, 4); self.speed.setSingleStep(.1)
        self.speed.setKeyboardTracking(False)
        self.gap = QSpinBox(); self.gap.setRange(0, 86400); self.gap.setSuffix(' 秒'); self.gap.setKeyboardTracking(False)
        for label, widget, key in [('待机活跃度', self.speed, 'idle_speed'),
                                   ('间歇播放最短间隔', self.gap, 'auto_play_after')]:
            form.addRow(label, widget)
            widget.valueChanged.connect(lambda value, k=key: self.pet.apply_preferences({k: value}))
        layout.addLayout(form)
        self.settings = {}
        for key, label in [('always_on_top', '保持桌宠置顶'), ('bubble', '显示气泡'),
                           ('mask', '透明区域允许鼠标穿透'), ('companion', '打字时陪伴'),
                           ('idle_talk', '偶尔说话'), ('auto_play', '没人理时自己演动作'),
                           ('continuous_play', '动作连续轮播，中间不停'),
                           ('idle_motion', '待机时轻呼吸与轻晃'),
                           ('dream_words', '睡着时偶尔显示梦话（仅文字）'),
                           ('context_companion', '情境问候（见面、回来和专注完成）')]:
            box = QCheckBox(label); self.settings[key] = box; layout.addWidget(box)
            box.toggled.connect(lambda value, k=key: self.pet.apply_preferences({k: value}))
        note = QLabel('连续轮播直接衔接已启用的普通动作，不插入站立等待。关闭连续轮播后才使用间隔与冷却。睡眠、拖拽和专注免打扰优先。')
        note.setWordWrap(True); layout.addWidget(note)
        self._roaming_settings(layout)
        self.sleep_variant = QComboBox()
        for key,label,name in [('classic','原来的趴睡',None),('blanket','盖毯子','story_sleep'),
                               ('pillow','抱枕睡','story_sleep_pillow')]:
            self.sleep_variant.addItem(label+('（缺素材时趴睡）' if name and name not in self.pet.stories else ''),key)
        self.sleep_variant.currentIndexChanged.connect(lambda _:
            self.pet.apply_preferences({'sleep_variant':self.sleep_variant.currentData()}))
        layout.addWidget(QLabel('下一次入睡的睡姿'))
        layout.addWidget(self.sleep_variant)
        self._pass_settings(layout)
        self._motion_settings(layout)
        layout.addStretch()

    def _pass_settings(self, layout):
        controller = self.pet.passthrough
        self.pass_toggle = QCheckBox('整只穿透，点击和滚轮交给下层窗口')
        self.pass_toggle.setChecked(controller.active)
        self.pass_toggle.clicked.connect(controller.set_active)
        layout.addWidget(self.pass_toggle)
        self.pass_key = QComboBox()
        self.pass_key.addItem('无快捷键','')
        for letter in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ':
            self.pass_key.addItem('Ctrl + Alt + '+letter,letter)
        self.pass_key.setCurrentIndex(max(0,self.pass_key.findData(controller.key)))
        self.pass_hold = QCheckBox('按住时临时穿透')
        self.pass_hold.setChecked(controller.hold)
        apply = QPushButton('应用热键')
        apply.clicked.connect(self._apply_pass_key)
        line = self._flex_row()
        line.addWidget(self.pass_key)
        options = QHBoxLayout()
        options.addWidget(self.pass_hold)
        options.addWidget(apply)
        line.addLayout(options)
        layout.addLayout(line)
        self.pass_status = QLabel(controller.status or '穿透仅本次运行生效，快捷键会保存。')
        self.pass_status.setWordWrap(True)
        layout.addWidget(self.pass_status)

    def _apply_pass_key(self):
        key, hold = self.pass_key.currentData(), self.pass_hold.isChecked()
        if self.pet.passthrough.configure(key,hold):
            self.pet.apply_preferences({'pass_key':key,'pass_hold':hold})

    def _roaming_settings(self, layout):
        section = QLabel('自主漫游')
        section.setStyleSheet('font-size: 17px; font-weight: 600; color: #59429c;')
        layout.addWidget(section)
        row = QHBoxLayout()
        self.roaming_mode = QComboBox()
        self.roaming_mode.setAccessibleName('漫游模式')
        for key, label in [('stay', '乖乖陪伴'), ('free', '自由活动'), ('explore', '探险模式')]:
            self.roaming_mode.addItem(label, key)
        self.roaming_mode.currentIndexChanged.connect(
            lambda _: self.pet.apply_preferences({'roaming_mode': self.roaming_mode.currentData()}))
        row.addWidget(self.roaming_mode, 1)
        self.return_to_placement = QPushButton('回到放置点')
        self.return_to_placement.clicked.connect(lambda: self.pet.return_to_placement())
        row.addWidget(self.return_to_placement)
        layout.addLayout(row)
        self.roaming_hint = QLabel(
            '乖乖陪伴会留在原地。开启自动播放后，自由活动只在当前屏的放置点附近散步，'
            '探险模式还可以走到相邻屏幕。手动挪动后，10 分钟内不会自己走开。')
        self.roaming_hint.setWordWrap(True)
        layout.addWidget(self.roaming_hint)

    def _motion_settings(self, layout):
        section = QLabel('甩动手感')
        section.setStyleSheet('font-size: 17px; font-weight: 600; color: #59429c;')
        layout.addWidget(section)
        for key, label in [('slingshot', '开启弹弓，双击按住后反向拉动，松手发射'),
                           ('sling_guide', '拉弓时显示方向线'),
                           ('impact_reactions', '甩动后回应碰撞和落地')]:
            box = QCheckBox(label)
            self.settings[key] = box
            box.toggled.connect(lambda value, k=key: self.pet.apply_preferences({k: value}))
            layout.addWidget(box)

        layout.addWidget(QLabel('从下一次松手起生效。1.00 倍为常规手感。'))
        row = QHBoxLayout()
        self.motion_presets = {}
        for key, label in [('gentle', '轻柔'), ('normal', '常规'), ('springy', '弹力')]:
            button = QPushButton(label)
            button.setCheckable(True)
            button.clicked.connect(lambda _=False, k=key:
                                   self.pet.apply_preferences({'motion': MOTION_PRESETS[k].copy()}))
            self.motion_presets[key] = button
            row.addWidget(button)
        layout.addLayout(row)

        form = QFormLayout()
        self.motion_fields = {}
        for key, label in [('strength', '力度'), ('gravity', '重力'),
                           ('rebound', '回弹'), ('friction', '地面摩擦')]:
            spin = QDoubleSpinBox()
            spin.setAccessibleName(label)
            spin.setRange(*MOTION_RANGES[key])
            spin.setSingleStep(.05)
            spin.setSuffix(' 倍')
            spin.setKeyboardTracking(False)
            spin.valueChanged.connect(lambda value, k=key:
                                      self.pet.apply_preferences({'motion': {**self.pet.cfg['motion'], k: value}}))
            self.motion_fields[key] = spin
            form.addRow(label, spin)
        layout.addLayout(form)
        self.reset_motion = QPushButton('恢复默认手感和甩动开关')
        self.reset_motion.clicked.connect(lambda: self.pet.apply_preferences({
            'motion': MOTION_PRESETS['normal'].copy(),
            'slingshot': True, 'sling_guide': True, 'impact_reactions': True}))
        layout.addWidget(self.reset_motion)

    def _focus_page(self):
        layout = self._page('专注与待办','focus')
        self.focus_status = QLabel('准备好，开始一段专心的时间。'); self.focus_status.setWordWrap(True)
        self.focus_status.setTextFormat(Qt.PlainText)
        self.clock_label = QLabel('25:00'); self.clock_label.setObjectName('clock'); self.clock_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.focus_status); layout.addWidget(self.clock_label)
        form = QFormLayout()
        self.focus_minutes = QSpinBox(); self.focus_minutes.setRange(1, 180); self.focus_minutes.setSuffix(' 分钟')
        self.break_minutes = QSpinBox(); self.break_minutes.setRange(1, 60); self.break_minutes.setSuffix(' 分钟')
        for label, widget, key in [('专注时长', self.focus_minutes, 'focus_minutes'), ('休息时长', self.break_minutes, 'break_minutes')]:
            widget.setKeyboardTracking(False); form.addRow(label, widget)
            widget.valueChanged.connect(lambda value, k=key: self.pet.apply_preferences({k: value}))
        layout.addLayout(form)
        self.task_choice = QComboBox(); self.task_choice.setAccessibleName('本轮专注关联待办')
        layout.addWidget(QLabel('这轮想做什么？')); layout.addWidget(self.task_choice)
        self.start_focus = QPushButton('开始专注'); self.pause_focus = QPushButton('暂停')
        self.cancel_focus = QPushButton('结束本次'); self.start_break = QPushButton('开始休息')
        self.snooze = QPushButton('5 分钟后再提醒')
        row = QHBoxLayout()
        for button in (self.start_focus, self.pause_focus, self.cancel_focus): row.addWidget(button)
        layout.addLayout(row)
        row = QHBoxLayout(); row.addWidget(self.start_break); row.addWidget(self.snooze); layout.addLayout(row)
        self.start_focus.clicked.connect(lambda: self.pet.start_focus_session('focus', self.task_choice.currentData()))
        self.start_break.clicked.connect(lambda: self.pet.start_focus_session('break'))
        self.pause_focus.clicked.connect(lambda: self.pet.pause_focus_session())
        self.cancel_focus.clicked.connect(lambda: self.pet.cancel_focus_session())
        self.snooze.clicked.connect(lambda: self.pet.snooze_focus_session())
        note = QLabel('专注时暂停自主动作、碎碎念和打字陪伴，手动互动照常。\n隐藏、全屏或睡眠时延后提醒。关闭窗口继续计时；正常退出会保存本轮用时。修改时长对下一段生效。')
        note.setWordWrap(True); layout.addWidget(note)
        layout.addWidget(QLabel('我的待办 · 完成专注后，由你决定是否完成待办'))
        row = QHBoxLayout()
        self.task_input = QLineEdit(); self.task_input.setMaxLength(120)
        self.task_input.setPlaceholderText('写下一件小事（最多 120 字）'); self.task_input.setAccessibleName('新增待办')
        self.add_task = QPushButton('添加')
        row.addWidget(self.task_input, 1); row.addWidget(self.add_task); layout.addLayout(row)
        self.new_deadline = QCheckBox('设置截止时间')
        self.new_due = self._date_editor()
        self.new_due.setEnabled(False)
        self.new_deadline.toggled.connect(self.new_due.setEnabled)
        row = self._flex_row()
        row.addWidget(self.new_deadline)
        row.addWidget(self.new_due)
        layout.addLayout(row)
        self.task_error = QLabel(); self.task_error.setWordWrap(True); layout.addWidget(self.task_error)
        self.task_list = QListWidget(); self.task_list.setAccessibleName('本地待办列表')
        self.task_list.setMinimumHeight(120); layout.addWidget(self.task_list)
        row = QHBoxLayout(); self.toggle_task = QPushButton('完成 / 重新打开'); self.delete_task = QPushButton('删除所选')
        row.addWidget(self.toggle_task); row.addWidget(self.delete_task); layout.addLayout(row)
        self.due_editor = self._date_editor()
        self.set_due = QPushButton('保存截止时间')
        self.clear_due = QPushButton('清除时间')
        self.defer_task = QPushButton('10 分钟后提醒')
        self.disable_due = QPushButton('关闭提醒')
        self.set_due.clicked.connect(lambda: self._edit_due('change'))
        self.clear_due.clicked.connect(lambda: self._edit_due('clear'))
        self.defer_task.clicked.connect(lambda: self._edit_due('snooze'))
        self.disable_due.clicked.connect(lambda: self._edit_due('off'))
        hint = QLabel('选中待办可改期，提前 10 分钟及到期时各提醒一次。')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        for controls in ((self.due_editor,self.set_due),
                         (self.clear_due,self.defer_task,self.disable_due)):
            row = self._flex_row() if self.due_editor in controls else QHBoxLayout()
            for widget in controls:
                row.addWidget(widget)
            layout.addLayout(row)
        self.add_task.clicked.connect(self._add_task); self.task_input.returnPressed.connect(self._add_task)
        self.task_list.currentItemChanged.connect(self._task_buttons)
        self.task_list.currentItemChanged.connect(self._due_selection)
        self.task_notes = QPushButton('查看或新增关联便签')
        self.task_notes.clicked.connect(self._open_linked_notes)
        layout.addWidget(self.task_notes)
        self.toggle_task.clicked.connect(lambda: self._change_task(False))
        self.delete_task.clicked.connect(lambda: self._change_task(True))
        self._task_snapshot = None

    @staticmethod
    def _date_editor():
        editor = QDateTimeEdit(QDateTime.currentDateTime().addSecs(3600))
        editor.setDisplayFormat('yyyy-MM-dd HH:mm')
        editor.setCalendarPopup(True)
        return editor

    def _open_linked_notes(self):
        task = self._selected_task()
        if task:
            self.tabs.setCurrentWidget(self.pages['notes'])
            self.notes.for_task(task['id'])

    def _due_selection(self, item, previous):
        task = self._selected_task()
        date = task and task.get('due_at')
        self.due_editor.setDateTime(QDateTime.fromString(date, Qt.ISODate) if date
                                    else QDateTime.currentDateTime().addSecs(3600))

    def _selected_task(self):
        item = self.task_list.currentItem()
        if item:
            return next((t for t in self.pet.cfg['tasks'] if t['id'] == item.data(Qt.UserRole)), None)

    def _edit_due(self, operation):
        task = self._selected_task()
        if task:
            due = self.due_editor.dateTime().toPython().replace(second=0, microsecond=0)
            self.pet.edit_deadline(task['id'], operation, due)

    def _add_task(self):
        due = self.new_due.dateTime().toPython().replace(second=0,microsecond=0) if self.new_deadline.isChecked() else None
        if self.pet.add_local_task(self.task_input.text(), due):
            self.task_input.clear(); self.task_error.clear()
            self.new_deadline.setChecked(False)
        else:
            self.task_error.setText('请先填写待办内容；最多保存 128 条，可删除已完成的待办后再添加。')
            self.task_input.setFocus()

    def _task_buttons(self, *_):
        item = self.task_list.currentItem()
        enabled = item is not None and item.data(Qt.UserRole) != self.pet.focus_task_id
        self.toggle_task.setEnabled(enabled); self.delete_task.setEnabled(enabled)
        self.task_notes.setEnabled(item is not None)
        task = self._selected_task()
        for control in (self.set_due, self.due_editor):
            control.setEnabled(bool(task and not task['done']))
        for control in (self.clear_due, self.defer_task, self.disable_due):
            control.setEnabled(bool(task and not task['done'] and task.get('due_at')))

    def _change_task(self, delete):
        item = self.task_list.currentItem()
        if item:
            self.pet.change_local_task(item.data(Qt.UserRole), delete=delete)

    def _refresh_tasks(self):
        tasks = self.pet.cfg['tasks']
        if tasks != self._task_snapshot:
            selected = self.task_list.currentItem()
            selected = selected.data(Qt.UserRole) if selected else None
            choice = self.task_choice.currentData()
            self.task_list.clear(); self.task_choice.clear(); self.task_choice.addItem('不关联待办', None)
            for task in tasks:
                seconds = int(task['seconds'])
                item = QListWidgetItem(f"{'已完成' if task['done'] else '待办'} · {task['title']} · {seconds//60}分{seconds%60}秒")
                if task.get('due_at'):
                    info = task['due_at'][:16].replace('T', ' ')
                    if task.get('reminder_stage') == 'off':
                        info += ' · 提醒已关闭'
                    elif task.get('snooze_until'):
                        info += ' · 延后至 ' + task['snooze_until'][11:16]
                    item.setText(item.text() + '\n' + info)
                item.setData(Qt.UserRole, task['id']); item.setToolTip(item.text()); self.task_list.addItem(item)
                if task['id'] == selected:
                    self.task_list.setCurrentItem(item)
                if not task['done']:
                    self.task_choice.addItem(task['title'], task['id'])
            self.task_choice.setCurrentIndex(max(0, self.task_choice.findData(choice)))
            self._task_snapshot = [dict(task) for task in tasks]
        self.task_choice.setEnabled(self.pet.focus.status in ('idle', 'complete'))
        self._task_buttons()

    def refresh(self):
        self._garden_refresh()
        self.records_view.refresh()
        cfg = self.pet.cfg
        if not self.category_weight.hasFocus():
            self._sync_category_weight()
        for key, widget in self.settings.items(): update_control(widget, 'setChecked', bool(cfg[key]))
        selected = self.roaming_mode.findData(cfg.get('roaming_mode', 'stay'))
        update_control(self.sleep_variant,'setCurrentIndex',self.sleep_variant.findData(cfg['sleep_variant']))
        update_control(self.roaming_mode, 'setCurrentIndex', max(0, selected))
        for key, button in self.motion_presets.items():
            update_control(button, 'setChecked', cfg['motion'] == MOTION_PRESETS[key])
        for key, spin in self.motion_fields.items():
            if not spin.hasFocus():
                update_control(spin, 'setValue', cfg['motion'][key])
        for key, widget in [('idle_speed', self.speed), ('auto_play_after', self.gap),
                            ('focus_minutes', self.focus_minutes), ('break_minutes', self.break_minutes)]:
            if not widget.hasFocus(): update_control(widget, 'setValue', cfg[key])
        self.gap.setEnabled(not cfg.get('continuous_play', True))
        pool = self.pet.CONTINUOUS_PLAY_SEQS if cfg.get('continuous_play', True) else self.pet.AUTO_PLAY_SEQS
        self.auto_action.setEnabled(self._selected() in {name for name, _ in pool})
        update_control(self.auto_action, 'setChecked', self.auto_action.isEnabled()
                       and self._selected() not in cfg.get('disabled_auto_actions', []))
        self.save_status.setText(self.pet.storage_status.text())
        session = self.pet.focus
        self._refresh_tasks()
        remaining = math.ceil(session.remaining) if session.status in ('running', 'paused') else (cfg['focus_minutes']*60 if session.status == 'idle' else 0)
        self.clock_label.setText(f'{int(remaining)//60:02d}:{int(remaining)%60:02d}')
        title = '专注' if session.kind == 'focus' else '休息'
        self.focus_status.setText({'idle': '准备好，开始一段专心的时间。', 'running': title+'中，按自己的节奏来。',
                                  'paused': title+'已暂停。', 'complete': title+'结束了。可以休息一下，或开始下一段。'}[session.status])
        if session.status != 'idle' and self.pet.focus_task_title:
            self.focus_status.setText(self.focus_status.text() + '\n本轮待办：' + self.pet.focus_task_title)
        self.start_focus.setEnabled(session.status in ('idle', 'complete'))
        self.pause_focus.setEnabled(session.status in ('running', 'paused'))
        self.pause_focus.setText('继续' if session.status == 'paused' else '暂停')
        self.cancel_focus.setEnabled(session.status != 'idle')
        self.start_break.setEnabled(session.status == 'complete' and session.kind == 'focus')
        self.snooze.setEnabled(session.status == 'complete')

    def _tab_changed(self, index):
        if self.tabs.currentWidget() is not self.pages['chat']:
            self.chat.suspend()
        self._select_action() if index == 0 else self._release_preview()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_timer.start(); self.refresh(); self._tab_changed(self.tabs.currentIndex())

    def hideEvent(self, event):
        self.chat.suspend()
        self.notes.flush()
        self.refresh_timer.stop(); self._release_preview()
        super().hideEvent(event)
