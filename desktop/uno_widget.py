"""
Ambient Top-Right Hanging Uno Desktop Widget (Windows/macOS/Linux, pure stdlib tkinter).
- COMPLETELY HIDDEN (0 pixels on screen!) when Uno is IDLE, SLEEPY, or OFFLINE.
- Appears & smoothly drops down upside-down on a thread from the top-right corner
  ONLY when activated (LISTENING, THINKING, DISPATCHING, MONITORING, ALERT, CONCERNED, HAPPY,
  active jobs, or pending approvals).
- When Uno sleeps ("Uno go to sleep" or 3-min idle), it smoothly retracts up and hides completely!
- Click mascot -> opens quick-command bar | Right-click -> closes widget.
"""
from __future__ import annotations

import json
import math
import threading
import tkinter as tk
import urllib.request
import webbrowser

SERVER = "http://127.0.0.1:8787"
TRANSPARENT = "#010203"

MOOD_COLORS = {
    "IDLE": "#38bdf8",
    "LISTENING": "#22d3ee",
    "THINKING": "#a78bfa",
    "DISPATCHING": "#818cf8",
    "MONITORING": "#34d399",
    "HAPPY": "#4ade80",
    "ALERT": "#fbbf24",
    "CONCERNED": "#f87171",
    "SLEEPY": "#64748b",
    "OFFLINE": "#475569",
}

ACTIVE_MOODS = {"LISTENING", "THINKING", "DISPATCHING", "MONITORING", "ALERT", "CONCERNED", "HAPPY"}


