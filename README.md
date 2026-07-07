# Dune 2000 Translator (沙丘2000 实时机翻工具)

类似金山快译的游戏翻译工具，专为 Dune 2000 设计。自动识别游戏画面上的英文，翻译成中文并**直接覆盖在原文位置**。

## 效果

按 F8 → 游戏画面上的英文直接被中文翻译覆盖。

## 系统要求

- Windows 11
- Python 3.12+
- 联网（翻译使用 MyMemory 免费接口）

## 安装

```bash
pip install pillow mss pynput winsdk
```

## 使用

1. 双击 `启动翻译器.bat`
2. 打开 Dune 2000（**窗口模式效果最佳**）
3. 按 `F8` 翻译当前画面

| 快捷键 | 功能 |
|--------|------|
| F7 | 显示/隐藏覆盖层 |
| F8 | 翻译当前画面 |
| F9 | 自动模式 开/关 |
| F10 | 清空覆盖文字 |

## 原理

```
截图 → Windows 11 OCR（识别英文+位置）
     → MyMemory 翻译（英→中）
     → 透明覆盖层绘制（中文覆盖原文）
```

- **OCR**: Windows 11 内置 OCR 引擎（无需 Tesseract）
- **翻译**: MyMemory 免费接口（无需 API Key）
- **覆盖**: tkinter 透明窗口 + Win32 穿透点击

## 窗口模式建议

Dune 2000 是老游戏，推荐配合 [cnc-ddraw](https://github.com/CnCNet/cnc-ddraw) 窗口化运行，覆盖层才能完美显示。下载后放到游戏目录即可。

## License

MIT
