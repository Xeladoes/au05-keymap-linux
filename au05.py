#!/usr/bin/python3 -B
"""Linux AU05 settings and background keyboard/wheel remapper.

/usr/bin/python3 -B au05.py opens settings; systemd runs au05.py --daemon.
Requires python3-evdev and python3-tk. The panel saves keymap.json next to au05.py.
"""
import errno
import os
import select
import subprocess
import time
from tempfile import NamedTemporaryFile
import json
import signal
import sys
import tkinter as tk
from collections import Counter
from contextlib import ExitStack, closing
from pathlib import Path
from tkinter import ttk, messagebox

from evdev import InputDevice, UInput, ecodes as e

BASE = Path(__file__).resolve().parent

CONFIG = BASE / "keymap.json"
UNIT = "au05-keymap.service"
STATUS = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "au05-keymap/status"
DEFAULT = dict(
    voice="Ctrl+Alt+Space",
    confirm="Enter",
    cancel="Esc",
    press="Backspace",
    left="WheelUp",
    right="WheelDown",
    speed=2,
)
LABEL = dict(
    voice="语音键",
    confirm="确认键  ✓",
    cancel="取消键  ✕",
    press="旋钮按下",
    left="左旋 · 上滚",
    right="右旋 · 下滚",
)
BUTTONS = {
    e.KEY_H: "voice",
    e.KEY_SPACE: "voice",
    e.KEY_ENTER: "confirm",
    e.KEY_KPENTER: "confirm",
    e.KEY_ESC: "cancel",
    e.KEY_BACKSPACE: "press",
}
MOD = {
    "CTRL": e.KEY_LEFTCTRL,
    "SHIFT": e.KEY_LEFTSHIFT,
    "ALT": e.KEY_LEFTALT,
    "SUPER": e.KEY_LEFTMETA,
    "WIN": e.KEY_LEFTMETA,
    "RIGHTCTRL": e.KEY_RIGHTCTRL,
    "RIGHTSHIFT": e.KEY_RIGHTSHIFT,
    "RIGHTALT": e.KEY_RIGHTALT,
    "RIGHTMETA": e.KEY_RIGHTMETA,
}
NAMES = {
    name[4:]: num for name, num in e.ecodes.items() if name.startswith("KEY_") and 1 <= num <= 248
}
WHEELS = {"WHEELUP": 1, "WHEELDOWN": -1}
KEY_LABELS = {num: name for name, num in NAMES.items()}
for name in (
    "Ctrl",
    "Shift",
    "Alt",
    "Super",
    "RightCtrl",
    "RightShift",
    "RightAlt",
    "RightMeta",
    "Enter",
    "Esc",
    "Space",
    "Tab",
    "Backspace",
    "PageUp",
    "PageDown",
    "Home",
    "End",
    "Delete",
    "Insert",
    "Up",
    "Down",
    "Left",
    "Right",
    "KPEnter",
    "CapsLock",
):
    KEY_LABELS[(MOD | NAMES)[name.upper()]] = name


def parse(text):
    parts = [s.strip().upper() for s in text.split("+")]
    if len(parts) == 1 and parts[0] in WHEELS:
        return WHEELS[parts[0]]
    if parts == ["OFF"]:
        return ()
    last = MOD.get(parts[-1], NAMES.get(parts[-1]))
    if not all(x in MOD for x in parts[:-1]) or last is None:
        raise ValueError("无法识别：" + text + "。示例：Ctrl+Z、PageUp、WheelDown、Off")
    keys = tuple(MOD[x] for x in parts[:-1]) + (last,)
    if len(set(keys)) != len(keys):
        raise ValueError("重复按键：" + text)
    return keys


def bindings(conf):
    if not 1 <= int(conf["speed"]) <= 8:
        raise ValueError("滚动倍率应为 1–8")
    return {field: parse(conf[field]) for field in LABEL}


class Output(UInput):
    # No automatic search through other input devices. Output is write-only.
    def _find_device(self):
        return None


