"""One desktop pet across both entrypoints and all real-desktop diagnostics."""
import weakref
from PySide6.QtCore import QSharedMemory, QTimer, Qt
from PySide6.QtGui import QGuiApplication

# Keep the old mainline key, so existing packaged versions remain compatible.
KEY = 'gugugaga-skel-single-instance-v1'
_guard = None
_already_running = False
_pet = None
last_error = ''


class PetAlreadyRunning(RuntimeError):
    pass


def acquire_process_instance():
    global _guard,last_error,_already_running
    _already_running = False
    if _guard is not None:
        return True
    # Offscreen tests have no desktop windows. Their own shared lock still
    # exercises the same atomic create/cleanup behavior without disturbing users.
    key=_instance_key()
    try:
        guard=QSharedMemory(key)
        if not guard.create(1):
            _already_running = guard.error() == QSharedMemory.SharedMemoryError.AlreadyExists
            last_error=guard.errorString()
            return False
        _guard=guard
        last_error=''
        return True
    except Exception as exc:
        last_error=str(exc)
        return False


def require_new_pet():
    if not acquire_process_instance():
        raise PetAlreadyRunning('桌宠已在运行，或当前无法确认运行状态；本次不启动第二只。')
    app=QGuiApplication.instance()
    if app is not None and app.platformName()=='offscreen':
        return
    current=None if _pet is None else _pet()
    if current is not None and not current.property('single_instance_closed'):
        raise PetAlreadyRunning('当前进程已有桌宠，每次只能运行一只。')


def register_pet(pet):
    global _pet
    _pet=weakref.ref(pet)


def _instance_key():
    app = QGuiApplication.instance()
    return KEY + ('-offscreen' if app and app.platformName() == 'offscreen' else '')


def _recall_key():
    # Keep the ownership lock unchanged. Only a launched pet creates this
    # separate mailbox, so no duplicate can signal a legacy or diagnostic host.
    return _instance_key() + '-recall'


def request_recall():
    """Called only by a user launch refused because an existing pet owns the lock."""
    if _guard is not None or not _already_running:
        return False
    channel = QSharedMemory(_recall_key())
    if not channel.attach():
        return False
    try:
        # One byte, no payload. Concurrent launches coalesce into one request.
        memoryview(channel.data()).cast('B')[0] = 1
        return True
    finally:
        channel.detach()


class _RecallListener(QTimer):
    def __init__(self, pet):
        super().__init__(pet)
        self.channel = QSharedMemory(_recall_key(), self)
        if self.channel.create(1):
            self.timeout.connect(self.check_request)
            QGuiApplication.instance().aboutToQuit.connect(self.close)
            self.start(500)

    def check_request(self):
        if not self.channel.isAttached():
            return
        flag = memoryview(self.channel.data()).cast('B')
        if not flag[0]:
            return
        flag[0] = 0
        pet = self.parent()
        if (pet is None or getattr(pet, '_closing', False)
                or pet.property('single_instance_closed')):
            return
        pet.setAttribute(Qt.WA_ShowWithoutActivating)
        if not pet.isVisible():
            pet.show()
        pet.raise_()

    def close(self):
        self.stop()
        if self.channel.isAttached():
            self.channel.detach()


def start_recall_listener(pet):
    """Opt in only at a real application entrypoint. Lifetime follows the pet."""
    if _guard is not None:
        return _RecallListener(pet)
    return None
