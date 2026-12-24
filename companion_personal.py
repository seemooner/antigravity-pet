"""Local-only names and short-lived reactions. No transcript or provider data."""
from dataclasses import asdict, dataclass
import json
from pathlib import Path
from time import monotonic
import unicodedata

from PySide6.QtCore import QIODevice, QSaveFile, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QVBoxLayout)

from companion_state import STAGES
from star_card_style import PALETTES, card_style


def clean_name(name):
    if not isinstance(name, str) or any(unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") for c in name):
        raise ValueError("称呼不能包含控制字符或换行")
    name = name.strip()
    if len(name) > 12:
        raise ValueError("每个称呼最多 12 个字符")
    return name


@dataclass(frozen=True)
class Names:
    pet: str = ""
    owner: str = ""
    bubbles: bool = False

    def __post_init__(self):
        if type(self.bubbles) is not bool:
            raise ValueError("无效的反馈选项")
        for field in ("pet", "owner"):
            object.__setattr__(self, field, clean_name(getattr(self, field)))


class Personalization:
    def __init__(self, state_path):
        self.path = Path(state_path).with_suffix(".profile.json") if state_path else None
        self.names = Names()
        self.invalid = False
        if self.path:
            try:
                raw = json.loads(self.path.read_text("utf8"))
                self.names = Names(**raw)
            except FileNotFoundError:
                pass
            except (TypeError, ValueError, OSError):
                self.invalid = True

    def save(self, names):
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            data = json.dumps(asdict(names), ensure_ascii=False).encode("utf8")
            out = QSaveFile(str(self.path))
            if not out.open(QIODevice.WriteOnly) or out.write(data) != len(data) or not out.commit():
                raise OSError("无法保存称呼，请检查目录权限")
        self.names = names
        self.invalid = False


LINES = {
    "tap": ("我在呢。", "听见啦，轻一点就好。", "再陪你坐一会儿。"),
    "manual": ("这招练了好久！", "还想看哪个动作？"),
    "peek": ("被你发现了。", "从这里也能看到你。"),
    "quota": ("陪你看看星盘。", "一起看看还剩多少额度。"),
    "chat": ("刚才的话题还想继续吗？", "我在听呢。"),
}


# One pair per interaction, ordered by companionship level.
STAGE_LINES = {
    2: {
        "tap": ("认得你的招呼啦。", "今天也坐这儿吧。"),
        "manual": ("这招你还记得吗？", "换个动作给你看。"),
        "peek": ("老地方，找到我啦。", "我从这边探个头。"),
        "quota": ("又到看星盘的时候啦。", "星盘在这儿，一起看吧。"),
        "chat": ("和你聊天越来越自在了。", "再讲一点给我听吧。"),
    },
    3: {
        "tap": ("一下就懂，你在叫我。", "收到我们的暗号啦。"),
        "manual": ("这次节拍刚刚好。", "再配合你来一遍？"),
        "peek": ("暗号收到，探头！", "猜到你会来找我。"),
        "quota": ("照老规矩，先看星盘。", "一起盘算盘算余量吧。"),
        "chat": ("这话我接得上。", "我也喜欢这样慢慢聊。"),
    },
    4: {
        "tap": ("靠近些，歇一会儿吧。", "轻轻蹭一下你的手。"),
        "manual": ("送你一小段表演。", "希望刚刚那一下逗笑了你。"),
        "peek": ("来看看你，马上就好。", "留了个小角落给你。"),
        "quota": ("慢慢看星盘，我陪着你。", "看完星盘，记得松松肩。"),
        "chat": ("谢谢你愿意跟我说。", "不急，我还在听。"),
    },
    5: {
        "tap": ("陪了这么久，还是喜欢这声招呼。", "老朋友，今天也在呢。"),
        "manual": ("这招就当作我们的保留节目。", "演多少遍都愿意。"),
        "peek": ("桌角的老朋友来啦。", "你一招手，我就冒头。"),
        "quota": ("老朋友，一起翻翻星盘吧。", "看完星盘，照你的节奏来。"),
        "chat": ("聊了这么久，还是想听你说。", "今天的故事也慢慢讲吧。"),
    },
}


TAP_LINES = {
    "ear_twitch": ("耳朵有点痒。", "听见你啦，耳朵都动了。", "这次两只耳朵都听到了。"),
    "tail_glance": ("咦，谁碰了我的尾巴？", "我的尾巴又跑到你手边了。", "尾巴也想跟你打招呼。"),
    "pat": ("谢谢你摸摸头。", "嗯，头发都被揉乱了。", "再摸一下就好。"),
    "happy": ("我在这里。", "今天也一起坐吧。", "见到你就开心。"),
    "shy": ("一下、两下……害羞啦。", "慢一点，我会脸红的。", "好啦，给我一秒躲起来。"),
}


CHAT_LINES = {
    "stretch": ("伸个懒腰，让眼睛也歇一会儿。", "一起放松一下肩膀吧。"),
    "break": ("一起喝一口吧。", "杯子端好啦，你也歇一会儿。"),
    "comfort": ("靠过来一点，我陪你。", "慢慢说，我在听。"),
    "night": ("晚安，今晚做个好梦。", "一起伸个懒腰，休息啦。"),
    "praise": ("耳朵都被你夸红啦。", "这句话我有点想再听一遍。"),
    "cheer": ("给你击个掌！", "这一刻值得庆祝。"),
    "question": ("耳朵竖起来啦。", "我们一起想想。"),
    "hello": ("见到你真好！", "在这儿呢，挥挥手。"),
}


def reaction(names, kind, count, unlocked=(), *, level=1, tap=None, chat=None):
    options = STAGE_LINES.get(level, LINES)[kind]
    if kind == "chat" and chat in CHAT_LINES:
        options = CHAT_LINES[chat]
    if kind == "tap" and tap in TAP_LINES:
        options = TAP_LINES[tap]
        if level >= 3 and count % 2 == 0 and tap != "shy":
            options = STAGE_LINES[level][kind]
    line = "点亮了「" + "」「".join(unlocked) + "」！" if unlocked else options[(count - 1) % len(options)]
    return (names.owner + "，" if names.owner else "") + line


class ReactionBubble(QLabel):
    """Non-activating, click-through label. Never shown during passive idle."""
    def __init__(self, pet):
        super().__init__(pet, Qt.ToolTip | Qt.FramelessWindowHint |
                         Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)
        self.setTextFormat(Qt.PlainText)
        self.setWordWrap(True)
        self.setMaximumWidth(264)
        self.setContentsMargins(15, 10, 15, 10)
        self.surface, self.edge = PALETTES["dark"][1:3]
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)
        self.next_allowed = 0
        self.important = False

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor(self.surface))
        painter.setPen(QPen(QColor(self.edge), 1))
        painter.drawRoundedRect(self.rect().toRectF().adjusted(.5, .5, -.5, -.5), 11, 11)
        painter.end()
        super().paintEvent(event)

    def present(self, text, theme, *, important=False):
        now = monotonic()
        if not important and now < self.next_allowed:
            return
        self.important = important
        pet = self.parentWidget()
        area = pet.screen().availableGeometry()
        rect = pet.frameGeometry()
        _, surface, edge, ink, _, _, gold, _ = PALETTES[theme]
        self.surface, self.edge = surface, gold if important else edge
        self.setStyleSheet(f'color:{ink}; font-family:"Microsoft YaHei UI"; font-size:13px;')
        self.ensurePolished()
        self.setText(text)
        width = min(self.maximumWidth(), self.fontMetrics().horizontalAdvance(text) + 34)
        self.resize(width, self.heightForWidth(width))
        self.update()
        left = rect.center().x() - self.width() // 2
        top = rect.top() - self.height() - 4
        if top < area.top():
            top = rect.bottom() + 4
        self.move(max(area.left(), min(left, area.right() + 1 - self.width())),
                  max(area.top(), min(top, area.bottom() + 1 - self.height())))
        self.show()
        self.timer.start(3200 if important else 2400)
        self.next_allowed = now + 5


