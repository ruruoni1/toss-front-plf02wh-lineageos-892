# -*- coding: utf-8 -*-
"""토스프론트 리니지OS 설치 도우미 — Qt(PySide6) UI (목업 디자인)

실행:   python reader-892/installer_app_qt.py
엔진은 installer_engine.py 를 그대로 사용. 창만 Qt로 그린다.
"""
import os, sys, queue, threading, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# ── .exe(frozen) 디스패처 ──────────────────────────────────────────────
# exe 안엔 python.exe 가 없어, 엔진이 헬퍼 스크립트를 'exe --run-script <path>' 로 부른다.
# 그 경우 GUI/PySide6 를 띄우지 말고 해당 스크립트만 실행한다. (PySide6 import 보다 먼저)
if len(sys.argv) >= 3 and sys.argv[1] == "--run-script":
    _script = sys.argv[2]
    sys.argv = [_script] + sys.argv[3:]
    sys.path.insert(0, os.path.dirname(_script))
    import runpy
    runpy.run_path(_script, run_name="__main__")
    sys.exit(0)

import installer_engine as E
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt, QTimer, Signal

LAMP = {"off": "#c3ccda", "blue": "#2f6bff", "warn": "#e8890c", "ok": "#17a34a"}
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
        font-family:Consolas; font-size:11px; }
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
LOGCOL = {"t": "#cdd7e6", "g": "#86efac", "y": "#fcd34d"}