def attach(stack):
    devices = []
    for kind in ("Keyboard", "Mouse"):
        paths = list(
            Path("/dev/input/by-id").glob(
                "usb-AU05_AU05_*-if02-event-" + ("kbd" if kind == "Keyboard" else "mouse")
            )
        )
        if len(paths) != 1:
            raise OSError("请连接一台 AU05 接收器")
        d = stack.enter_context(closing(InputDevice(str(paths[0]))))
        if (d.info.vendor, d.info.product, d.name) != (0xFFF1, 0x00DD, "AU05 AU05 " + kind):
            raise OSError("设备身份不符，未接管")
        devices.append(d)
    if devices[0].phys != devices[1].phys:
        raise OSError("键盘和滚轮不属于同一接收器")
    for d in devices:
        d.grab()
        if d.active_keys():
            raise OSError("请先松开 AU05 按键")
    return devices


def outputs(stack):
    keyboard = stack.enter_context(
        Output({e.EV_KEY: sorted(set(NAMES.values()))}, name="VibeKey Local Keys")
    )
    mouse = stack.enter_context(
        Output(
            {
                e.EV_KEY: [e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE],
                e.EV_REL: [e.REL_X, e.REL_Y, e.REL_WHEEL, e.REL_WHEEL_HI_RES],
            },
            name="VibeKey Local Wheel",
        )
    )
    return keyboard, mouse


class Mapper:
    def __init__(self, config, report, keyboard=None, mouse=None):
        self.actions, self.speed = bindings(config), int(config["speed"])
        self.report, self.kbd, self.mouse = report, keyboard, mouse
        self.down, self.refs = {}, Counter()
        self.voice_start = None

    def release(self, code):
        for key in reversed(self.down.pop(code, ())):
            self.refs[key] -= 1
            if not self.refs[key]:
                self.kbd.write(e.EV_KEY, key, 0)
                self.kbd.syn()

    def reset(self):
        for code in list(self.down):
            self.release(code)

    def action(self, name, code=None, count=1):
        self.report(name, count)
        if self.kbd is None:  # test mode: no injection, no audio
            return
        keys = self.actions[name]
        if isinstance(keys, int):
            delta = keys * count * (self.speed if code is None else 1)
            self.mouse.write(e.EV_REL, e.REL_WHEEL, delta)
            self.mouse.write(e.EV_REL, e.REL_WHEEL_HI_RES, 120 * delta)
            self.mouse.syn()
        elif keys:
            for _ in range(count):
                self.down[code] = keys
                for key in keys:
                    self.refs[key] += 1
                    if self.refs[key] == 1:
                        self.kbd.write(e.EV_KEY, key, 1)
                        self.kbd.syn()
                if code is None:
                    self.release(code)

    def event(self, ev):
        if ev.type == e.EV_SYN and ev.code == e.SYN_DROPPED:
            self.reset()
            raise OSError("输入队列溢出")
        if ev.type == e.EV_KEY and ev.code in BUTTONS:
            if ev.value == 1 and ev.code not in self.down:
                if BUTTONS[ev.code] == "voice":
                    self.voice_start = ev.timestamp()
                self.action(BUTTONS[ev.code], ev.code)
            elif ev.value == 0:
                self.release(ev.code)
                if (
                    self.kbd is None
                    and BUTTONS[ev.code] == "voice"
                    and self.voice_start is not None
                ):
                    self.report("duration", round((ev.timestamp() - self.voice_start) * 1000))
                    self.voice_start = None
        # Linux sends both normal and high-res reports for this receiver. Count once.
        elif ev.type == e.EV_REL and ev.code == e.REL_WHEEL and ev.value:
            self.action("left" if ev.value > 0 else "right", count=abs(ev.value))


def load_config():
    config = DEFAULT.copy()
    config.update(json.loads(CONFIG.read_text()))
    bindings(config)
    return config


