# KeyClicker Pro

Windows 鼠标键盘宏自动化工具。多方案、多任务组并行、条件动作、游戏鼠标宏。

## 功能

- **三种模式**：简单连点 / 宏编排 / 游戏鼠标宏
- **动作类型**：鼠标点击（左/右/中/侧键）、键盘按键、文本输入、等待、移动、滚轮、拖拽、循环块、条件块
- **条件动作**：找色、找图（NCC 模板匹配）、OCR 找字、窗口标题
- **多方案多任务组**：方案独立 JSON，任务组可并行跑，各自绑定窗口
- **后台模式**：PostMessage 投递到目标窗口，不抢鼠标键盘
- **游戏模式**：连发输出键可选、键盘组合键/鼠标键一键触发、压枪曲线编辑、侧键映射
- **主题**：浅色 / 深色

## 运行

```bat
python -m pip install PySide6-Essentials numpy rapidocr-onnxruntime
python main.py
```

或直接双击 `启动.bat`。

Python 3.10+（已在 3.13 验证）。

## 文件

| 文件 | 说明 |
|---|---|
| `main.py` | 主界面与交互 |
| `engine.py` | 动作模型与执行引擎、条件判断 |
| `winapi.py` | Win32 输入模拟、窗口消息、热键、钩子 |
| `game.py` | 游戏模式连发/压枪引擎 |
| `ocrutil.py` | OCR 延迟加载封装 |
| `widgets.py` / `theme.py` | 控件与样式 |
| `installer.iss` | Inno Setup 打包脚本 |

## 打包

```bat
python -m PyInstaller --noconfirm --clean --windowed --onedir --name KeyClickerPro --icon app.ico main.py
ISCC.exe installer.iss
```

## 风险提示

后台模式对标准 Win32/WinForms 程序效果最好；游戏、Electron 自绘界面可能不响应窗口消息。
游戏模式的连发/压枪使用注入式输入，带反作弊的游戏会检测，自行承担风险。