class HangingUnoWidget:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("Uno")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=TRANSPARENT)
        try:
            self.root.attributes("-transparentcolor", TRANSPARENT)
        except tk.TclError:
            pass

        self.w = 108
        self.h = 160
        sw = self.root.winfo_screenwidth()
        self.root.geometry(f"{self.w}x{self.h}+{sw - self.w - 14}+0")

        self.canvas = tk.Canvas(self.root, width=self.w, height=self.h, bg=TRANSPARENT, highlightthickness=0)
        self.canvas.pack()
        self.canvas.bind("<Button-1>", lambda _: self.toggle_drawer())
        self.canvas.bind("<Button-3>", lambda _: self.root.destroy())

        self.mood = "SLEEPY"
        self.caption = "Uno sleeping"
        self.active_jobs = 0
        self.pending_approvals = 0
        self.angle = 0.0
        self.drop_y = -40.0
        self.visible = False
        self.drawer: tk.Toplevel | None = None

        # Start completely hidden until Uno is activated!
        self.root.withdraw()

        self._poll_loop()
        self._animate()

    def _should_show(self) -> bool:
        drawer_open = bool(self.drawer and self.drawer.winfo_exists())
        return drawer_open or self.mood in ACTIVE_MOODS or self.active_jobs > 0 or self.pending_approvals > 0

    def _poll_loop(self) -> None:
        def worker() -> None:
            try:
                with urllib.request.urlopen(f"{SERVER}/api/state", timeout=2.0) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                comp = data["companion"]
                self.mood = comp["mood"]
                self.caption = comp["caption"]
                self.active_jobs = comp.get("active_jobs", 0)
                self.pending_approvals = comp.get("pending_approvals", 0)
            except Exception:
                self.mood = "OFFLINE"
                self.caption = "Uno offline"
                self.active_jobs = 0
                self.pending_approvals = 0

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(800, self._poll_loop)

    def _animate(self) -> None:
        show = self._should_show()
        target_y = 84.0 if show else -45.0
        self.drop_y += (target_y - self.drop_y) * 0.2

        if show and not self.visible:
            self.visible = True
            self.root.deiconify()
            self.root.attributes("-topmost", True)
        elif not show and self.visible and self.drop_y < -25.0:
            self.visible = False
            self.root.withdraw()

        if self.visible:
            self.angle += 0.09
            sway_x = math.sin(self.angle) * 7.5
            cx = self.w / 2 + sway_x
            cy = self.drop_y
            color = MOOD_COLORS.get(self.mood, "#38bdf8")

            self.canvas.delete("all")
            # Hanging thread anchored straight to top edge of screen
            self.canvas.create_line(self.w / 2, 0, cx, cy - 22, fill="#cbd5e1", width=2)
            # Tucked little legs gripping the thread
            self.canvas.create_line(cx - 5, cy - 30, cx, cy - 42, fill=color, width=3, capstyle="round")
            self.canvas.create_line(cx + 5, cy - 30, cx, cy - 42, fill=color, width=3, capstyle="round")
            # Compact torso
            self.canvas.create_oval(cx - 10, cy - 34, cx + 10, cy - 16, fill="#1e293b", outline=color, width=2)
            # Head / mask silhouette
            self.canvas.create_oval(cx - 21, cy - 20, cx + 21, cy + 20, fill="#111827", outline=color, width=3)
            self.canvas.create_oval(cx - 3, cy - 20, cx + 3, cy - 14, fill=color, outline="")

            if self.mood == "ALERT":
                self.canvas.create_polygon(cx - 14, cy - 1, cx - 4, cy + 2, cx - 8, cy + 10, fill=color, outline="")
                self.canvas.create_polygon(cx + 14, cy - 1, cx + 4, cy + 2, cx + 8, cy + 10, fill=color, outline="")
            elif self.mood == "CONCERNED":
                self.canvas.create_line(cx - 12, cy + 6, cx - 4, cy + 1, fill=color, width=3, capstyle="round")
                self.canvas.create_line(cx + 4, cy + 1, cx + 12, cy + 6, fill=color, width=3, capstyle="round")
            else:
                self.canvas.create_polygon(cx - 13, cy + 1, cx - 3, cy + 5, cx - 9, cy + 10, fill=color, outline="")
                self.canvas.create_polygon(cx + 13, cy + 1, cx + 3, cy + 5, cx + 9, cy + 10, fill=color, outline="")

            label = self.mood[:8]
            if self.pending_approvals:
                label = f"! {self.pending_approvals} APR"
            elif self.active_jobs:
                label = f"{self.active_jobs} RUN"
            self.canvas.create_rectangle(cx - 34, cy + 25, cx + 34, cy + 42, fill="#0b0f17", outline=color, width=1)
            self.canvas.create_text(cx, cy + 33, text=label, fill="#e6edf7", font=("Segoe UI", 8, "bold"))

        self.root.after(45, self._animate)

    def toggle_drawer(self) -> None:
        if self.drawer and self.drawer.winfo_exists():
            self.drawer.destroy()
            self.drawer = None
            return
        d = tk.Toplevel(self.root)
        self.drawer = d
        d.title("Uno Quick Bar")
        d.attributes("-topmost", True)
        d.configure(bg="#0b0f17")
        sw = self.root.winfo_screenwidth()
        d.geometry(f"320x138+{sw - 335}+164")

        status = tk.Label(d, text=self.caption, bg="#0b0f17", fg="#94a3b8", font=("Segoe UI", 9))
        status.pack(anchor="w", padx=10, pady=(8, 4))

        entry = tk.Entry(d, bg="#131926", fg="#e6edf7", insertbackground="#38bdf8", font=("Segoe UI", 10), relief="flat")
        entry.pack(fill="x", padx=10, ipady=6)
        entry.focus_set()

        def send(_=None) -> None:
            text = entry.get().strip()
            if not text:
                return
            entry.delete(0, "end")
            status.config(text="Thinking...")

            def call() -> None:
                try:
                    req = urllib.request.Request(
                        f"{SERVER}/api/chat",
                        data=json.dumps({"text": text}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=45) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    d.after(0, lambda: status.config(text=data["reply"][:72]))
                except Exception as exc:
                    d.after(0, lambda: status.config(text=f"Error: {exc}"))

            threading.Thread(target=call, daemon=True).start()

        entry.bind("<Return>", send)

        btn_row = tk.Frame(d, bg="#0b0f17")
        btn_row.pack(fill="x", padx=10, pady=8)
        tk.Button(btn_row, text="Send", command=send, bg="#38bdf8", fg="#04101d", relief="flat", padx=10).pack(side="left")
        tk.Button(btn_row, text="Open UI", command=lambda: webbrowser.open(SERVER), bg="#1e293b", fg="#e6edf7", relief="flat", padx=8).pack(side="left", padx=6)
        tk.Button(btn_row, text="Sleep", command=lambda: self._sleep_now(d), bg="#1e293b", fg="#94a3b8", relief="flat", padx=8).pack(side="right")

    def _sleep_now(self, drawer: tk.Toplevel) -> None:
        def call() -> None:
            try:
                req = urllib.request.Request(
                    f"{SERVER}/api/chat",
                    data=json.dumps({"text": "Uno go to sleep"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                urllib.request.urlopen(req, timeout=5)
            except Exception:
                pass
        threading.Thread(target=call, daemon=True).start()
        drawer.destroy()

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    HangingUnoWidget().run()
