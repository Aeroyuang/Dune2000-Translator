#!/usr/bin/env python3
"""
Dune 2000 Real-Time Machine Translator — Overlay Edition
沙丘2000 实时机翻工具 — 译文直接覆盖在原文上
"""

import sys, os, time, asyncio, tempfile, threading, json
from urllib import request, parse

# ---------- Dependencies ----------
MISSING = []
try:
    import tkinter as tk
    from tkinter import font as tkfont
except ImportError:
    MISSING.append("tkinter")
try:
    from PIL import Image, ImageGrab, ImageEnhance
except ImportError:
    MISSING.append("pillow")
try:
    import mss
except ImportError:
    MISSING.append("mss")
try:
    from pynput import keyboard
except ImportError:
    MISSING.append("pynput")
try:
    from winsdk.windows.media.ocr import OcrEngine
    from winsdk.windows.globalization import Language
    from winsdk.windows.graphics.imaging import BitmapDecoder, SoftwareBitmap, BitmapPixelFormat
    from winsdk.windows.storage import StorageFile, FileAccessMode
except ImportError:
    MISSING.append("winsdk")

if MISSING:
    print("MISSING: pip install " + " ".join(MISSING))
    input("Press Enter..."); sys.exit(1)

# ---------- Config ----------
HOTKEY_TRANSLATE = keyboard.Key.f8
HOTKEY_AUTO = keyboard.Key.f9
HOTKEY_CLEAR = keyboard.Key.f10
HOTKEY_TOGGLE_OVERLAY = keyboard.Key.f7  # Show/hide overlay

CONFIG = {
    "window_title": "Dune 2000",
    "auto_interval": 3.0,
    "ocr_lang": "en",
    "trans_src": "en",
    "trans_dst": "zh-CN",
    "min_font_size": 8,
    "max_font_size": 16,
    "bg_opacity": 0.88,        # Background rectangle opacity (1.0 = solid)
    "transparent_color": "#010101",  # Color to make transparent in overlay
}

# ---------- Windows OCR with Bounding Boxes ----------
class WindowsOCREngine:
    def __init__(self, language="en"):
        self.language = language
        self._engine = None

    def _get_engine(self):
        if self._engine is None:
            # Try requested language first, fall back to system language
            eng = OcrEngine.try_create_from_language(Language(self.language))
            if not eng:
                eng = OcrEngine.try_create_from_user_profile_languages()
            if not eng:
                raise RuntimeError("No OCR engine available")
            self._engine = eng
        return self._engine

    async def _recognize_file(self, image_path):
        engine = self._get_engine()
        file = await StorageFile.get_file_from_path_async(image_path)
        stream = await file.open_async(FileAccessMode.READ)
        decoder = await BitmapDecoder.create_async(stream)
        bitmap = await decoder.get_software_bitmap_async()
        if bitmap.bitmap_pixel_format != BitmapPixelFormat.BGRA8:
            bitmap = SoftwareBitmap.convert(bitmap, BitmapPixelFormat.BGRA8)
        return await engine.recognize_async(bitmap)

    def recognize_with_boxes(self, image_path):
        """
        OCR and return groups of adjacent words as {text, x, y, w, h}.
        Winsdk only gives bounding_rect at WORD level, not line level,
        so we cluster words that are on the same visual line.
        """
        result = asyncio.run(self._recognize_file(image_path))
        if not result or not result.lines:
            return []

        # Collect all words with their boxes
        all_words = []
        for line in result.lines:
            if not line.words:
                continue
            for word in line.words:
                text = word.text.strip()
                if text and len(text) >= 1:
                    r = word.bounding_rect
                    all_words.append({
                        "text": text,
                        "x": r.x, "y": r.y,
                        "w": r.width, "h": r.height,
                    })

        if not all_words:
            return []

        # Group words on the same line (similar Y coordinate)
        all_words.sort(key=lambda w: (w["y"], w["x"]))
        groups = []
        current_group = [all_words[0]]

        for w in all_words[1:]:
            last = current_group[-1]
            # Same line if Y overlap is significant
            y_overlap = min(last["y"] + last["h"], w["y"] + w["h"]) - max(last["y"], w["y"])
            min_h = min(last["h"], w["h"])
            # Also check horizontal proximity (not too far apart)
            h_gap = w["x"] - (last["x"] + last["w"])

            if y_overlap > min_h * 0.4 and h_gap < max(last["h"], w["h"]) * 8:
                current_group.append(w)
            else:
                groups.append(current_group)
                current_group = [w]
        groups.append(current_group)

        # Merge each group into a single line entry
        result_lines = []
        for group in groups:
            if not group:
                continue
            combined_text = " ".join(w["text"] for w in group)
            # Filter noise: too short, no ASCII, or too small
            if len(combined_text) < 2:
                continue
            if not any(c.isascii() and c.isalpha() for c in combined_text):
                continue  # skip pure non-ASCII / numbers-only
            min_x = min(w["x"] for w in group)
            min_y = min(w["y"] for w in group)
            max_x = max(w["x"] + w["w"] for w in group)
            max_y = max(w["y"] + w["h"] for w in group)
            # Filter: too small to read
            if (max_x - min_x) < 15 or (max_y - min_y) < 8:
                continue
            result_lines.append({
                "text": combined_text,
                "x": min_x, "y": min_y,
                "w": max_x - min_x,
                "h": max_y - min_y,
            })

        return result_lines

    def recognize_plain(self, image_path):
        lines = self.recognize_with_boxes(image_path)
        return "\n".join(l["text"] for l in lines)


