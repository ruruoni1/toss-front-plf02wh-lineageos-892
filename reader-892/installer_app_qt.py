# -*- coding: utf-8 -*-
"""토스프론트 리니지OS 설치 도우미 — Qt(PySide6) UI (목업 디자인)

실행:   python reader-892/installer_app_qt.py
엔진은 installer_engine.py 를 그대로 사용. 창만 Qt로 그린다.
"""
import math, os, sys, queue, threading, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# ── .exe(frozen) 디스패처 ──────────────────────────────────────────────
# exe 안엔 python.exe 가 없어, 엔진이 헬퍼 스크립트를 'exe --run-script <path>' 로 부른다.
# 그 경우 GUI/PySide6 를 띄우지 말고 해당 스크립트만 실행한다. (PySide6 import 보다 먼저)
if len(sys.argv) >= 3 and sys.argv[1] == "--run-script":
    _script = sys.argv[2]
    sys.argv = [_script] + sys.argv[3:]
    sys.path.insert(0, os.path.dirname(_script))
    for _s in (sys.stdout, sys.stderr):   # exe 는 PYTHONUTF8 을 따르지 않으므로 여기서 고정
        if _s is not None:
            _s.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    import runpy
    runpy.run_path(_script, run_name="__main__")
    sys.exit(0)

if len(sys.argv) == 5 and sys.argv[1] == "--apply-update":      # 새 판이 옛 판의 파일을 바꾼다(창 없음)
    import updater
    updater.apply(*sys.argv[2:]); sys.exit(0)

import installer_engine as E
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt, QTimer, Signal

ORDER = [k for k, _ in E.STEPS]

QSS = """
#root { background:#dfe3ea; }
#card { background:#ffffff; border:1px solid #cfd5df; border-radius:14px; }
#tbar { background:#f4f6fa; border-top-left-radius:14px; border-top-right-radius:14px;
        border-bottom:1px solid #e4e8ef; }
#title { color:#3a4453; font-weight:700; font-size:13px; }
#ver { color:#9aa4b0; font-size:11px; }
#sidebar { background:#f7f9fc; border-bottom-left-radius:14px; border-right:1px solid #e4e8ef; }
#statusCard { background:#f6f8fc; border:1px solid #e4e8ef; border-radius:12px; }
#lab { color:#1b2330; font-size:16px; font-weight:800; }
#sub { color:#6b7684; font-size:11px; }
#pill { background:#eceff4; color:#55606d; border-radius:10px; padding:3px 10px;
        font-size:11px; }
QPushButton#action { background:#2f6bff; color:white; font-size:15px; font-weight:700;
        border:0; border-radius:11px; padding:13px 22px; }
QPushButton#action:hover { background:#265ae0; }
QPushButton#action:disabled { background:#c3ccda; color:#eef1f6; }
QPushButton#recover, QPushButton#cancel { border:0; border-radius:8px; padding:8px 14px; font-size:12px; }
QPushButton#recover { background:#eef1f6; color:#44505f; }
QPushButton#cancel { background:#fdecec; color:#b53025; }
QPushButton#cancel:disabled { background:#f2f3f5; color:#b9c0c9; }
#foot { background:#fafbfd; border-bottom-left-radius:14px; border-bottom-right-radius:14px;
        border-top:1px solid #e4e8ef; }
#note { color:#6b7684; font-size:11px; }
QProgressBar { border:0; background:#e9edf3; border-radius:6px; height:12px; }
QProgressBar::chunk { background:#2f6bff; border-radius:6px; }
QPlainTextEdit#log { background:#0f1622; border:0; border-radius:10px; padding:8px;
        font-family:Consolas; font-size:11px; color:#dbe3ef; }
"""

TODO_STYLE = {
    "todo": "background:#ffffff; border:1px dashed #c6d0e0; border-radius:12px; padding:14px 16px; color:#1b2330; font-size:12px;",
    "warn": "background:#fff4e2; border:1px solid #f0c98a; border-radius:12px; padding:14px 16px; color:#8a5a00; font-size:13px; font-weight:600;",
    "ok":   "background:#e8f8ee; border:1px solid #9bdcb3; border-radius:12px; padding:16px; color:#2b6b43; font-size:13px; font-weight:600;",
    "progress": "background:#eef4ff; border:1px solid #bcd3ff; border-radius:12px; padding:14px 16px; color:#1b3a7a; font-size:12px;",
}
TODO_STYLE["choose"] = TODO_STYLE["todo"]
PLAIN = "background:transparent; border:0; padding:0; color:#47525f; font-size:13px;"
LOGCOL = {"t": "#cdd7e6", "g": "#86efac", "y": "#fcd34d"}


ASSETS = os.path.join(E.SCRIPT_DIR, "features")


def picture(name, height):
    p = QtWidgets.QLabel(); p.setStyleSheet("background:transparent;border:0;"); pix = QtGui.QPixmap(os.path.join(ASSETS, name))
    if not pix.isNull(): pix = pix.scaledToHeight(height * 2, Qt.TransformationMode.SmoothTransformation); pix.setDevicePixelRatio(2); p.setPixmap(pix)
    return p


def words(title, note, color="#1b2330", soft="#55606d", size=13):
    v = QtWidgets.QVBoxLayout(); v.setSpacing(1)
    for text, css in ((title, "color:%s;font-size:%dpx;font-weight:700;" % (color, size)), (note, "color:%s;font-size:12px;" % soft)):
        l = QtWidgets.QLabel(text); l.setWordWrap(True); l.setStyleSheet(css + "background:transparent;border:0;"); v.addWidget(l)
    return v


class ScreenNote(QtWidgets.QFrame):
    """켜질 때 어떤 화면이 나오는지 설치 전에 알린다."""
    def __init__(self):
        super().__init__(); self.setObjectName("snote"); self.setStyleSheet("#snote{background:#f7f9fc;border:1px solid #dbe1ea;border-radius:11px;}")
        h = QtWidgets.QHBoxLayout(self); h.setContentsMargins(14, 7, 14, 7); h.setSpacing(13); h.addWidget(picture("splash.png", 48))
        h.addLayout(words("켜질 때 유튜브 고버스TV 화면이 나옵니다", "이 프로그램을 만든 채널입니다. 바꾸고 싶으면 유튜브나 쓰레드(@goverse82)로 문의하세요"), 1)


class Channel(QtWidgets.QFrame):
    """설치가 끝난 화면의 채널 안내."""
    def __init__(self):
        super().__init__(); self.setObjectName("chan"); self.setStyleSheet("#chan{background:#101820;border-radius:12px;}")
        h = QtWidgets.QHBoxLayout(self); h.setContentsMargins(16, 11, 14, 11); h.setSpacing(14); h.addWidget(picture("channel.png", 54))
        h.addLayout(words("이 프로그램은 유튜브 고버스TV가 만들었습니다", "새 기능과 개조 소식, 문의는 채널에서", "#ffffff", "#a9bbc8", 15), 1)
        self.go = QtWidgets.QPushButton("▶  채널 보기"); self.go.setCursor(Qt.CursorShape.PointingHandCursor); self.go.setMinimumHeight(38)
        self.go.setStyleSheet("QPushButton{background:#e60000;color:white;border:0;border-radius:9px;padding:0 16px;font-size:13px;font-weight:700;}QPushButton:hover{background:#c40000;}QPushButton:focus{border:2px solid white;}")
        self.go.clicked.connect(lambda: QtGui.QDesktopServices.openUrl(QtCore.QUrl(E.CHANNEL))); h.addWidget(self.go)


