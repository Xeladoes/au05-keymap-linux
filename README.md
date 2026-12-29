# AU05 Keymap for Linux

A local Linux remapper for the Ulanzi Vibe Key AU05 USB receiver. Record shortcuts, adjust the wheel and keep your bindings active after closing the settings window.

为 **Ulanzi Vibe Key AU05** 提供 Linux 改键面板。支持三个按键、旋钮按下和两个旋转方向。语音键可以映射到任意听写软件的按住说话快捷键，松开时按相反顺序释放组合键。

![AU05 改键面板：按键、滚动倍率和快捷键录入](panel.png)

这是独立的非官方项目，不依赖 Ulanzi Studio、Wine 或特定语音识别软件。映射保存在当前电脑的用户目录，不写入固件。程序不录音、不联网，也不保存按键事件历史。

## 使用条件

- 已验证环境：Ubuntu 22.04、GNOME X11、Python 3.10、systemd 用户会话。界面为简体中文。快捷键录入按 Xorg evdev 键码解析；未验证 Wayland、蓝牙直连及其他型号。
- 连接一台 AU05 USB 接收器（`fff1:00dd`）。程序核对键盘和滚轮的名称、设备 ID 和物理接口，不接管普通键盘或麦克风音频。
- 同一时间只运行一个 AU05 改键工具。使用前退出其他独占该设备的程序。

## 安装

下载仓库 ZIP 并解压，或克隆仓库。在项目根目录执行：

```sh
sudo apt install python3-evdev python3-tk
/usr/bin/python3 -B test_mapper.py
sh install.sh
```

只用 `sudo` 安装系统依赖。安装脚本以普通用户运行，不改变设备权限、不覆盖已有安装，也不会立即接管设备。测试使用模拟事件，不需要连接硬件。

### 设备权限

登录用户需要能读取 AU05 的两个事件节点，以及写入 `/dev/uinput`。可以先检查：

```sh
for node in /dev/input/by-id/usb-AU05_AU05_*-if02-event-kbd /dev/input/by-id/usb-AU05_AU05_*-if02-event-mouse; do
    test -r "$node" && echo 'AU05 接口可读' || echo '未找到接口或不可读'
done
test -w /dev/uinput && echo 'uinput 可写' || echo 'uinput 不存在或不可写'
```

如果 `/dev/uinput` 不存在，管理员可以先执行 `sudo modprobe uinput`。若权限不足，请管理员按本机策略为当前登录用户授权，输入设备只需上述两个 AU05 节点。`uinput` 允许模拟键鼠输入，不要让所有用户都可写，也不要对整个 `/dev/input` 放开权限。

## 设置按键

1. 在应用列表打开 **AU05 麦克风改键**。选择预设，或点对应行的 **录入**，在键盘上按下快捷键并全部松开。切换窗口取消录入。
2. 检查表单，点 **保存并启用**。右上角显示「后台已启用」后即可关闭窗口。服务随图形登录启动，接收器重新连接时自动重试。
3. 先在临时文本编辑器中试用。听写软件需要另外运行，并监听相同的快捷键；不要让两个程序同时响应同一个键。

| 控件 | 推荐值 |
|---|---|
| 语音键 | `Ctrl+Alt+Space` |
| 确认 / 取消 | `Enter` / `Esc` |
| 旋钮按下 | `Backspace` |
| 左旋 / 右旋 | `WheelUp` / `WheelDown` |
| 滚动倍率 | `2`，可选 1–8，仅影响滚轮输出 |

可以手填 `RightAlt`、`Ctrl+Shift+F9`、`Ctrl+SEMICOLON` 等键名。`Off` 禁用对应操作。若系统抢先处理了组合键，请手动填写或换用其他组合。

- **只测试**：临时接管 AU05、显示按键或步数，不向其他程序发键。退出测试或关闭窗口后恢复之前的状态。
- **填入推荐值**：只修改表单，保存后生效。
- **恢复默认键位**：停止服务并取消自启，立即使用设备原始输出，保留本机自定义方案。

## 排查与卸载

```sh
systemctl --user status au05-keymap.service
journalctl --user -u au05-keymap.service -n 20
```

如果窗口无法打开，先执行 `systemctl --user disable --now au05-keymap.service` 释放设备。提交问题时请隐去日志中的设备序列号、主机名和个人路径。

卸载或重新安装前，关闭面板并停用服务。备份 `~/.local/share/au05-keymap/keymap.json`（首次保存后生成），移走以下三个安装项，再执行 `systemctl --user daemon-reload`：

- `~/.local/share/au05-keymap/`
- `~/.local/share/applications/au05-keymap.desktop`
- `~/.config/systemd/user/au05-keymap.service`

## 许可证

本项目采用 [MIT License](LICENSE)。使用系统提供的 [python-evdev](https://github.com/gvalkov/python-evdev) 和 Tk，仓库不包含其二进制文件。