class NamesDialog(QDialog):
    def __init__(self, parent, profile, stage_title, theme):
        super().__init__(parent)
        self.profile = profile
        self.setWindowTitle("称呼与反馈")
        self.setFixedWidth(420)
        self.setStyleSheet(card_style(theme))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        title = QLabel("我们怎么称呼彼此？")
        title.setObjectName("cardTitle")
        layout.addWidget(title)
        form = QFormLayout()
        self.pet_name = QLineEdit(profile.names.pet)
        self.owner_name = QLineEdit(profile.names.owner)
        self.pet_name.setPlaceholderText(f"跟随阶段 · {stage_title}")
        self.owner_name.setPlaceholderText("留空时省略称呼")
        for caption, field in (("桌宠的名字", self.pet_name), ("桌宠叫我", self.owner_name)):
            field.setAccessibleName(caption)
            form.addRow(caption, field)
            field.textChanged.connect(self.preview)
        layout.addLayout(form)
        self.sample = QLabel()
        self.sample.setWordWrap(True)
        self.sample.setTextFormat(Qt.PlainText)
        self.stage_title = stage_title
        self.level = next((s.level for s in STAGES if s.title == stage_title), 1)
        layout.addWidget(self.sample)
        self.bubbles = QCheckBox("互动后在桌宠旁短暂显示回应")
        self.bubbles.setChecked(profile.names.bubbles)
        layout.addWidget(self.bubbles)
        hint = QLabel("每项最多 12 个字符。称呼只保存在本机，不会发送给聊天服务。重置陪伴记录会保留这里的设置。")
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setVisible(profile.invalid)
        if profile.invalid:
            self.error.setText("原有称呼文件无法读取，保存将覆盖它。")
        layout.addWidget(self.error)
        footer = QHBoxLayout()
        for label, style, callback in (("恢复默认", "textLink", self.defaults),
                                       ("取消", "ghostButton", self.reject),
                                       ("保存", "primaryButton", self.commit)):
            button = QPushButton(label)
            button.setObjectName(style)
            button.setAutoDefault(False)
            button.clicked.connect(callback)
            footer.addWidget(button)
            if label == "恢复默认":
                footer.addStretch()
            if label == "保存":
                button.setDefault(True)
        layout.addLayout(footer)
        self.preview()

    def defaults(self):
        self.pet_name.clear()
        self.owner_name.clear()
        self.bubbles.setChecked(False)

    def values(self):
        return Names(self.pet_name.text(), self.owner_name.text(), self.bubbles.isChecked())

    def preview(self):
        try:
            names = self.values()
        except ValueError as exc:
            self.sample.setText(str(exc))
            return
        self.sample.setText(f"{names.pet or self.stage_title}　「{reaction(names, 'tap', 1, level=self.level)}」")

    def commit(self):
        try:
            self.profile.save(self.values())
        except (OSError, ValueError) as exc:
            self.error.setText(str(exc) if isinstance(exc, ValueError) else "保存失败，请检查本机目录权限。")
            self.error.show()
            return
        self.accept()