class FeatureList(QtWidgets.QWidget):
    """기능 고르기. 줄 전체를 눌러 켜고 끈다."""
    def __init__(self, have=None):
        """have 를 주면 그 기능만 켜 두고 '들어 있음'이라고 표시한다."""
        super().__init__()
        v = QtWidgets.QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(8)
        self.boxes = {}
        for key, name, note in E.FEATURES:
            b = QtWidgets.QPushButton(); b.setCheckable(True); b.setChecked(have is None or key in have); b.setMinimumHeight(56)
            b.setCursor(Qt.CursorShape.PointingHandCursor); b.setAccessibleName(name); b.setAccessibleDescription(note)
            h = QtWidgets.QHBoxLayout(b); h.setContentsMargins(14, 7, 14, 7); h.setSpacing(13)
            mark = QtWidgets.QLabel(); mark.setFixedSize(22, 22); mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
            text = QtWidgets.QVBoxLayout(); text.setSpacing(0)
            t = QtWidgets.QLabel(name); t.setStyleSheet("color:#1b2330;font-size:13px;font-weight:700;background:transparent;border:0;")
            n = QtWidgets.QLabel(note); n.setStyleSheet("color:#55606d;font-size:12px;background:transparent;border:0;")
            text.addWidget(t); text.addWidget(n); h.addWidget(mark); h.addLayout(text, 1)
            if have and key in have:
                tag = QtWidgets.QLabel("들어 있음"); tag.setStyleSheet("color:#0f7a37;background:#e3f6ea;border:0;border-radius:6px;padding:3px 8px;font-size:12px;font-weight:700;")
                tag.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents); h.addWidget(tag, 0, Qt.AlignmentFlag.AlignVCenter)
            for w in (mark, t, n): w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            b.toggled.connect(lambda on, b=b, m=mark: self._paint(b, m, on)); self._paint(b, mark, b.isChecked())
            v.addWidget(b); self.boxes[key] = b

    @staticmethod
    def _paint(b, mark, on):
        b.setStyleSheet("QPushButton{background:%s;border:1px solid %s;border-radius:11px;}QPushButton:focus{border:2px solid #2f6bff;}"
                        % (("#f3f7ff", "#2f6bff") if on else ("#ffffff", "#dbe1ea")))
        mark.setText("✓" if on else "")
        mark.setStyleSheet("font-family:'Segoe UI Symbol';border-radius:6px;font-size:14px;font-weight:700;color:white;" +
                           ("background:#2f6bff;border:0;" if on else "background:white;border:2px solid #aab4c2;"))

    def chosen(self):
        return tuple(k for k, b in self.boxes.items() if b.isChecked())


class Moving(QtWidgets.QWidget):
    """보이는 동안에만 스스로 움직이는 위젯. 화면이 멈춘 것처럼 보이지 않게 한다."""
    def __init__(self):
        super().__init__(); self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.t = QTimer(self); self.t.setInterval(33); self.t.timeout.connect(self.update); self.clock = QtCore.QElapsedTimer(); self.clock.start()

    def showEvent(self, e): self.t.start(); super().showEvent(e)
    def hideEvent(self, e): self.t.stop(); super().hideEvent(e)
    def phase(self, ms): return self.clock.elapsed() % ms / ms

    def painter(self):
        p = QtGui.QPainter(self); p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing); p.setPen(Qt.PenStyle.NoPen); return p


class Spinner(Moving):
    """프로그램이 일하는 중이면 도는 고리, 사용자를 기다리는 중이면 숨 쉬듯 커졌다 작아지는 주황 점."""
    def __init__(self, size=22):
        super().__init__(); self.setFixedSize(size, size); self.wait = False

    def paintEvent(self, e):
        p, w = self.painter(), self.width()
        if self.wait:
            k = 0.5 - 0.5 * math.cos(2 * math.pi * self.phase(1500)); c = QtCore.QPointF(w / 2, w / 2)
            p.setBrush(QtGui.QColor(217, 130, 43, int(110 * (1 - k)))); p.drawEllipse(c, w * (.25 + .24 * k), w * (.25 + .24 * k))
            p.setBrush(QtGui.QColor("#c2610c")); p.drawEllipse(c, w * .22, w * .22); return
        t = max(2.5, w / 8); box = QtCore.QRectF(t / 2 + .5, t / 2 + .5, w - t - 1, w - t - 1); p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QtGui.QPen(QtGui.QColor("#d3e0fb"), t)); p.drawEllipse(box)
        p.setPen(QtGui.QPen(QtGui.QColor("#2f6bff"), t, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)); p.drawArc(box, int(-self.phase(900) * 360 * 16), 100 * 16)


class Bar(Moving):
    """진행률을 알면 그만큼 차고 그 위로 빛이 지나간다. 모르면 막대가 좌우로 지나간다."""
    def __init__(self, height=8):
        super().__init__(); self.h = height; self.setFixedHeight(height + 5); self.pct = None; self.run = True

    def paintEvent(self, e):
        p, w, h = self.painter(), self.width(), self.h; p.translate(0, 5); shape = QtGui.QPainterPath(); shape.addRoundedRect(QtCore.QRectF(0, 0, w, h), h / 2, h / 2)
        p.setClipPath(shape); p.fillRect(QtCore.QRectF(0, 0, w, h), QtGui.QColor("#dfe5ee"))
        if self.pct is None:
            size = w * .3; p.setBrush(QtGui.QColor("#2f6bff")); p.drawRoundedRect(QtCore.QRectF(-size + (w + size) * self.phase(1600), 0, size, h), h / 2, h / 2); return
        full = w * min(100, self.pct) / 100
        if full <= 0: return
        p.setBrush(QtGui.QColor("#2f6bff")); p.drawRoundedRect(QtCore.QRectF(0, 0, max(full, h), h), h / 2, h / 2)
        if not self.run: return      # 잠시 멈춘 것은 움직이지 않는다
        x = -60 + (full + 60) * self.phase(1800); g = QtGui.QLinearGradient(x, 0, x + 60, 0)
        for at, a in ((0, 0), (.5, 120), (1, 0)): g.setColorAt(at, QtGui.QColor(255, 255, 255, a))
        p.setClipRect(QtCore.QRectF(0, 0, full, h), Qt.ClipOperation.IntersectClip); p.fillRect(QtCore.QRectF(x, 0, 60, h), g)


CARD = {"": ("#ffffff", "#dbe1ea", "#e9edf3", "#4a5563", "#55606d"), "ok": ("#ffffff", "#dbe1ea", "#138a3f", "#ffffff", "#0f7a37"),
        "now": ("#f3f7ff", "#2f6bff", "#2f6bff", "#ffffff", "#1f4fd0"), "bad": ("#fff8ef", "#d9822b", "#c2610c", "#ffffff", "#a04d05")}