# ---------- Translation ----------
MYMEMORY_URL = "https://api.mymemory.translated.net/get"

class TranslationEngine:
    def __init__(self):
        self.cache = {}  # text -> translation

    def translate(self, text):
        if not text or len(text.strip()) < 2:
            return text
        if text in self.cache:
            return self.cache[text]

        try:
            params = parse.urlencode({
                "q": text,
                "langpair": f"{CONFIG['trans_src']}|{CONFIG['trans_dst']}",
            })
            req = request.Request(f"{MYMEMORY_URL}?{params}",
                headers={"User-Agent": "Dune2000Translator/1.0"})
            resp = request.urlopen(req, timeout=10)
            data = json.loads(resp.read())
            if data.get("responseStatus") == 200:
                result = data["responseData"]["translatedText"]
                self.cache[text] = result
                return result
        except Exception:
            pass
        # Fallback: shorter = untranslated
        return text


# ---------- Screen Capture ----------
class ScreenCapturer:
    def __init__(self, window_title="Dune 2000"):
        self.window_title = window_title.lower()
        self.sct = mss.mss()

    def find_game_window(self):
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
            found = []
            def cb(h, _):
                if user32.IsWindowVisible(h):
                    l = user32.GetWindowTextLengthW(h)
                    if l > 0:
                        b = ctypes.create_unicode_buffer(l + 1)
                        user32.GetWindowTextW(h, b, l + 1)
                        if self.window_title in b.value.lower():
                            r = wintypes.RECT()
                            user32.GetWindowRect(h, ctypes.byref(r))
                            found.append({"hwnd": h, "title": b.value,
                                "rect": (r.left, r.top, r.right, r.bottom)})
                return True
            user32.EnumWindows(WNDENUMPROC(cb), 0)
            return found[0] if found else None
        except Exception:
            return None

    def capture_to_file(self, region=None):
        tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
        tmp.close()
        try:
            if region:
                w = max(1, region[2] - region[0])
                h = max(1, region[3] - region[1])
                mon = {"left": region[0], "top": region[1], "width": w, "height": h}
            else:
                mon = self.sct.monitors[1]
            shot = self.sct.grab(mon)
            img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
            gray = img.convert("L")
            enhancer = ImageEnhance.Contrast(gray)
            enhanced = enhancer.enhance(2.5)
            enhanced.save(tmp.name, format="PNG")
            return tmp.name
        except Exception:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)
            raise