class Installer(QtWidgets.QWidget):
    sig_ask_flash = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("root")
        self.setWindowTitle("토스프론트 리니지OS 설치 도우미 · PLF02WH(892)")
        self.resize(840, 660)
        self.logq = queue.Queue()
        self.ctrl = E.Controller(lambda tag, text: self.logq.put((tag, text)))
        self._mode = "___"
        self._action = None
        self.sig_ask_flash.connect(self.on_ask_flash)
        self._build()
        self.setStyleSheet(QSS)

        # 로그 초기 안내
        self._log_line("t", "설치 도우미 시작 · 준비물 점검 중…")
        for ok, m in E.prereq_check():
            self._log_line("g" if ok else "y", ("[OK] " if ok else "[필요] ") + m)
        self._log_line("t", "기기를 USB로 연결하세요.")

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
        tb.addWidget(QtWidgets.QLabel("v1", objectName="ver"))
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

        # 상태 카드
        sc = QtWidgets.QFrame(); sc.setObjectName("statusCard")
        scl = QtWidgets.QHBoxLayout(sc); scl.setContentsMargins(16, 14, 14, 14); scl.setSpacing(12)
        self.lamp = QtWidgets.QLabel(); self.lamp.setFixedSize(18, 18)
        scl.addWidget(self.lamp)
        tx = QtWidgets.QVBoxLayout(); tx.setSpacing(1)
        self.lab = QtWidgets.QLabel("", objectName="lab")
        self.sub = QtWidgets.QLabel("", objectName="sub")
        tx.addWidget(self.lab); tx.addWidget(self.sub)
        scl.addLayout(tx); scl.addStretch(1)
        self.pill = QtWidgets.QLabel("—", objectName="pill")
        scl.addWidget(self.pill, 0, Qt.AlignmentFlag.AlignVCenter)
        mv.addWidget(sc)

        # 할 일 카드
        self.todo = QtWidgets.QLabel(""); self.todo.setWordWrap(True)
        self.todo.setTextFormat(Qt.TextFormat.RichText)
        mv.addWidget(self.todo)

        # 액션 버튼 (위젯에 직접 스타일 — 전역 QSS가 버튼엔 안 먹는 환경 대비)
        self.action = QtWidgets.QPushButton("")
        self.action.setCursor(Qt.CursorShape.PointingHandCursor)
        self.action.setMinimumHeight(48)
        self.action.setStyleSheet(
            "QPushButton{background:#2f6bff;color:white;font-size:15px;font-weight:700;"
            "border:0;border-radius:11px;padding:0 24px;}"
            "QPushButton:hover{background:#265ae0;}"
            "QPushButton:disabled{background:#cfd6e0;color:#ffffff;}")
        self.action.clicked.connect(self.on_action)
        mv.addWidget(self.action, 0, Qt.AlignmentFlag.AlignLeft)

        # 진행바
        self.bar = QtWidgets.QProgressBar(); self.bar.setRange(0, 0); self.bar.setTextVisible(False)
        self.bar.setFixedHeight(12)
        self.bar.setStyleSheet("QProgressBar{border:0;background:#e9edf3;border-radius:6px;}"
                               "QProgressBar::chunk{background:#2f6bff;border-radius:6px;}")
        self.bar.setVisible(False); mv.addWidget(self.bar)

        # 로그 (배경은 팔레트로 확실히 어둡게 + 직접 스타일)
        self.log = QtWidgets.QPlainTextEdit(); self.log.setReadOnly(True)
        self.log.setMinimumHeight(150)
        self.log.setFont(QtGui.QFont("Consolas", 11))
        self.log.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        pal = self.log.palette()
        pal.setColor(QtGui.QPalette.ColorRole.Base, QtGui.QColor("#0f1622"))
        pal.setColor(QtGui.QPalette.ColorRole.Text, QtGui.QColor("#dbe3ef"))
        self.log.setPalette(pal)
        self.log.setStyleSheet("QPlainTextEdit{background-color:#0f1622;color:#dbe3ef;"
                               "border:0;border-radius:10px;padding:8px;}")
        mv.addWidget(self.log, 1)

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
        fl.addWidget(self.recover); fl.addWidget(self.cancel); fl.addStretch(1)
        fl.addWidget(QtWidgets.QLabel("인터넷 연결 금지 · 순정 백업이 복구를 보장", objectName="note"))
        cv.addWidget(foot)

    # ---------- 로그 ----------
    def _log_line(self, tag, text):
        text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        self.log.appendHtml('<span style="color:%s">%s</span>' % (LOGCOL.get(tag, "#cdd7e6"), text))

    # ---------- 백그라운드 ----------
    def _poller(self):
        while True:
            key, _ = E.mode_key()
            if self.ctrl.flags["await_power"] and key is not None:
                self.ctrl.flags["await_power"] = False
            self._mode = key
            time.sleep(0.4)

    def _pump(self):
        while not self.logq.empty():
            tag, text = self.logq.get()
            self._log_line(tag, text)
        if self._mode != "___":
            self.refresh(self._mode)

    # ---------- 갱신 ----------
    def refresh(self, mode):
        d = E.derive(mode, self.ctrl.flags)
        self.lamp.setStyleSheet("background:%s; border-radius:9px;" % LAMP[d["lamp"]])
        self.lab.setText(d["lab"]); self.sub.setText(d["sub"]); self.pill.setText(d["pill"])
        self.todo.setText(d["todo"]); self.todo.setStyleSheet(TODO_STYLE[d["kind"]])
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
                nm.setStyleSheet("color:#9aa4b0;")
            else:
                row.setStyleSheet("background:transparent;")
                badge.setStyleSheet("background:#dde3ec; color:#67727f; border-radius:12px; font-weight:700;")
                nm.setStyleSheet("color:#8a94a1;")
        self.bar.setVisible(d["kind"] == "progress")
        busy = self.ctrl.flags["busy"]; await_p = self.ctrl.flags["await_power"]
        if d["btn"]:
            txt, act, en = d["btn"]
            self.action.setText(txt); self.action.setEnabled(en and not busy); self._action = act
        else:
            self.action.setText("자동 진행 중…" if busy or await_p else "대기 중")
            self.action.setEnabled(False); self._action = None
        # 취소 버튼
        if busy:
            self.cancel.setText("■ 설치 중단" if self.ctrl.flags["flashing"] else "■ 중단"); self.cancel.setEnabled(True)
        elif await_p:
            self.cancel.setText("취소"); self.cancel.setEnabled(True)
        elif mode in (E.FASTBOOT, E.LOADER):
            self.cancel.setText("↩ 정상으로 되돌리기"); self.cancel.setEnabled(True)
        else:
            self.cancel.setText("취소"); self.cancel.setEnabled(False)

    # ---------- 동작 ----------
    def _ask(self, title, msg):
        return QtWidgets.QMessageBox.question(self, title, msg) == QtWidgets.QMessageBox.StandardButton.Yes

    def on_action(self):
        a = self._action
        if not a: return
        if a == "finish":
            self.close(); return
        if a in E.Controller.CONFIRM and not self._ask("확인", E.Controller.CONFIRM[a]):
            self._log_line("t", "취소했습니다."); return
        if a == "install":
            threading.Thread(target=self._install_worker, daemon=True).start(); return
        fn = {"enter_loader": self.ctrl.enter_loader, "raw_boot": self.ctrl.raw_boot,
              "backup": self.ctrl.backup}.get(a)
        if fn: threading.Thread(target=fn, daemon=True).start()

    def _install_worker(self):
        if self.ctrl.install_check():
            self.sig_ask_flash.emit()
        else:
            self.logq.put(("y", "점검 실패 — 설치를 중단합니다"))

    def on_ask_flash(self):
        if self._ask("설치 확인",
                     "점검을 통과했습니다.\n\n이제 실제 설치를 시작하면 기기 저장소에 쓰기가 되어\n"
                     "되돌릴 수 없습니다. (순정 백업으로 복구는 가능)\n\n설치를 시작할까요?"):
            threading.Thread(target=self.ctrl.install_flash, daemon=True).start()
        else:
            self._log_line("t", "설치 취소됨")

    def on_recover(self):
        if self._ask("비상 복구", "순정 백업으로 복원을 시작할까요?\n(로더 모드에서만 동작)"):
            threading.Thread(target=self.ctrl.recover, daemon=True).start()

    def on_cancel(self):
        f = self.ctrl.flags
        if f["busy"]:
            if f["flashing"] and not self._ask(
                    "설치 중단 주의",
                    "설치(쓰기) 도중 중단하면 기기가 불완전 상태가 될 수 있습니다.\n"
                    "이후 '비상 복구'나 순정 백업으로 되돌릴 수 있습니다.\n\n그래도 중단할까요?"):
                return
            self.ctrl.request_cancel(); return
        if f["await_power"]:
            f["await_power"] = False; self._log_line("t", "대기를 취소했습니다."); return
        mode = self._mode if self._mode != "___" else None
        threading.Thread(target=lambda: self.ctrl.reboot_normal(mode), daemon=True).start()


def main():
    app = QtWidgets.QApplication(sys.argv)
    app.setFont(QtGui.QFont("Malgun Gothic", 9))
    w = Installer(); w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