class Card(QtWidgets.QFrame):
    """준비물·진행 상황 한 줄: 동그라미 표시, 제목, 설명, 오른쪽 상태, 진행 막대."""
    def __init__(self, data):
        super().__init__(); self.setObjectName("item")
        g = QtWidgets.QGridLayout(self); g.setContentsMargins(13, 9, 14, 9); g.setHorizontalSpacing(12); g.setVerticalSpacing(1); g.setColumnStretch(1, 1)
        self.mark, self.t, self.n, self.s = (QtWidgets.QLabel() for _ in range(4))
        self.mark.setFixedSize(26, 26); self.mark.setAlignment(Qt.AlignmentFlag.AlignCenter); self.n.setWordWrap(True)
        self.bar, self.spin = Bar(), Spinner(26)
        g.addWidget(self.mark, 0, 0, 2, 1); g.addWidget(self.spin, 0, 0, 2, 1); g.addWidget(self.t, 0, 1); g.addWidget(self.s, 0, 2); g.addWidget(self.n, 1, 1, 1, 2); g.setRowMinimumHeight(2, 0); g.addWidget(self.bar, 2, 1, 1, 2)
        self.set(data)

    def set(self, data):
        state, mark, title, note, right, pct = data; bg, line, mb, mf, sf = CARD[state]
        self.setStyleSheet("#item{background:%s;border:1px solid %s;border-radius:11px;}" % (bg, line))
        self.mark.setText(mark); self.mark.setStyleSheet("background:%s;color:%s;border-radius:13px;font-size:13px;font-weight:700;%s" % (mb, mf, "font-family:'Segoe UI Symbol';" if mark == "✓" else ""))
        self.t.setText(title); self.t.setStyleSheet("color:#1b2330;font-size:13px;font-weight:700;background:transparent;")
        self.n.setText(note); self.n.setStyleSheet("color:#47525f;font-size:12px;background:transparent;")
        self.s.setText(right); self.s.setStyleSheet("color:%s;font-size:12px;font-weight:700;background:transparent;" % sf)
        work = state == "now" and right != "기다림"      # 사용자를 기다릴 때는 돌리지 않는다
        self.spin.setVisible(work); self.mark.setVisible(not work)
        self.bar.pct, self.bar.run = pct, work; self.bar.setVisible(work or pct is not None)


class Rows(QtWidgets.QWidget):
    """카드나 할 일 목록. 개수가 바뀔 때만 다시 만들고, 숫자만 바뀌면 그 자리에서 고친다."""
    def __init__(self):
        super().__init__(); self.v = QtWidgets.QVBoxLayout(self); self.v.setContentsMargins(0, 0, 0, 0); self.v.setSpacing(8); self.w, self.old = [], None

    def _clear(self):
        for w in self.w: self.v.removeWidget(w); w.setParent(None); w.deleteLater()
        self.w = []

    def cards(self, data):
        data = data or []
        if data != self.old:
            if len(data) != len(self.w):
                self._clear()
                for d in data: c = Card(d); self.v.addWidget(c); self.w.append(c)
            else:
                for c, d in zip(self.w, data): c.set(d)
            self.old = data
        self.setVisible(bool(data))

    def steps(self, data):
        data = data or []
        if data != self.old:
            self._clear()
            for i, text in enumerate(data):
                f = QtWidgets.QFrame(); f.setObjectName("item"); f.setStyleSheet("#item{background:white;border:1px solid #e1e6ee;border-radius:10px;}")
                h = QtWidgets.QHBoxLayout(f); h.setContentsMargins(12, 8, 12, 8); h.setSpacing(12)
                b = QtWidgets.QLabel(str(i + 1)); b.setFixedSize(26, 26); b.setAlignment(Qt.AlignmentFlag.AlignCenter)
                b.setStyleSheet("background:#1b2330;color:white;border-radius:13px;font-size:13px;font-weight:700;")
                t = QtWidgets.QLabel(text); t.setWordWrap(True); t.setTextFormat(Qt.TextFormat.RichText); t.setStyleSheet("color:#1b2330;font-size:13px;background:transparent;")
                h.addWidget(b); h.addWidget(t, 1); self.v.addWidget(f); self.w.append(f)
            self.old = data
        self.setVisible(bool(data))