# ---------- Overlay Window ----------
class GameOverlay:
    """Transparent overlay window that draws translations on top of game text"""

    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()  # hidden until positioned
        self.canvas = None
        self.active = False
        self.game_rect = (0, 0, 800, 600)
        self.items = []  # list of {x, y, w, h, translated_text}

        # Colors
        self.tp_color = CONFIG["transparent_color"]  # transparent key
        self.bg_box = "#1a1a2e"    # text background
        self.fg_text = "#e0e0e0"   # translated text color

    def setup(self, game_rect):
        """Create/resize overlay to match game window"""
        self.game_rect = game_rect
        x, y, r, b = game_rect
        w = r - x
        h = b - y

        if self.canvas:
            self.canvas.destroy()

        # Recreate window
        try:
            self.root.destroy()
        except Exception:
            pass

        self.root = tk.Tk()
        self.root.overrideredirect(True)   # no borders
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.root.attributes("-topmost", True)
        self.root.attributes("-transparentcolor", self.tp_color)
        self.root.configure(bg=self.tp_color)

        # Make click-through using Win32 API
        try:
            import ctypes
            from ctypes import wintypes
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            # WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_TOPMOST
            WS_EX_TRANSPARENT = 0x00000020
            WS_EX_LAYERED = 0x00080000
            WS_EX_TOPMOST = 0x00000008
            ex_style = ctypes.windll.user32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE = -20
            ctypes.windll.user32.SetWindowLongW(hwnd, -20, ex_style | WS_EX_TRANSPARENT | WS_EX_LAYERED)
        except Exception:
            pass  # non-critical

        self.canvas = tk.Canvas(self.root, bg=self.tp_color,
            highlightthickness=0, borderwidth=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.active = True

    def hide(self):
        self.active = False
        if self.canvas:
            self.canvas.delete("all")
        try:
            self.root.withdraw()
        except Exception:
            pass

    def show(self):
        if self.active:
            try:
                self.root.deiconify()
                self.root.lift()
            except Exception:
                pass

    def draw_translations(self, line_items):
        """
        line_items: list of {text, x, y, w, h, translated}
        Draw translated text over each region, auto-sizing font
        """
        if not self.canvas or not self.active:
            return

        self.canvas.delete("all")
        self.items = []

        for item in line_items:
            x, y, w, h = item["x"], item["y"], item["w"], item["h"]
            translated = item.get("translated", item["text"])

            if not translated or len(translated) < 1:
                continue

            # Auto-size font to fit width
            font_size = self._fit_font(translated, w, h)
            font = ("Microsoft YaHei", font_size, "bold")

            # Draw background rectangle
            pad = 3
            self.canvas.create_rectangle(
                x - pad, y - pad,
                x + w + pad, y + h + pad,
                fill=self.bg_box, outline="", stipple=""
            )

            # Draw translated text
            self.canvas.create_text(
                x + w / 2, y + h / 2,
                text=translated,
                font=font,
                fill=self.fg_text,
                anchor="center",
                justify="center"
            )

            self.items.append(item)

        try:
            self.root.deiconify()
            self.root.lift()
        except Exception:
            pass
        self.root.update_idletasks()

    def _fit_font(self, text, max_w, max_h):
        """Find best font size to fit text in the given width/height"""
        min_sz = CONFIG["min_font_size"]
        max_sz = CONFIG["max_font_size"]

        best = min_sz
        for sz in range(max_sz, min_sz - 1, -1):
            f = ("Microsoft YaHei", sz, "bold")
            # Use tkfont to measure
            try:
                ft = tkfont.Font(family="Microsoft YaHei", size=sz, weight="bold")
                tw = ft.measure(text)
                th = ft.metrics("linespace")
            except Exception:
                # Fallback: estimate
                tw = len(text) * sz * 0.75
                th = sz * 1.4

            if tw <= max_w * 2 and th <= max_h * 3:
                best = sz
                break

        return best

    def destroy(self):
        self.active = False
        try:
            self.root.destroy()
        except Exception:
            pass


# ---------- Status Mini-Window ----------
class StatusWindow:
    """Tiny status bar showing current state"""

    def __init__(self):
        self.root = tk.Tk()
        self.root.title("翻译状态")
        self.root.geometry("260x30+10+10")
        self.root.attributes("-topmost", True)
        self.root.resizable(False, False)
        self.root.configure(bg="#1e1e2e")

        self.label = tk.Label(self.root, text="就绪 | F8翻译 F7显隐 F9自动 F10清空",
            font=("Microsoft YaHei", 8), fg="#89b4fa", bg="#1e1e2e")
        self.label.pack(fill=tk.BOTH, expand=True, padx=8, pady=4)

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def set_status(self, text):
        try:
            self.label.config(text=text)
        except Exception:
            pass

    def _on_close(self):
        pass  # handled by main app

    def run(self):
        self.root.mainloop()


# ---------- App Controller ----------
class App:
    def __init__(self):
        self.capturer = ScreenCapturer(CONFIG["window_title"])
        self.ocr = WindowsOCREngine(CONFIG["ocr_lang"])
        self.translator = TranslationEngine()
        self.overlay = GameOverlay()
        self.status = None  # created in run()
        self.running = True
        self.auto_mode = False
        self.overlay_visible = True

    def do_translate(self):
        """One-shot: capture → OCR → translate → overlay"""
        self._set_status("扫描中...")

        win = self.capturer.find_game_window()
        if not win:
            self._set_status("找不到游戏窗口！")
            return

        rect = win["rect"]
        gw = rect[2] - rect[0]
        gh = rect[3] - rect[1]

        # Setup overlay if needed
        if self.overlay_visible and (not self.overlay.active or self.overlay.game_rect != rect):
            self.overlay.setup(rect)

        # Capture
        try:
            img_path = self.capturer.capture_to_file(rect)
        except Exception as e:
            self._set_status(f"截图失败: {e}")
            return

        # OCR with boxes
        try:
            lines = self.ocr.recognize_with_boxes(img_path)
        except Exception as e:
            lines = []
        finally:
            try:
                os.unlink(img_path)
            except Exception:
                pass

        if not lines:
            self._set_status("没检测到文字")
            return

        # Translate each line
        for item in lines:
            item["translated"] = self.translator.translate(item["text"])

        # Draw overlay
        if self.overlay_visible:
            self.overlay.draw_translations(lines)

        self._set_status(f"已翻译 {len(lines)} 行  {time.strftime('%H:%M:%S')}")

    def do_clear(self):
        """Remove overlay text"""
        if self.overlay.canvas:
            self.overlay.canvas.delete("all")
        self._set_status("已清空")

    def toggle_overlay(self):
        self.overlay_visible = not self.overlay_visible
        if self.overlay_visible:
            self.overlay.show()
            self._set_status("覆盖层: 显示")
        else:
            self.overlay.hide()
            self._set_status("覆盖层: 隐藏")

    def toggle_auto(self):
        self.auto_mode = not self.auto_mode
        if self.auto_mode:
            self._set_status(f"自动模式 ON ({CONFIG['auto_interval']}s)")
        else:
            self._set_status("自动模式 OFF")

    def auto_loop(self):
        last_hash = ""
        while self.running:
            if self.auto_mode:
                try:
                    win = self.capturer.find_game_window()
                    if win:
                        rect = win["rect"]
                        img_path = self.capturer.capture_to_file(rect)
                        lines = self.ocr.recognize_with_boxes(img_path)
                        os.unlink(img_path)

                        if lines:
                            h = hash(str(lines))
                            if h != last_hash:
                                last_hash = h
                                for item in lines:
                                    item["translated"] = self.translator.translate(item["text"])
                                if self.overlay_visible:
                                    if not self.overlay.active or self.overlay.game_rect != rect:
                                        self.overlay.setup(rect)
                                    self.overlay.draw_translations(lines)
                except Exception:
                    pass
            time.sleep(CONFIG["auto_interval"])

    def _set_status(self, text):
        if self.status:
            self.status.set_status(text)

    def start_hotkeys(self):
        def on_press(key):
            try:
                if key == HOTKEY_TRANSLATE:
                    self.do_translate()
                elif key == HOTKEY_AUTO:
                    self.toggle_auto()
                elif key == HOTKEY_CLEAR:
                    self.do_clear()
                elif key == HOTKEY_TOGGLE_OVERLAY:
                    self.toggle_overlay()
            except Exception as e:
                print(f"Hotkey error: {e}")

        def listen():
            with keyboard.Listener(on_press=on_press) as l:
                l.join()
        t = threading.Thread(target=listen, daemon=True)
        t.start()

    def start_auto(self):
        t = threading.Thread(target=self.auto_loop, daemon=True)
        t.start()

    def run(self):
        print(r"""
  ╔══════════════════════════════════════════╗
  ║  沙丘2000 机翻工具 — 覆盖版             ║
  ╚══════════════════════════════════════════╝

  快捷键:
    F7 = 显示/隐藏覆盖层
    F8 = 翻译当前画面
    F9 = 自动模式 开/关
    F10 = 清空覆盖文字

  使用:
    1. 打开 Dune 2000（窗口模式效果最佳）
    2. 双击 启动翻译器.bat
    3. 按 F8 翻译当前画面
    4. 译文直接覆盖在原文上
""")

        # Verify
        print("[1/3] 检查 OCR...")
        try:
            tmp = self.capturer.capture_to_file()
            text = self.ocr.recognize_plain(tmp)
            os.unlink(tmp)
            print(f"  OCR OK ({len(text)} chars)")
        except Exception as e:
            print(f"  OCR FAIL: {e}"); return

        print("[2/3] 检查翻译...")
        try:
            r = self.translator.translate("hello")
            print(f"  翻译 OK ('hello' -> '{r}')")
        except Exception as e:
            print(f"  翻译 FAIL: {e}"); return

        print("[3/3] 启动热键监听...")
        self.start_hotkeys()
        self.start_auto()

        print("\n  ✓ 就绪！打开游戏后按 F8 开始\n")

        # Status bar window
        self.status = StatusWindow()
        self.status.set_status("就绪 | F7显隐 F8翻译 F9自动 F10清空")

        try:
            self.status.run()
        except KeyboardInterrupt:
            pass
        finally:
            self.running = False
            self.overlay.destroy()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    App().run()