def save_config(config):
    bindings(config)
    with NamedTemporaryFile("w", dir=CONFIG.parent, suffix=".tmp", delete=False) as f:
        json.dump(config, f, indent=2)
        f.write("\n")
    Path(f.name).replace(CONFIG)


def serve():
    # RuntimeDirectory is private and removed by systemd on stop. No input logging.
    stopping = False
    last_status = None

    def stop(*_):
        nonlocal stopping
        stopping = True

    def status(text):
        nonlocal last_status
        if last_status != text:
            temp = STATUS.with_suffix(".tmp")
            temp.write_text(text)
            temp.replace(STATUS)
            last_status = text
            print(text, flush=True)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    config = load_config()
    while not stopping:
        try:
            with ExitStack() as stack:
                devices = attach(stack)
                mapper = Mapper(config, lambda *_: None, *outputs(stack))
                stack.callback(mapper.reset)
                status("已接管")
                while not stopping:
                    ready, _, _ = select.select(devices, [], [], 0.5)
                    for dev in ready:
                        try:
                            for ev in dev.read():
                                mapper.event(ev)
                        except BlockingIOError:
                            continue
        except OSError as exc:
            # Either input endpoint can disappear on receiver reset. Reopen both.
            reason = "设备被占用" if exc.errno == errno.EBUSY else str(exc)
            status(reason)
            if not stopping:
                time.sleep(1)


def systemctl(*args):
    result = subprocess.run(
        ["systemctl", "--user", *args, UNIT], text=True, capture_output=True, timeout=10
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "无法管理 AU05 后台服务")
    return result.stdout.strip()


class ShortcutDialog(tk.Toplevel):
    """Record one chord from this focused X11 window, never from other apps."""

    def __init__(self, root, title, accept):
        super().__init__(root)
        self.accept = accept
        self.held = set()
        self.chord = []
        self.transient(root)
        self.title("录入快捷键")
        self.resizable(False, False)
        box = ttk.Frame(self, padding=(22, 18))
        box.pack()
        ttk.Label(box, text=f"{title}  ·  按下快捷键，全部松开后填入").pack()
        self.preview = ttk.Label(
            box,
            text="等待按键…",
            foreground="#126456",
            font=("Noto Sans CJK SC", 16, "bold"),
            wraplength=390,
        )
        self.preview.pack(pady=15)
        ttk.Label(box, text="可单独录入右 Alt、Esc 等键。切换窗口会取消。").pack()
        ttk.Button(box, text="取消录入", command=self.destroy, takefocus=False).pack(pady=(12, 0))
        self.update_idletasks()
        x = root.winfo_rootx() + (root.winfo_width() - self.winfo_reqwidth()) // 2
        y = root.winfo_rooty() + (root.winfo_height() - self.winfo_reqheight()) // 2
        self.geometry(f"+{x}+{y}")
        self.bind("<KeyPress>", self.press)
        self.bind("<KeyRelease>", self.release)
        self.bind("<FocusOut>", self.lost_focus)
        self.grab_set()  # Tk-local only; system shortcuts can still be intercepted by GNOME.
        self.focus_set()

    def lost_focus(self, event):
        if event.widget is self:
            self.destroy()

    def press(self, event):
        # Xorg's evdev keycodes are offset by 8; keep the physical key even with Shift/NumLock.
        code = event.keycode - 8
        if code in self.held:
            return "break"
        if not self.held:
            self.chord = []
        self.held.add(code)
        if code not in self.chord:
            self.chord.append(code)
        self.chord.sort(key=lambda n: n not in MOD.values())
        self.preview.configure(text="+".join(KEY_LABELS.get(n, "?") for n in self.chord))
        return "break"

    def release(self, event):
        code = event.keycode - 8
        if code not in self.held:
            return "break"
        self.held.remove(code)
        if not self.held:
            text = self.preview["text"]
            try:
                parse(text)
            except ValueError:
                self.preview.configure(text="请重试：修饰键加一个主键，或单键")
            else:
                self.destroy()
                self.accept(text)
        return "break"