class Installer(QtWidgets.QWidget):
    sig_ask_features = Signal(object)
    sig_pick_features = Signal(object)
    sig_ask_flash = Signal()
    sig_ask_restore = Signal()
    sig_log_done = Signal(bool, str)

    def __init__(self):
        super().__init__()
        self.setObjectName("root")
        self.setWindowTitle("토스프론트 리니지OS 설치 도우미 · PLF02WH(892)")
        self.resize(860, 700); self.setMinimumSize(780, 620)
        self.logq = queue.Queue()
        self.ctrl = E.Controller(lambda tag, text: self.logq.put((tag, text)))
        self._mode = "___"
        self._action = None; self._big = False
        self.sig_ask_flash.connect(self.on_ask_flash)
        self.sig_ask_features.connect(self.on_ask_features)
        self.sig_pick_features.connect(self.on_pick_features)
        self.sig_ask_restore.connect(self.on_ask_restore)
        self.sig_log_done.connect(self._sendlog_done)
        f = self.ctrl.flags; f["prep_ok"] = False
        E.image_ready(); self.ctrl.fetch.look(E.have_tools(), not E.CFG["install_out"])
        self._build()
        self.setStyleSheet(QSS)

        # 로그 초기 안내
        self._log_line("t", "설치 도우미 시작 · 준비물 점검 중…")
        for ok, m in E.prereq_check():
            self._log_line("g" if ok else "t", ("[있음] " if ok else "[준비 전] ") + m)
        self._log_line("t", "기기를 USB로 연결하세요.")

        self._start_update()
        threading.Thread(target=self._poller, daemon=True).start()
        self.timer = QTimer(self); self.timer.timeout.connect(self._pump); self.timer.start(200)

    # ---------- UI 구성 ----------
    def _build(self):
        outer = QtWidgets.QVBoxLayout(self); outer.setContentsMargins(14, 14, 14, 14)
        card = QtWidgets.QFrame(); card.setObjectName("card")
        outer.addWidget(card)
        cv = QtWidgets.QVBoxLayout(card); cv.setContentsMargins(0, 0, 0, 0); cv.setSpacing(0)

        # 타이틀바
        tbar = QtWidgets.QFrame(); tbar.setObjectName("tbar"); tbar.setFixedHeight(42)
        tb = QtWidgets.QHBoxLayout(tbar); tb.setContentsMargins(14, 0, 12, 0)
        dots = QtWidgets.QLabel("● ● ●"); dots.setStyleSheet("color:#cdd2da; font-size:11px;")
        tb.addWidget(dots)
        tb.addSpacing(6)
        tb.addWidget(QtWidgets.QLabel("토스프론트 리니지OS 설치 도우미  ·  PLF02WH(892)", objectName="title"))
        tb.addStretch(1)
        self.pill = QtWidgets.QLabel("—", objectName="pill"); self.pill.setFixedHeight(24); tb.addWidget(self.pill); tb.addSpacing(6)
        self.ver = QtWidgets.QLabel(E.VERSION, objectName="ver"); self.ver.installEventFilter(self); self._taps = []; tb.addWidget(self.ver)
        cv.addWidget(tbar)

        # 본문
        body = QtWidgets.QHBoxLayout(); body.setContentsMargins(0, 0, 0, 0); body.setSpacing(0)
        cv.addLayout(body, 1)

        # 사이드바(단계)
        sidebar = QtWidgets.QFrame(); sidebar.setObjectName("sidebar"); sidebar.setFixedWidth(176)
        sv = QtWidgets.QVBoxLayout(sidebar); sv.setContentsMargins(12, 16, 12, 16); sv.setSpacing(4)
        self.steps = {}
        for i, (k, name) in enumerate(E.STEPS):
            row = QtWidgets.QFrame(); rl = QtWidgets.QHBoxLayout(row)
            rl.setContentsMargins(8, 7, 8, 7); rl.setSpacing(9)
            badge = QtWidgets.QLabel(str(i + 1)); badge.setFixedSize(24, 24)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            nm = QtWidgets.QLabel(name)
            rl.addWidget(badge); rl.addWidget(nm); rl.addStretch(1)
            sv.addWidget(row)
            self.steps[k] = (row, badge, nm)
        sv.addStretch(1)
        body.addWidget(sidebar)

        # 메인
        main = QtWidgets.QFrame(); main.setStyleSheet("background:#ffffff; border-bottom-right-radius:14px;")
        mv = QtWidgets.QVBoxLayout(main); mv.setContentsMargins(22, 18, 22, 16); mv.setSpacing(12)
        body.addWidget(main, 1)

        # 제목 + 설명
        self.lab = QtWidgets.QLabel("", objectName="lab"); self.lab.setWordWrap(True); self.lab.setStyleSheet("color:#1b2330;font-size:19px;font-weight:800;background:transparent;")
        self.sub = QtWidgets.QLabel("", objectName="sub"); self.sub.setStyleSheet("color:#55606d;font-size:12px;background:transparent;")
        mv.addWidget(self.lab); mv.addWidget(self.sub)
        self.todo = QtWidgets.QLabel(""); self.todo.setWordWrap(True); self.todo.setTextFormat(Qt.TextFormat.RichText); mv.addWidget(self.todo)
        self.guide = QtWidgets.QLabel(); self.guide.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.guide.setStyleSheet("background:transparent;border:0;"); self.guide.setVisible(False); mv.addWidget(self.guide)
        self.cards, self.how = Rows(), Rows(); mv.addWidget(self.cards); mv.addWidget(self.how)
        self.noteBox = QtWidgets.QLabel(""); self.noteBox.setWordWrap(True); self.noteBox.setTextFormat(Qt.TextFormat.RichText)
        self.noteBox.setStyleSheet("background:#f6f8fc;border-radius:10px;padding:9px 13px;color:#47525f;font-size:12px;"); mv.addWidget(self.noteBox)
        self.terms = QtWidgets.QWidget(); th = QtWidgets.QHBoxLayout(self.terms); th.setContentsMargins(0, 0, 0, 0); th.setSpacing(7)
        self.agree = QtWidgets.QPushButton("☐  읽었고 동의합니다:"); self.agree.setCheckable(True); self.agree.setCursor(Qt.CursorShape.PointingHandCursor)
        self.agree.setStyleSheet("QPushButton{color:#1b2330;font-size:14px;background:transparent;border:0;padding:4px 2px;font-family:'Malgun Gothic','Segoe UI Symbol';}QPushButton:checked{color:#1f4fd0;font-weight:700;}QPushButton:focus{border-bottom:2px solid #2f6bff;}")
        self.agree.toggled.connect(lambda on: (self.agree.setText(("☑" if on else "☐") + "  읽었고 동의합니다:"), self._mode != "___" and self.refresh(self._mode)))
        link = QtWidgets.QLabel('<a href="%s" style="color:#1f4fd0">구글 도구 사용 약관</a>' % E.fetch.TERMS); link.setOpenExternalLinks(True); link.setStyleSheet("font-size:13px;background:transparent;")
        th.addWidget(self.agree); th.addWidget(link); th.addStretch(1); mv.addWidget(self.terms)

        # 액션 버튼 (위젯에 직접 스타일 — 전역 QSS가 버튼엔 안 먹는 환경 대비)
        self.action = QtWidgets.QPushButton("")
        self.action.setCursor(Qt.CursorShape.PointingHandCursor)
        self.action.setMinimumHeight(48)
        self.action.setStyleSheet(
            "QPushButton{background:#2f6bff;color:white;font-size:15px;font-weight:700;"
            "border:0;border-radius:11px;padding:0 24px;}"
            "QPushButton:hover{background:#265ae0;}"
            "QPushButton:disabled{background:#dbe1ea;color:#55606d;}")
        self.action.clicked.connect(self.on_action)
        self.second = QtWidgets.QPushButton("")
        self.second.setCursor(Qt.CursorShape.PointingHandCursor); self.second.setMinimumHeight(48)
        self.second.setStyleSheet("QPushButton{background:#eef1f6;color:#33404f;font-size:14px;border:0;border-radius:11px;padding:0 20px;}"
                                  "QPushButton:hover{background:#e3e8f0;}")
        self.second.clicked.connect(lambda: self.do(self._second))
        self._second = None
        self.feats = FeatureList(); mv.addWidget(self.feats); self.snote = ScreenNote(); mv.addWidget(self.snote)
        ar = QtWidgets.QHBoxLayout(); ar.setSpacing(10)
        ar.addWidget(self.action); ar.addWidget(self.second); ar.addStretch(1)
        mv.addLayout(ar)

        self.channel = Channel(); mv.addWidget(self.channel)

        # 진행바
        self.bar = Bar(12); self.bar.setVisible(False); mv.addWidget(self.bar)
        self.live = QtWidgets.QFrame(); self.live.setObjectName("live"); lh = QtWidgets.QHBoxLayout(self.live); lh.setContentsMargins(14, 11, 14, 11); lh.setSpacing(11)
        self.spin = Spinner(); self.liveText = QtWidgets.QLabel(""); lh.addWidget(self.spin); lh.addWidget(self.liveText, 1); self.live.setVisible(False); mv.addWidget(self.live)

        # 로그 (배경은 팔레트로 확실히 어둡게 + 직접 스타일)
        self.log = QtWidgets.QPlainTextEdit(); self.log.setReadOnly(True)
        self.log.setMinimumHeight(60)
        self.log.setFont(QtGui.QFont("Consolas", 11))
        self.log.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        pal = self.log.palette()
        pal.setColor(QtGui.QPalette.ColorRole.Base, QtGui.QColor("#0f1622"))
        pal.setColor(QtGui.QPalette.ColorRole.Text, QtGui.QColor("#dbe3ef"))
        self.log.setPalette(pal)
        self.log.setStyleSheet("QPlainTextEdit{background-color:#0f1622;color:#dbe3ef;"
                               "border:0;border-radius:10px;padding:8px;}")
        mv.addWidget(self.log, 1); self.log.setVisible(False)
        self.fill = QtWidgets.QWidget(); mv.addWidget(self.fill, 1)

        # 푸터
        foot = QtWidgets.QFrame(); foot.setObjectName("foot"); foot.setFixedHeight(48)
        fl = QtWidgets.QHBoxLayout(foot); fl.setContentsMargins(14, 0, 12, 0); fl.setSpacing(6)
        self.recover = QtWidgets.QPushButton("🆘 비상 복구")
        self.recover.setCursor(Qt.CursorShape.PointingHandCursor)
        self.recover.setStyleSheet("QPushButton{background:#eef1f6;color:#44505f;border:0;"
                                   "border-radius:8px;padding:8px 14px;font-size:12px;}"
                                   "QPushButton:hover{background:#e3e8f0;}")
        self.recover.clicked.connect(self.on_recover)
        self.cancel = QtWidgets.QPushButton("취소"); self.cancel.setEnabled(False)
        self.cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel.setStyleSheet("QPushButton{background:#fdecec;color:#b53025;border:0;"
                                  "border-radius:8px;padding:8px 14px;font-size:12px;}"
                                  "QPushButton:hover{background:#fbdede;}"
                                  "QPushButton:disabled{background:#f2f3f5;color:#b9c0c9;}")
        self.cancel.clicked.connect(self.on_cancel)
        self.change = QtWidgets.QPushButton("기능 넣기·빼기")
        self.change.setCursor(Qt.CursorShape.PointingHandCursor); self.change.setStyleSheet(self.recover.styleSheet())
        self.change.setToolTip("이미 리니지OS를 설치한 단말기에 기능만 넣거나 뺍니다")
        self.change.clicked.connect(self.on_change)
        self.showlog = QtWidgets.QPushButton("자세한 기록"); self.showlog.setCheckable(True); self.showlog.setCursor(Qt.CursorShape.PointingHandCursor); self.showlog.setStyleSheet(self.recover.styleSheet())
        self.showlog.toggled.connect(lambda on: (self.log.setVisible(on), self.fill.setVisible(not on), self.showlog.setText("기록 닫기" if on else "자세한 기록")))
        self.sendlog = QtWidgets.QPushButton("📄 로그 보내기"); self.sendlog.setCursor(Qt.CursorShape.PointingHandCursor); self.sendlog.setStyleSheet(self.recover.styleSheet())
        self.sendlog.setToolTip("지금 상태를 만든 사람에게 보내 분석을 받습니다. 일련번호 같은 고유 번호는 가려서 보냅니다")
        self.sendlog.clicked.connect(self.on_sendlog)
        fl.addWidget(self.recover); fl.addWidget(self.change); fl.addWidget(self.cancel); fl.addWidget(self.showlog); fl.addWidget(self.sendlog); fl.addStretch(1)
        self.foot = QtWidgets.QLabel("", objectName="note"); self.foot.setStyleSheet("color:#55606d;font-size:12px;"); fl.addWidget(self.foot)
        cv.addWidget(foot)

    # ---------- 로그 ----------
    def _log_line(self, tag, text):
        text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        self.log.appendHtml('<span style="color:%s">%s</span>' % (LOGCOL.get(tag, "#cdd7e6"), text))

    # ---------- 백그라운드 ----------
    def _poller(self):
        while True:
            f = self.ctrl.flags
            if not (f["flashing"] or f["restoring"] or f["backing"] or f["featuring"] or f["preparing"]):   # 전송 중에는 USB를 건드리지 않는다
                self._mode = E.mode_key()[0]
                self.ctrl.seen(self._mode)
            elif f["preparing"]:      # USB 를 열지 않고 윈도우 장치 목록만 본다(연결 표시가 옛 값으로 남지 않게)
                self._mode = next((m for m in E.usb_driver.present() if m in (E.ANDROID, E.BOOTED, E.FASTBOOT, E.LOADER)), None)
            time.sleep(0.4)

    def _pump(self):
        while not self.logq.empty():
            tag, text = self.logq.get()
            self._log_line(tag, text)
        up = self.ctrl.flags["update"]
        if up and up.state == "ready":
            if self.ctrl.hold(): up.state = ""; self._closing = True; up.launch(); QtWidgets.QApplication.quit(); return
            up.skip()
        if self._mode != "___":
            self.refresh(self._mode)

    def _start_update(self):
        """시작할 때 새 판이 있으면 저절로 바꾼다. 방금 바꿨거나 바꾸지 못했으면 되풀이하지 않는다."""
        if not E.FROZEN: return
        if len(sys.argv) == 3 and sys.argv[1] in ("--updated", "--update-failed"):
            threading.Thread(target=E.updater.cleanup, args=(E.BASE,), daemon=True).start()
            if sys.argv[1] == "--updated": self._log_line("g", "새 판 %s 로 바꿨습니다" % E.VERSION)
            else: self._warn("새 판으로 바꾸지 못해 지금 판(%s)을 그대로 씁니다. 다음에 켤 때 다시 해 봅니다" % E.VERSION)
            return
        up = self.ctrl.flags["update"] = E.updater.Updater(E.BASE, E.VERSION, lambda t, m: self.logq.put((t, m)), self.ctrl.free); up.start()

    # ---------- 갱신 ----------
    def refresh(self, mode):
        d = E.derive(mode, self.ctrl.flags)
        self.lab.setText(d["lab"]); self.sub.setText(d["sub"]); self.sub.setVisible(bool(d["sub"])); self.pill.setText("연결됨 · " + d["pill"] if mode else "연결 안 됨")
        big = bool(d.get("alert"))      # 사용자가 손을 써야 하는 화면은 제목을 크고 진하게
        self.lab.setStyleSheet("color:white;background:#b4530a;border-radius:12px;padding:16px 18px;font-size:23px;font-weight:800;" if big else "color:#1b2330;font-size:19px;font-weight:800;background:transparent;")
        if big and not self._big: self._call_user()
        self._big = big
        self.todo.setText(d["todo"]); self.todo.setStyleSheet(TODO_STYLE[d["kind"]] if d["kind"] in ("warn", "ok") else PLAIN)
        self.cards.cards(d.get("cards")); self.how.steps(d.get("how"))
        img = d.get("image"); self._set_guide(img)
        self.noteBox.setText(d.get("note") or ""); self.noteBox.setVisible(bool(d.get("note"))); self.terms.setVisible(bool(d.get("terms")))
        ci = ORDER.index(d["step"])
        for idx, k in enumerate(ORDER):
            row, badge, nm = self.steps[k]
            if idx == ci:
                row.setStyleSheet("background:#e9f0ff; border-radius:9px;")
                badge.setStyleSheet("background:#2f6bff; color:white; border-radius:12px; font-weight:700;")
                nm.setStyleSheet("color:#1b2330; font-weight:700;")
            elif idx < ci:
                row.setStyleSheet("background:transparent;")
                badge.setStyleSheet("background:#17a34a; color:white; border-radius:12px; font-weight:700;")
                nm.setStyleSheet("color:#5a6674;")
            else:
                row.setStyleSheet("background:transparent;")
                badge.setStyleSheet("background:#dde3ec; color:#67727f; border-radius:12px; font-weight:700;")
                nm.setStyleSheet("color:#5a6674;")
        act = E.activity(self.ctrl.flags, d)
        self.live.setVisible(bool(act)); self.action.setVisible(not act)      # 누를 수 없는 회색 단추 대신 움직이는 줄을 보여 준다
        if act:
            self.spin.wait = act[0]; self.liveText.setText(act[1])
            self.live.setStyleSheet("#live{background:%s;border-radius:11px;}" % ("#fff4e6" if act[0] else "#eef4ff"))
            self.liveText.setStyleSheet("color:%s;font-size:14px;font-weight:700;background:transparent;" % ("#8a4506" if act[0] else "#1b3a7a"))
        self.bar.pct = self.ctrl.flags["pct"]; self.bar.setVisible(d["kind"] == "progress" and not d.get("cards"))
        busy = self.ctrl.flags["busy"]
        choose = d["kind"] == "choose"
        self.feats.setVisible(choose); self.snote.setVisible(choose and self.ctrl.screen() == "goverse"); self.channel.setVisible(d["step"] == "firstboot" and d["kind"] == "ok")
        self._second = d["btn2"][1] if d.get("btn2") and not busy else None
        self.second.setVisible(bool(self._second)); self.second.setText(d["btn2"][0] if self._second else "")
        if d["btn"]:
            txt, act, en = d["btn"]; agreed = not d.get("terms") or self.agree.isChecked()
            self.action.setText(txt if agreed else "약관에 동의하면 받을 수 있어요"); self.action.setEnabled(bool(en and agreed and not busy)); self._action = act
        else:
            self.action.setText(d.get("wait") or ("자동 진행 중…" if busy else "대기 중"))
            self.action.setEnabled(False); self._action = None
        writing = any(self.ctrl.flags[k] for k in ("flashing", "restoring", "featuring", "rebooting"))
        self.foot.setText("전원과 USB를 빼지 마세요" if writing or (d["step"] == "firstboot" and d["kind"] != "ok") else "순정 백업을 꼭 보관하세요" if d["step"] == "firstboot" else "설치 버튼을 누르기 전까지 단말기 내용은 그대로입니다" if d["step"] != "install" else "순정 백업을 꼭 보관하세요")
        # 취소 버튼
        if busy:
            self.cancel.setText("■ 기록 중단" if self.ctrl.flags["flashing"] or self.ctrl.flags["restoring"] or self.ctrl.flags["featuring"] else "■ 중단"); self.cancel.setEnabled(not self.ctrl.flags["rebooting"])
        elif mode in (E.FASTBOOT, E.LOADER):
            self.cancel.setText("↩ 정상으로 되돌리기"); self.cancel.setEnabled(True)
        else:
            self.cancel.setText("취소"); self.cancel.setEnabled(False)

    def _call_user(self):
        """다른 창을 보고 있어도 알 수 있게 소리를 내고, 작업 표시줄을 깜빡이고, 창을 앞으로 꺼낸다."""
        QtWidgets.QApplication.beep(); QtWidgets.QApplication.alert(self, 0)
        if self.isMinimized(): self.showNormal()
        self.raise_(); self.activateWindow()

    def _set_guide(self, img):
        """안내 그림(도식)을 보여 준다. 같은 그림이면 다시 그리지 않는다."""
        if getattr(self, "_guide_now", "___") == img: return
        self._guide_now = img
        if img:
            pm = QtGui.QPixmap(os.path.join(ASSETS, img))
            if not pm.isNull():
                pm = pm.scaledToWidth(960, Qt.TransformationMode.SmoothTransformation); pm.setDevicePixelRatio(2); self.guide.setPixmap(pm)
            self.guide.setVisible(not pm.isNull())
        else:
            self.guide.setVisible(False)

    def eventFilter(self, obj, ev):
        if obj is self.ver and ev.type() in (QtCore.QEvent.Type.MouseButtonPress, QtCore.QEvent.Type.MouseButtonDblClick):
            now = time.monotonic(); self._taps = [t for t in self._taps if now - t < 3] + [now]
            if len(self._taps) >= 5: self._taps = []; QTimer.singleShot(0, self.on_screen)
        return super().eventFilter(obj, ev)

    def screen_dialog(self):
        """켜질 때 나오는 화면 고르기."""
        dlg = QtWidgets.QDialog(self); dlg.setWindowTitle("켜질 때 나오는 화면"); dlg.setStyleSheet("QDialog{background:white;}"); v = QtWidgets.QVBoxLayout(dlg); v.setContentsMargins(22, 20, 22, 18); v.setSpacing(14)
        v.addLayout(words("켜질 때 나오는 화면", "어느 쪽을 골라도 단말기 기능은 같습니다. 고른 화면은 설치할 때나 '기능 넣기·빼기'를 할 때 들어갑니다.", size=17))
        row = QtWidgets.QHBoxLayout(); row.setSpacing(12); v.addLayout(row); dlg.pick = {}; group = QtWidgets.QButtonGroup(dlg)
        for key, note in (("goverse", "기본으로 들어갑니다"), ("original", "토스 로고가 나온 뒤\n리니지OS 화면이 나옵니다")):
            b = QtWidgets.QPushButton(); b.setCheckable(True); b.setMinimumSize(225, 300); b.setCursor(Qt.CursorShape.PointingHandCursor); b.setAccessibleName(E.SCREENS[key]); group.addButton(b); dlg.pick[key] = b
            b.setStyleSheet("QPushButton{background:white;border:2px solid #dbe1ea;border-radius:13px;}QPushButton:checked{background:#f3f7ff;border-color:#2f6bff;}QPushButton:focus{border-color:#1f4fd0;}")
            bv = QtWidgets.QVBoxLayout(b); bv.setContentsMargins(12, 14, 12, 12); p = picture("splash.png", 190) if key == "goverse" else QtWidgets.QLabel("토스 로고")
            if key == "original": p.setFixedSize(119, 190); p.setStyleSheet("background:white;border:1px solid #cfd6e0;border-radius:6px;color:#6b7684;font-size:15px;font-weight:700;")
            p.setAlignment(Qt.AlignmentFlag.AlignCenter); bv.addWidget(p, 0, Qt.AlignmentFlag.AlignHCenter); t = QtWidgets.QLabel(E.SCREENS[key] + "\n" + note); t.setAlignment(Qt.AlignmentFlag.AlignCenter); t.setStyleSheet("color:#1b2330;font-size:12px;background:transparent;border:0;"); bv.addWidget(t)
            for w in (p, t): w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            row.addWidget(b)
        dlg.pick[self.ctrl.screen()].setChecked(True)
        box = QtWidgets.QDialogButtonBox(); box.addButton("이걸로 하기", QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole); box.addButton("취소", QtWidgets.QDialogButtonBox.ButtonRole.RejectRole)
        box.accepted.connect(dlg.accept); box.rejected.connect(dlg.reject); v.addWidget(box); return dlg

    def on_screen(self):
        if self.ctrl.flags["busy"]: self._warn("작업이 끝난 뒤에 바꿀 수 있습니다"); return
        dlg = self.screen_dialog()
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted: return
        self.ctrl.flags["screen"] = next(k for k, b in dlg.pick.items() if b.isChecked()); self._log_line("g", "켜질 때 나오는 화면: %s — 설치할 때나 '기능 넣기·빼기'를 할 때 들어갑니다" % E.SCREENS[self.ctrl.flags["screen"]])

    # ---------- 동작 ----------
    def _ask(self, title, msg):
        return self._ask_box(title, msg).exec() == QtWidgets.QMessageBox.StandardButton.Yes

    def _ask_box(self, title, msg):
        S = QtWidgets.QMessageBox.StandardButton
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, title, msg, S.Yes | S.No, self)
        box.button(S.Yes).setText("예"); box.button(S.No).setText("아니요"); box.setDefaultButton(S.No); return box

    def on_action(self): self.do(self._action)

    def do(self, a):
        if not a: return
        f = self.ctrl.flags; f["problem"] = ""
        simple = {"finish": self.close, "prep_next": self._prep_next, "fetch_start": self._fetch_start, "fetch_pause": self.ctrl.fetch.pause,
                  "pick_gsi": self.pick_gsi, "update_skip": lambda: self.ctrl.flags["update"].skip(), "pick_image": self.pick_image, "features_ok": lambda: self._set_features(self.feats.chosen()),
                  "features_none": lambda: self._set_features(()), "features_again": lambda: self._set_features(None), "change": self.on_change, "reinstall": self.on_reinstall}
        if a in simple: simple[a](); return
        fn = {"install": self._install_worker, "continue_boot": self.ctrl.continue_boot, "connect": self.ctrl.connect,
              "backup": self.ctrl.backup, "build": self.ctrl.build}[a]
        threading.Thread(target=fn, daemon=True).start()

    def _warn(self, text):
        self.ctrl.flags["problem"] = text; self._log_line("y", text)

    def _use_tools(self):
        E.CFG["adb"] = E.find_adb(); E.CFG["fastboot"] = E.find_fastboot(E.CFG["adb"])

    def _prep_next(self):
        self._use_tools(); self.ctrl.flags["prep_ok"] = True

    def _fetch_start(self):
        try:
            os.makedirs(E.WORK, exist_ok=True); test = os.path.join(E.WORK, ".test")
            with open(test, "w"): pass
            os.remove(test)
        except OSError:
            self._warn("이 폴더에는 파일을 저장할 수 없습니다. 프로그램 폴더를 바탕화면이나 D 드라이브로 옮긴 뒤 다시 실행해 주세요"); return
        self.ctrl.fetch.start()

    def pick_gsi(self):
        p, _ = QtWidgets.QFileDialog.getOpenFileName(self, "이미 받은 OS 파일 고르기", E.BASE, "LineageOS GSI (*.7z)")
        if not p: return
        def work():
            self.logq.put(("t", "고른 파일을 확인하는 중…"))
            try: self.ctrl.fetch.use_file(p); self.logq.put(("g", "OS 파일 확인 완료"))
            except OSError as e: self.ctrl.flags["problem"] = str(e); self.logq.put(("y", str(e)))
        threading.Thread(target=work, daemon=True).start()

    def pick_image(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "설치 이미지 폴더 고르기 (lineageos-23.2-…)", E.BASE)
        if not d: return
        st = E.image_status(d)
        if st == "ok":
            E.CFG["install_out"] = os.path.abspath(d); self.ctrl.flags["os"] = self.ctrl.flags["os"] or None; self._log_line("g", "[OK] 설치 이미지: " + d)
        else:
            self._warn("구글 없는 이전 판입니다. 새로 만들어 주세요" if st == "old" else "설치 이미지 폴더가 아닙니다: " + d)

    def _set_features(self, chosen):
        self.ctrl.flags["features"] = chosen
        if chosen is not None: self._log_line("t", "함께 넣을 기능: " + E.feature_names(chosen))

    # ---- 이미 설치한 단말기에서 기능 넣기·빼기 ----
    def on_change(self):
        if self._mode != E.LOADER or self.ctrl.flags["busy"] or not self.ctrl.flags["writer_up"]:
            self._warn("'기능 넣기·빼기'는 단말기를 연결해 작업 모드로 들어간 뒤 누를 수 있습니다"); return
        if not E.CFG["install_out"]:
            self._warn("설치할 때 쓴 이미지 폴더가 필요합니다. 폴더를 골라 주세요"); self.pick_image()
            if not E.CFG["install_out"]: return
        threading.Thread(target=self._read_worker, daemon=True).start()

    def on_reinstall(self):
        if self._ask("처음부터 다시 설치", "리니지OS를 처음부터 다시 설치하면\n단말기 안의 앱·사진·설정이 모두 지워집니다.\n\n기능이나 켜지는 화면만 바꾸려면 '아니요'를 누르고\n'기능 넣기·빼기'를 쓰세요.\n\n다시 설치하는 쪽으로 갈까요?"):
            self.ctrl.flags["reinstall"] = True

    def _read_worker(self):
        have = self.ctrl.features_read()
        if have is False: self.logq.put(("y", "지금 상태를 읽지 못했습니다 — 기능을 바꾸지 않았습니다"))
        else: self.sig_pick_features.emit(have)

    def change_dialog(self, have):
        """하나씩 넣고 빼는 창. have 는 지금 들어 있는 기능(모르면 None)."""
        dlg = QtWidgets.QDialog(self); dlg.setWindowTitle("기능 넣기·빼기"); dlg.setMinimumWidth(500); dlg.setStyleSheet("QDialog{background:white;}")
        v = QtWidgets.QVBoxLayout(dlg); v.setContentsMargins(20, 18, 20, 16); v.setSpacing(12)
        t = QtWidgets.QLabel("체크를 끄면 그 기능만 빠지고, 켜면 들어갑니다. 하나씩 고를 수 있습니다.\n앱과 저장된 내용은 그대로 둡니다."
                             + ("\n지금 들어 있는 기능을 알아보지 못했습니다. 켜 둘 기능을 골라 주세요." if have is None else ""))
        t.setWordWrap(True); t.setStyleSheet("color:#1b2330;font-size:13px;background:transparent;"); v.addWidget(t)
        dlg.feats = f = FeatureList(have or ()); v.addWidget(f)
        want, now_screen = self.ctrl.flags["screen"], self.ctrl.flags["screen_now"]; dlg.add = None      # 켜지는 화면: 따로 골랐으면 그대로 따르고, 아니면 아직 없는 단말기에만 권한다
        if now_screen and not want and now_screen != "고버스TV":
            name = "  켜질 때 유튜브 고버스TV 화면도 넣기"; dlg.add = QtWidgets.QPushButton("☐" + name); dlg.add.setCheckable(True); dlg.add.setCursor(Qt.CursorShape.PointingHandCursor)
            dlg.add.setStyleSheet("QPushButton{color:#1b2330;font-size:14px;font-weight:700;text-align:left;background:transparent;border:0;padding:5px 2px;font-family:'Malgun Gothic','Segoe UI Symbol';}QPushButton:checked{color:#1f4fd0;}QPushButton:focus{border-bottom:2px solid #2f6bff;}")
            dlg.add.toggled.connect(lambda on: dlg.add.setText(("☑" if on else "☐") + name)); v.addWidget(dlg.add)
        dlg.screen = lambda: ("goverse" if dlg.add and dlg.add.isChecked() else want if now_screen and want and now_screen != {"goverse": "고버스TV", "original": "원래 화면"}[want] else None)
        dlg.sum = QtWidgets.QLabel(); dlg.sum.setWordWrap(True); dlg.sum.setStyleSheet("color:#1f4fd0;font-size:13px;font-weight:700;background:transparent;"); v.addWidget(dlg.sum)
        row = QtWidgets.QHBoxLayout(); v.addLayout(row)
        def button(text, main=False):
            b = QtWidgets.QPushButton(text); b.setMinimumHeight(42); b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet("QPushButton{background:%s;color:%s;border:0;border-radius:10px;padding:0 18px;font-size:13px;font-weight:700;}QPushButton:disabled{background:#dbe1ea;color:#6b7684;}"
                            % (("#2f6bff", "white") if main else ("#eef1f6", "#44505f"))); return b
        dlg.none, cancel, dlg.go = button("모두 빼기"), button("취소"), button("다음", True)
        row.addWidget(dlg.none); row.addStretch(1); row.addWidget(cancel); row.addWidget(dlg.go)
        dlg.none.clicked.connect(lambda: [b.setChecked(False) for b in f.boxes.values()])
        cancel.clicked.connect(dlg.reject); dlg.go.clicked.connect(dlg.accept); dlg.go.setDefault(True)
        def update(*_):
            now, scr = f.chosen(), dlg.screen(); dlg.sum.setText(self.change_text(have, now, scr)); dlg.none.setEnabled(bool(now)); dlg.go.setText("다시 넣기" if have and now == have and not scr else "다음")
            dlg.go.setEnabled(bool(have is None or now != have or have or scr))
        for b in [*f.boxes.values()] + ([dlg.add] if dlg.add else []): b.toggled.connect(update)
        update(); return dlg

    @staticmethod
    def change_text(have, chosen, screen=None):
        tail = ["켜질 때 나오는 화면: " + E.SCREENS[screen]] if screen else []
        if have is None: return "\n".join(["켜 둘 기능: " + E.feature_names(chosen)] + tail)
        add, out = [k for k in chosen if k not in have], [k for k in have if k not in chosen]
        lines = (["넣을 기능: " + E.feature_names(add)] if add else []) + (["뺄 기능: " + E.feature_names(out)] if out else [])
        return "\n".join(lines + tail) or "바뀌는 기능이 없습니다."

    def on_pick_features(self, have):
        dlg = self.change_dialog(have)
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted: self._log_line("t", "기능 넣기·빼기 취소됨"); return
        threading.Thread(target=self._change_worker, args=(have, dlg.feats.chosen(), dlg.screen()), daemon=True).start()

    def _change_worker(self, have, chosen, screen=None):
        if self.ctrl.features_check(chosen): self.sig_ask_features.emit((have, chosen, screen))
        else: self.logq.put(("y", "점검 실패 — 기능을 바꾸지 않았습니다"))

    def on_ask_features(self, picked):
        have, chosen, screen = picked
        if self._ask("기능 넣기·빼기 확인", "점검을 통과했습니다.\n\n%s\n\n바꾼 뒤 켜 둘 기능: %s\n앱과 저장된 내용은 그대로 둡니다.\n\n시작할까요?"
                     % (self.change_text(have, chosen, screen), E.feature_names(chosen))):
            threading.Thread(target=self.ctrl.features_flash, args=(chosen, screen), daemon=True).start()
        else: self._log_line("t", "기능 넣기·빼기 취소됨")

    def _restore_worker(self):
        if self.ctrl.restore_check():
            self.sig_ask_restore.emit()
        else:
            self.logq.put(("y", "점검 실패 — 복구를 시작하지 않았습니다"))

    def on_ask_restore(self):
        if self._ask("순정 복구 확인",
                     "점검을 통과했습니다.\n\n리니지OS와 그 안의 앱·사진·설정이 모두 지워지고\n"
                     "순정 상태로 돌아갑니다.\n\n복구를 시작할까요?"):
            threading.Thread(target=self.ctrl.recover, daemon=True).start()
        else:
            self._log_line("t", "복구 취소됨")

    def _install_worker(self):
        if self.ctrl.install_check():
            self.sig_ask_flash.emit()
        else:
            self.logq.put(("y", "점검 실패 — 설치를 중단합니다"))

    def on_ask_flash(self):
        if self._ask("설치 확인",
                     "점검을 통과했습니다.\n\n구글 플레이스토어가 포함된 LineageOS 23.2를 설치합니다.\n"
                     "함께 넣을 기능: " + E.feature_names(self.ctrl.flags["features"] or ()) + "\n"
                     "켜질 때 나오는 화면: " + E.SCREENS[self.ctrl.screen()] + "\n\n"
                     "기기 안의 앱·사진·설정은 모두 지워집니다.\n(이미 리니지OS를 쓰고 있어도 지워집니다)\n\n"
                     "설치를 시작할까요?"):
            threading.Thread(target=self.ctrl.install_flash, daemon=True).start()
        else:
            self._log_line("t", "설치 취소됨")

    def on_recover(self):
        if self._mode != E.LOADER or self.ctrl.flags["busy"] or not self.ctrl.flags["writer_up"]:
            self._warn("비상 복구는 단말기를 연결해 작업 모드로 들어간 뒤 누를 수 있습니다"); return
        if self._ask("비상 복구", "순정 백업으로 되돌리기 전에 점검부터 할까요?\n(점검은 기기에 아무것도 쓰지 않습니다)"):
            threading.Thread(target=self._restore_worker, daemon=True).start()

    def closeEvent(self, ev):
        if self.ctrl.flags["busy"]:
            QtWidgets.QMessageBox.warning(self, "아직 닫을 수 없습니다",
                                          "작업이 진행 중입니다. 끝날 때까지 기다리거나 '중단'을 먼저 누르세요.")
            ev.ignore()
        elif self.ctrl.fetch.active() and not self._ask("받는 중입니다", "OS 파일을 받는 중입니다. 닫아도 받은 부분은 남아 있어 다음에 이어서 받습니다.\n\n닫을까요?"):
            ev.ignore()
        else:
            if self.ctrl.flags["update"]: self.ctrl.flags["update"].skip()
            self.ctrl.fetch.pause(); ev.accept()

    def _contact_dialog(self):
        """로그를 보내기 전, 답장을 받을 이름·연락처를 (선택으로) 받는다. 취소면 None."""
        dlg = QtWidgets.QDialog(self); dlg.setWindowTitle("로그 보내기"); dlg.setMinimumWidth(470); dlg.setStyleSheet("QDialog{background:white;}")
        v = QtWidgets.QVBoxLayout(dlg); v.setContentsMargins(22, 20, 22, 18); v.setSpacing(12)
        v.addLayout(words("지금 상태를 만든 사람에게 보냅니다",
                          "무엇이 막혔는지 알아내 도와드리기 위해서예요.\n• 일련번호 같은 고유 번호는 가려서 보냅니다\n• 비밀번호·사진·개인 파일은 보내지 않습니다", size=16))
        tip = QtWidgets.QLabel("답장을 받으시려면 아래를 적어 주세요 (선택 — 비워 두고 보내도 됩니다)")
        tip.setWordWrap(True); tip.setStyleSheet("color:#1f4fd0;font-size:13px;font-weight:700;background:transparent;"); v.addWidget(tip)
        name = QtWidgets.QLineEdit(); name.setPlaceholderText("이름 또는 별명"); name.setMinimumHeight(38)
        mail = QtWidgets.QLineEdit(); mail.setPlaceholderText("이메일 또는 유튜브·쓰레드 아이디"); mail.setMinimumHeight(38)
        for w in (name, mail):
            w.setStyleSheet("QLineEdit{border:1px solid #cfd6e0;border-radius:9px;padding:6px 10px;font-size:14px;}QLineEdit:focus{border-color:#2f6bff;}"); v.addWidget(w)
        box = QtWidgets.QDialogButtonBox(); box.addButton("보내기", QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole); box.addButton("취소", QtWidgets.QDialogButtonBox.ButtonRole.RejectRole)
        box.accepted.connect(dlg.accept); box.rejected.connect(dlg.reject); v.addWidget(box)
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted: return None
        return name.text(), mail.text()

    def on_sendlog(self):
        """지금 상태를 모아 분석용 로그를 만든 사람에게 보낸다(고유 번호는 가려서)."""
        if getattr(self, "_sending", False):
            return
        got = self._contact_dialog()
        if got is None:
            return
        name, email = got
        self._sending = True
        self.sendlog.setEnabled(False); self.sendlog.setText("보내는 중…")
        self.logq.put(("t", "로그를 모으는 중…"))
        if not self.showlog.isChecked():
            self.showlog.setChecked(True)

        def work():
            try:
                note = self.ctrl.flags.get("problem") or ""
                ok, msg = E.send_report(E.report_text(note, name, email))
            except Exception as e:
                ok, msg = False, str(e)
            self.sig_log_done.emit(ok, msg)
        threading.Thread(target=work, daemon=True).start()

    def _sendlog_done(self, ok, msg):
        self._sending = False
        self.sendlog.setEnabled(True); self.sendlog.setText("📄 로그 보내기")
        if ok:
            self._log_line("g", "로그를 보냈습니다. 고맙습니다 — 유튜브나 쓰레드(@goverse82)로 결과를 알려드립니다")
            QtWidgets.QMessageBox.information(self, "보냈습니다",
                                              "로그를 보냈습니다. 고맙습니다.\n막힌 원인을 확인해 유튜브나 쓰레드(@goverse82)로 알려드립니다.")
        else:
            self._log_line("y", "로그를 보내지 못했습니다(인터넷 연결을 확인해 주세요): " + msg)
            QtWidgets.QMessageBox.warning(self, "보내지 못했습니다",
                                          "로그를 보내지 못했습니다.\n인터넷 연결을 확인하고 다시 눌러 주세요.\n\n" + msg)

    def on_cancel(self):
        f = self.ctrl.flags
        if f["busy"]:
            if (f["flashing"] or f["restoring"] or f["featuring"]) and not self._ask(
                    "기록 중단 주의",
                    "기기에 쓰는 도중 중단하면 기기가 켜지지 않을 수 있습니다.\n"
                    "그때는 전원을 뽑지 말고 같은 작업을 다시 하거나 '비상 복구'를 하세요.\n\n그래도 중단할까요?"):
                return
            self.ctrl.request_cancel(); return
        mode = self._mode if self._mode != "___" else None
        threading.Thread(target=lambda: self.ctrl.reboot_normal(mode), daemon=True).start()


def main():
    app = QtWidgets.QApplication(sys.argv)
    app.setFont(QtGui.QFont("Malgun Gothic", 9))
    w = Installer(); w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
