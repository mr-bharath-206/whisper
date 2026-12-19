"""Floating desktop input panel for the assistant."""
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path

from PIL import Image, ImageTk


def rounded_rect(canvas, x1, y1, x2, y2, radius, **style):
    """Draw a smooth rounded surface on a Tk canvas."""
    r = min(radius, (x2 - x1) / 2, (y2 - y1) / 2)
    points = (x1+r, y1, x2-r, y1, x2, y1, x2, y1+r,
              x2, y2-r, x2, y2, x2-r, y2, x1+r, y2,
              x1, y2, x1, y2-r, x1, y1+r, x1, y1)
    return canvas.create_polygon(points, smooth=True, splinesteps=32, **style)


def run_panel(voice, planner, handle_command, close_session):
    root = tk.Tk()
    root.title("Buddy")
    # iOS dark materials: grouped background, tertiary fill, system blue.
    surface = "#1C1C1E"
    field_bg = "#2C2C2E"
    hairline = "#3A3A3C"
    accent = "#0A84FF"
    label = "#FFFFFF"
    secondary = "#8E8E93"
    transparent = "#010203"
    root.configure(bg=transparent)
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    if os.name == "nt":
        root.attributes("-transparentcolor", transparent)
    scale = max(1.0, root.winfo_fpixels("1i") / 96)
    width = min(int(560 * scale), root.winfo_screenwidth() - 24)
    height = int(124 * scale)
    x = (root.winfo_screenwidth() - width) // 2
    y = root.winfo_screenheight() - height - int(52 * scale)
    root.geometry(f"{width}x{height}+{x}+{y}")

    commands = queue.Queue()
    events = queue.Queue()
    stopping = threading.Event()
    recording = threading.Event()
    cancel_recording = threading.Event()
    session = {"browser": None}
    frame = None
    if os.name == "nt":
        frame = subprocess.Popen(
            [sys.executable, "-m", "whisper_telugu.indicator", str(os.getpid()), "--frame-only"],
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

    shell = tk.Canvas(root, bg=transparent, highlightthickness=0)
    shell.pack(fill="both", expand=True)
    rounded_rect(shell, 1, 1, width-1, height-1, 32*scale,
                 fill=hairline, outline="")
    rounded_rect(shell, 2, 2, width-2, height-2, 31*scale,
                 fill=surface, outline="")
    panel = tk.Frame(shell, bg=surface)
    shell.create_window(width/2, height/2, window=panel,
                        width=width-int(24*scale), height=height-int(18*scale))
    header = tk.Frame(panel, bg=surface)
    header.pack(fill="x", padx=14, pady=(6, 0))
    status = tk.StringVar(value="Buddy · Ready")
    tk.Label(header, text="●", bg=surface, fg="#30D158",
             font=("Segoe UI", 8)).pack(side="left", padx=(2, 7))
    tk.Label(header, textvariable=status, bg=surface, fg=label,
             font=("Segoe UI Semibold", 11)).pack(side="left")
    tk.Button(header, text="×", command=lambda: shutdown(), bd=0, bg=surface,
              fg=secondary, activeforeground=label, activebackground=hairline,
              font=("Segoe UI", 14), cursor="hand2").pack(side="right")

    row = tk.Frame(panel, bg=surface)
    row.pack(fill="both", expand=True, padx=14, pady=(1, 9))
    field = tk.Canvas(row, bg=surface, highlightthickness=0)
    field.pack(side="left", fill="both", expand=True, padx=(0, 10))
    entry = tk.Entry(field, bg=field_bg, fg=label, insertbackground=accent,
                     relief="flat", font=("Segoe UI", 13))
    def resize_field(event):
        field.delete("surface")
        radius = max(12, (event.height - 8) / 2)
        rounded_rect(field, 1, 4, event.width-1, event.height-4, radius,
                     fill=field_bg, outline="", tags="surface")
        field.tag_lower("surface")
        field.coords("input", 16*scale, event.height/2)
        field.itemconfigure("input", width=max(30, event.width-32*scale))
    field.create_window(16*scale, 30*scale, window=entry, anchor="w", tags="input")
    field.bind("<Configure>", resize_field)
    placeholder = "Message Buddy…"
    showing_hint = True
    entry.configure(fg=secondary)
    entry.insert(0, placeholder)

    def clear_hint(_event=None):
        nonlocal showing_hint
        if showing_hint:
            entry.delete(0, "end")
            entry.configure(fg=label)
            showing_hint = False

    def restore_hint(_event=None):
        nonlocal showing_hint
        if not entry.get():
            showing_hint = True
            entry.configure(fg=secondary)
            entry.insert(0, placeholder)

    entry.bind("<FocusIn>", clear_hint)
    entry.bind("<FocusOut>", restore_hint)
    mic = tk.Canvas(row, width=int(58 * scale), height=int(58 * scale),
                    bg=surface, highlightthickness=0, cursor="hand2")
    mic.pack(side="right")
    orb = Image.open(Path(__file__).parent / "assets" / "buddy_orb.png").convert("RGBA")
    size = int(44 * scale)
    orb = ImageTk.PhotoImage(orb.resize((size, size), Image.Resampling.LANCZOS))
    c = int(29 * scale)
    ring = mic.create_oval(int(4 * scale), int(4 * scale), int(54 * scale), int(54 * scale),
                           fill=field_bg, outline=accent, width=2)
    mic.create_image(c, c, image=orb)

    def submit(_event=None):
        if showing_hint:
            return
        value = entry.get().strip()
        if value:
            entry.delete(0, "end")
            commands.put(value)
            events.put(("status", "Buddy · Working"))

    def capture():
        try:
            result = voice.listen_mic(stop_event=cancel_recording,
                                      on_level=lambda level: events.put(("level", level)),
                                      max_seconds=30)
            if result and not cancel_recording.is_set():
                events.put(("heard", result))
            else:
                events.put(("status", "Buddy · No speech detected"))
        except Exception as exc:
            events.put(("status", f"Microphone error: {exc}"))
        finally:
            recording.clear()
            events.put(("level", 0))

    def toggle_mic(_event=None):
        if recording.is_set():
            cancel_recording.set()
            return
        if voice.model is None:
            events.put(("status", "Voice model unavailable"))
            return
        cancel_recording.clear()
        recording.set()
        status.set("Buddy · Listening")
        threading.Thread(target=capture, daemon=True).start()

    def poll():
        if stopping.is_set():
            return
        try:
            while True:
                kind, value = events.get_nowait()
                if kind == "status":
                    status.set(str(value)[:75])
                elif kind == "heard":
                    status.set("Buddy · Working")
                    commands.put(value)
                elif kind == "level":
                    mic.itemconfigure(ring, outline="#FF453A" if recording.is_set() else accent)
        except queue.Empty:
            pass
        root.after(50, poll)

    original_say = voice.on_say
    voice.on_say = lambda message: (events.put(("status", "Buddy · " + message[:65])),
                                    original_say(message) if original_say else None)
    def next_input():
        events.put(("status", "Buddy · Waiting for your reply"))
        while not stopping.is_set():
            try:
                return commands.get(timeout=.2)
            except queue.Empty:
                pass
        return ""
    voice.listen = next_input

    def work():
        try:
            while not stopping.is_set():
                try:
                    command = commands.get(timeout=.2)
                except queue.Empty:
                    continue
                if command.lower() in ("exit", "quit", "stop", "ఆపు"):
                    events.put(("close", ""))
                    break
                try:
                    handle_command(voice, planner, command, session=session)
                except (RuntimeError, ValueError, OSError, KeyboardInterrupt) as exc:
                    voice.say(f"This task stopped. {exc}")
                events.put(("status", "Buddy · Ready"))
        finally:
            close_session(session)

    def shutdown():
        stopping.set()
        cancel_recording.set()
        if frame:
            frame.terminate()
        root.destroy()

    # Handle close requests on the UI thread.
    def poll_close():
        if stopping.is_set():
            return
        if not worker.is_alive():
            shutdown()
            return
        root.after(150, poll_close)

    entry.bind("<Return>", submit)
    mic.bind("<Button-1>", toggle_mic)
    root.bind("<Escape>", lambda _event: cancel_recording.set())
    root.protocol("WM_DELETE_WINDOW", shutdown)
    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    poll()
    poll_close()
    try:
        root.mainloop()
    finally:
        stopping.set()
        cancel_recording.set()
        if frame and frame.poll() is None:
            frame.terminate()