class Panel:
    def __init__(self, root):
        self.root, self.stack, self.mapper = root, None, None
        root.title("AU05 · 本地改键")
        root.configure(bg="#f3f6fa")
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.quit)
        style = ttk.Style()
        style.theme_use("clam")
        font = ("Noto Sans CJK SC", 11)
        style.configure(".", font=font, background="#f3f6fa", foreground="#18273b")
        style.configure("TButton", padding=(12, 7), borderwidth=0, background="#dfe7f0")
        style.configure("Go.TButton", foreground="white", background="#126456")
        style.map("Go.TButton", background=[("active", "#0b493f")])
        style.configure("TCombobox", padding=5, fieldbackground="white")
        frame = ttk.Frame(root, padding=(25, 20))
        frame.grid()
        ttk.Label(frame, text="Vibe Key   /   AU05", font=(font[0], 17, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        self.status = ttk.Label(frame, text="●  未启用", foreground="#52647a")
        self.status.grid(row=0, column=1, columnspan=2, sticky="e")

        def note(row, text):
            w = ttk.Label(frame, text=text, foreground="#52647a", font=(font[0], 10))
            w.grid(row=row, columnspan=3, sticky="w", pady=(4, 8))
            return w

        note(1, "保存后登录自动启用，关闭窗口不影响改键。恢复默认会停用改键和自启。")
        config = DEFAULT.copy()
        if CONFIG.exists():
            try:
                config = load_config()
            except (ValueError, TypeError, AttributeError, OSError):
                config = DEFAULT.copy()
                messagebox.showwarning("配置", "配置读取失败，先显示推荐值。")
        self.fields = {}
        self.record_buttons = {}
        options = (
            "Ctrl+Alt+Space",
            "Enter",
            "Esc",
            "Backspace",
            "Ctrl+Z",
            "Ctrl+Shift+Z",
            "Ctrl+V",
            "Shift+Enter",
            "WheelUp",
            "WheelDown",
            "PageUp",
            "PageDown",
            "Up",
            "Down",
            "Left",
            "Right",
            "Off",
        )
        for i, (key, title) in enumerate([*LABEL.items(), ("speed", "滚动倍率")], 2):
            ttk.Label(frame, text=title).grid(row=i, column=0, sticky="w")
            field = ttk.Combobox(
                frame,
                font=font,
                width=25,
                values=options if key != "speed" else list(range(1, 9)),
                state="normal" if key != "speed" else "readonly",
            )
            field.set(config[key])
            field.grid(row=i, column=1, sticky="ew", pady=3)
            self.fields[key] = field
            if key in LABEL:
                btn = ttk.Button(frame, text="录入", width=5, command=lambda k=key: self.record(k))
                btn.grid(row=i, column=2, padx=(8, 0), sticky="e")
                self.record_buttons[key] = btn
        note(9, "点「录入」后按键盘快捷键，或直接编辑。Off 表示禁用。")
        self.last = note(10, "")
        self.last.configure(wraplength=515)
        row = ttk.Frame(frame)
        row.grid(row=11, columnspan=3, sticky="ew", pady=(6, 0))
        for label, func in [
            ("保存并启用", self.apply),
            ("只测试", self.test),
            ("填入推荐值", self.defaults),
            ("恢复默认键位", self.restore),
        ]:
            btn = ttk.Button(
                row,
                text=label,
                command=func,
                style="Go.TButton" if label == "保存并启用" else "TButton",
            )
            btn.pack(side="left", padx=(0, 7))
            if label == "只测试":
                self.test_button = btn
        self.refresh()
        self.poll_id = self.root.after(700, self.poll)

    def record(self, key):
        def accept(text):
            self.fields[key].set(text)
            self.last.configure(text=f"{LABEL[key]} 已填入 {text}，点「保存并启用」后生效。")

        ShortcutDialog(self.root, LABEL[key], accept)

    def poll(self):
        self.refresh()
        self.poll_id = self.root.after(700, self.poll)

    def refresh(self):
        if self.stack:
            return
        try:
            state = STATUS.read_text()
        except FileNotFoundError:
            if (
                STATUS.parent.exists()
                or (
                    Path.home() / ".config/systemd/user/graphical-session.target.wants" / UNIT
                ).is_symlink()
            ):
                state = "服务启动中或未运行"
            else:
                state = "原始键位"
        except OSError as exc:
            state = str(exc)
        if state == getattr(self, "shown", None):
            return
        self.shown = state
        if state == "已接管":
            title, hint = "后台已启用", "关闭窗口后依然生效。语音输入需另行启动听写软件。"
        elif state == "原始键位":
            title, hint = "原始键位", "已停用改键和自启。保留上方方案，点「保存并启用」可重新使用。"
        else:
            title, hint = "尚未接管", state + "。后台会自动重试；持续异常请重新保存或检查服务。"
        self.status.configure(
            text="●  " + title, foreground="#126456" if state == "已接管" else "#52647a"
        )
        self.last.configure(text=hint)

    def defaults(self):
        for key, field in self.fields.items():
            field.set(DEFAULT[key])
        self.last.configure(text="已填入推荐值；点「保存并启用」后生效。")

    def report(self, name, count):
        if name == "duration":
            self.last.configure(text=f"语音键上报按住时长：{count} ms")
            return
        self.steps[name] += count
        self.last.configure(
            text=f'上次输入：{LABEL[name]}     |     左旋 {self.steps["left"]} 步     右旋 {self.steps["right"]} 步'
        )

    def apply(self):
        try:
            config = {k: v.get().strip() for k, v in self.fields.items()}
            config["speed"] = int(config["speed"])
            save_config(config)
            self.stop_test()
            systemctl("enable")
            systemctl("restart")
            self.shown = None
            self.refresh()
        except (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            messagebox.showerror("未能应用改键", str(exc))

    def restore(self):
        # Native pass-through, NOT the recommended Handy profile or a firmware reset.
        self.stop_test()
        try:
            systemctl("disable", "--now")
            self.shown = None
            self.refresh()
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            messagebox.showerror("未能恢复默认键位", str(exc))

    def test(self):
        if self.stack:
            self.stop_test()
            return
        try:
            resume = systemctl("show", "-p", "UnitFileState", "--value") == "enabled"
            if resume:
                systemctl("stop")
            try:
                self.stack = ExitStack()
                self.steps = Counter()
                devices = attach(self.stack)
                self.mapper = Mapper(DEFAULT, self.report)
                for dev in devices:
                    self.root.createfilehandler(
                        dev.fd, tk.READABLE, lambda fd, mask, d=dev: self.read(d)
                    )
                    self.stack.callback(self.root.deletefilehandler, dev.fd)
            finally:
                # Restart while we own the grab. Even a killed panel releases it,
                # so the service can resume without relying on a GUI exit hook.
                if resume:
                    systemctl("start")
            self.test_button.configure(text="结束测试")
            self.status.configure(text="●  只测试 · 不发键", foreground="#126456")
            self.last.configure(text="等待 AU05 输入… 结束测试或关闭窗口后自动恢复之前的状态。")
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            self.stop_test()
            messagebox.showerror("无法测试", str(exc))

    def read(self, dev):
        try:
            for ev in dev.read():
                self.mapper.event(ev)
        except BlockingIOError:
            pass
        except OSError:
            self.stop_test()
            self.last.configure(text="设备断开或输入异常，已结束测试。")

    def stop_test(self):
        if self.stack:
            self.stack.close()
            self.stack = self.mapper = None
            self.test_button.configure(text="只测试")
            self.shown = None
            self.refresh()

    def quit(self):
        self.root.after_cancel(self.poll_id)
        self.stop_test()
        self.root.destroy()


if __name__ == "__main__":
    if sys.argv[1:] == ["--daemon"]:
        serve()
    else:
        app = tk.Tk()
        panel = Panel(app)
        signal.signal(signal.SIGTERM, lambda *_: app.after_idle(panel.quit))
        app.mainloop()
