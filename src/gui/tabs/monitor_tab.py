# Monitor page: live ping loop with a rolling latency chart, live metrics and an event log
from collections import deque

import customtkinter as ctk

from core.monitor import Monitor
from gui.charts import embed_figure, refresh_canvas, show_empty, style_axes
from gui.tabs.base_tab import BaseTab
from gui.widgets import MUTED_TEXT, make_card, make_empty_state, make_table
from gui.worker import run_in_background

# (column key, heading text, width in pixels) for the event log
LOG_COLUMNS = (
    ("time", "Time", 90),
    ("ip", "IP Address", 130),
    ("event", "Event", 150),
    ("details", "Details", 420),
)

# (card key, label) for the live metric cards
CARDS = (
    ("status", "Status"),
    ("online", "Online Devices"),
    ("latency", "Live Avg Latency"),
    ("health", "Live Health Score"),
)

# seconds between monitoring cycles the user can choose from
INTERVALS = ("3s", "5s", "10s", "30s")
DEFAULT_INTERVAL = "5s"

# samples kept for the live chart (30 samples at 5 s = the last 2.5 minutes)
HISTORY_SIZE = 30
# newest log rows kept; older ones are dropped
MAX_LOG_ROWS = 100
# x-axis time labels shown at most, so they never overlap
MAX_TIME_LABELS = 6

# alert thresholds: above these a reachable device counts as degraded
HIGH_LATENCY_MS = 150
HIGH_LOSS_PERCENT = 20

# (light, dark) colors shared with the chart palette in gui/charts.py
GREEN_TEXT = ("#1A7F4B", "#5BD69A")
AMBER_TEXT = ("#B45309", "#F5B041")
RED_TEXT = ("#C0392B", "#E05A5A")
RED_HOVER = ("#A93226", "#C94C4C")
HEALTH_TEXT = {"Excellent": GREEN_TEXT, "Good": GREEN_TEXT, "Fair": AMBER_TEXT, "Poor": RED_TEXT}
ACCENT = ("#1F6AA5", "#3B8ED0")
SECONDARY_HOVER = ("#DCE2EA", "#303136")

CHART_TITLE = "Average network latency"
IDLE_CHART_TEXT = "Click Start Monitoring to track live latency"
WAITING_CHART_TEXT = "Waiting for latency data..."
NO_DEVICES_TEXT = "Run Network Discovery first before starting live monitoring."


# picks one color per (light, dark) pair for the current mode; ttk tags cannot switch automatically
def mode_color(pair):
    return pair[1] if ctk.get_appearance_mode() == "Dark" else pair[0]


# True when a reachable device is slow or losing packets
def is_degraded(device):
    if device.get("status") != "up":
        return False
    latency = device.get("avg_latency")
    return (latency is not None and latency > HIGH_LATENCY_MS) or device.get("packet_loss", 0) > HIGH_LOSS_PERCENT


# short description of why a device counts as degraded
def degraded_details(device):
    parts = []
    latency = device.get("avg_latency")
    if latency is not None and latency > HIGH_LATENCY_MS:
        parts.append(f"avg latency {latency:.1f} ms (> {HIGH_LATENCY_MS} ms)")
    if device.get("packet_loss", 0) > HIGH_LOSS_PERCENT:
        parts.append(f"packet loss {device['packet_loss']:.1f}% (> {HIGH_LOSS_PERCENT}%)")
    return ", ".join(parts)


# pings the discovered devices on an interval and shows live latency, health and events
class MonitorTab(BaseTab):
    title = "Monitor"
    description = "Real-time monitoring and new-device alerts"

    # builds the control bar, metric cards, live chart and event log
    def build(self):
        self.monitor = None
        # (timestamp, avg_latency, health_score) per sample, oldest first
        self.history = deque(maxlen=HISTORY_SIZE)
        self.sample_count = 0
        # ip -> last known "up"/"down", and ips currently flagged as degraded
        self.previous_status = {}
        self.degraded = set()
        self.build_controls()
        self.build_cards()
        self.build_content()
        self.show_idle()

    # start/stop toggle, interval selector, clear button and live status text
    def build_controls(self):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(0, 12))
        self.toggle_button = ctk.CTkButton(row, text="Start Monitoring", width=150, height=34,
                                           command=self.toggle_monitoring)
        self.toggle_button.pack(side="left")
        # remember the theme's primary colors so the button can switch back after stopping
        self.primary_color = self.toggle_button.cget("fg_color")
        self.primary_hover = self.toggle_button.cget("hover_color")

        ctk.CTkLabel(row, text="Interval", text_color=MUTED_TEXT).pack(side="left", padx=(16, 6))
        self.interval_selector = ctk.CTkSegmentedButton(row, values=list(INTERVALS), width=160, height=30)
        self.interval_selector.set(DEFAULT_INTERVAL)
        self.interval_selector.pack(side="left")

        ctk.CTkButton(row, text="Clear Log", width=100, height=34, fg_color="transparent", border_width=1,
                      border_color=ACCENT, text_color=ACCENT, hover_color=SECONDARY_HOVER,
                      command=self.clear_log).pack(side="left", padx=(16, 0))

        self.status_label = ctk.CTkLabel(row, text="Idle", text_color=MUTED_TEXT, anchor="e")
        self.status_label.pack(side="right")

    # compact row of live metric cards
    def build_cards(self):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=16)
        self.cards = {}
        for index, (key, label) in enumerate(CARDS):
            card = make_card(row)
            card.pack(side="left", fill="x", expand=True, padx=(0 if index == 0 else 8, 0))
            ctk.CTkLabel(card, text=label, text_color=MUTED_TEXT, font=ctk.CTkFont(size=12)).pack(anchor="w", padx=14, pady=(8, 0))
            value = ctk.CTkLabel(card, text="\u2014", font=ctk.CTkFont(size=16, weight="bold"))
            value.pack(anchor="w", padx=14)
            detail = ctk.CTkLabel(card, text="", text_color=MUTED_TEXT, font=ctk.CTkFont(size=11))
            detail.pack(anchor="w", padx=14, pady=(0, 8))
            self.cards[key] = (value, detail)
        self.default_value_color = self.cards["status"][0].cget("text_color")

    # live chart on top, event log below, sharing the remaining height
    def build_content(self):
        content = ctk.CTkFrame(self, fg_color="transparent")
        content.pack(fill="both", expand=True, padx=16, pady=12)
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(0, weight=1, uniform="content")
        content.grid_rowconfigure(1, weight=1, uniform="content")

        chart_card = make_card(content)
        chart_card.grid(row=0, column=0, sticky="nsew")
        self.fig, self.ax, self.canvas = embed_figure(chart_card, figsize=(5, 2.2))

        frame, self.log_table = make_table(content, LOG_COLUMNS, height=5)
        frame.grid(row=1, column=0, sticky="nsew", pady=(12, 0))
        self.empty_state = make_empty_state(frame, "No monitoring events yet.")
        self.log_table.tag_configure("offline", foreground=mode_color(RED_TEXT))
        self.log_table.tag_configure("online", foreground=mode_color(GREEN_TEXT))
        self.log_table.tag_configure("warning", foreground=mode_color(AMBER_TEXT))

    # sets the big value and small detail text of one card
    def set_card(self, key, value, detail="", value_color=None):
        value_label, detail_label = self.cards[key]
        value_label.configure(text=value, text_color=value_color or self.default_value_color)
        detail_label.configure(text=detail)

    @property
    def running(self):
        return self.monitor is not None

    # ---- start / stop ----

    # starts or stops the monitoring loop
    def toggle_monitoring(self):
        if self.running:
            self.stop_monitoring()
        else:
            self.start_monitoring()

    # starts pinging the shared device list every interval in a background thread
    def start_monitoring(self):
        devices = self.app.devices
        if not devices:
            self.status_label.configure(text=NO_DEVICES_TEXT, text_color=mode_color(AMBER_TEXT))
            self.app.set_status(NO_DEVICES_TEXT)
            return
        interval = int(self.interval_selector.get().rstrip("s"))
        # the first sample sets the baseline, so state changes are only logged after it
        self.previous_status = {}
        self.degraded = set()
        monitor = Monitor(devices, interval=interval)
        # the callback runs on the monitor thread; self.after hands each snapshot to the gui thread,
        # and the monitor is passed along so snapshots from an already stopped monitor are ignored
        monitor.on_update = lambda snapshot: self.after(0, self._on_snapshot, monitor, snapshot)
        self.monitor = monitor
        monitor.start()

        self.toggle_button.configure(text="Stop Monitoring", fg_color=RED_TEXT, hover_color=RED_HOVER)
        self.interval_selector.configure(state="disabled")
        self.status_label.configure(text=f"Monitoring (every {interval}s) \u2022 Waiting for first sample...",
                                    text_color=mode_color(GREEN_TEXT))
        self.set_card("status", "Active", self.samples_text())
        self.log_event("Monitoring Started", details=f"{len(devices)} devices, every {interval}s")
        if not self.history:
            self.draw_chart()
        self.app.set_status(f"Live monitoring started for {len(devices)} devices")

    # stops the loop; the thread is joined in the background so the window never stalls
    def stop_monitoring(self):
        monitor = self.monitor
        self.monitor = None
        run_in_background(self, monitor.stop)
        self.toggle_button.configure(text="Start Monitoring", fg_color=self.primary_color,
                                     hover_color=self.primary_hover)
        self.interval_selector.configure(state="normal")
        self.status_label.configure(text="Idle", text_color=MUTED_TEXT)
        self.set_card("status", "Stopped", self.samples_text())
        self.log_event("Monitoring Stopped", details=f"{self.sample_count} samples collected")
        if not self.history:
            self.draw_chart()
        self.app.set_status("Live monitoring stopped")

    # ---- snapshots ----

    # handles one monitoring cycle on the gui thread
    def _on_snapshot(self, monitor, snapshot):
        # ignore a late snapshot from a monitor that was stopped meanwhile
        if monitor is not self.monitor:
            return
        devices = snapshot["devices"]
        summary = snapshot["summary"]
        self.sample_count += 1
        self.history.append((snapshot["timestamp"], summary["avg_latency"], snapshot["health_score"]))
        self.detect_events(devices, snapshot["timestamp"])
        self.update_cards(summary)
        self.draw_chart()

        interval = monitor.interval
        self.status_label.configure(text=f"Monitoring (every {interval}s) \u2022 Last update {snapshot['timestamp']}")
        self.app.set_status(f"Live monitor: {summary['online_count']}/{summary['total_devices']} online, "
                            f"health {summary['health_score']}/100")
        # share the fresh latency/loss with the other pages (dashboard, connectivity);
        # skipped if a new discovery scan replaced the list while this cycle was running
        if devices is self.app.devices:
            self.app.broadcast("on_devices_updated", devices)

    # compares each device with the previous sample and logs state changes and alerts
    def detect_events(self, devices, timestamp):
        baseline = not self.previous_status
        for device in devices:
            ip = device["ip"]
            status = device.get("status")
            previous = self.previous_status.get(ip)
            if not baseline and previous is not None and previous != status:
                if status == "down":
                    self.log_event("Device Offline", ip, "Stopped replying to ping", "offline", timestamp)
                else:
                    latency = device.get("avg_latency")
                    details = "Replying again" + (f", {latency:.1f} ms" if latency is not None else "")
                    self.log_event("Device Online", ip, details, "online", timestamp)
            self.previous_status[ip] = status

            # alert once when a device becomes slow/lossy, and again only after it recovers
            if is_degraded(device):
                if ip not in self.degraded:
                    self.degraded.add(ip)
                    latency = device.get("avg_latency")
                    event = "High Latency" if latency is not None and latency > HIGH_LATENCY_MS else "Packet Loss"
                    self.log_event(event, ip, degraded_details(device), "warning", timestamp)
            else:
                self.degraded.discard(ip)

        if baseline:
            online = sum(1 for device in devices if device.get("status") == "up")
            self.log_event("First Sample", details=f"{online} of {len(devices)} devices online", time=timestamp)

    # fills the live metric cards from a snapshot summary
    def update_cards(self, summary):
        self.set_card("status", "Active" if self.running else "Stopped", self.samples_text())
        self.set_card("online", f"{summary['online_count']} / {summary['total_devices']}",
                      f"{summary['offline_count']} offline" if summary["offline_count"] else "All reachable")
        if summary["avg_latency"] is None:
            self.set_card("latency", "\u2014", "No replies")
        else:
            self.set_card("latency", f"{summary['avg_latency']:.1f} ms", f"Max {summary['max_latency']:.1f} ms")
        self.set_card("health", f"{summary['health_score']} / 100", summary["health_label"],
                      value_color=HEALTH_TEXT[summary["health_label"]])

    # e.g. "12 samples"
    def samples_text(self):
        return f"{self.sample_count} sample" + ("" if self.sample_count == 1 else "s")

    # ---- chart ----

    # line chart of average latency over the rolling history, with a soft area fill
    def draw_chart(self):
        points = [(i, latency) for i, (_time, latency, _score) in enumerate(self.history) if latency is not None]
        if not points:
            show_empty(self.fig, self.ax, WAITING_CHART_TEXT if self.running else IDLE_CHART_TEXT, title=CHART_TITLE)
            refresh_canvas(self.canvas)
            return

        self.ax.clear()
        colors = style_axes(self.fig, self.ax, title=CHART_TITLE, ylabel="Latency (ms)")
        # samples with no replies are drawn as gaps (nan) instead of dropping to zero
        x = list(range(len(self.history)))
        y = [latency if latency is not None else float("nan") for _time, latency, _score in self.history]
        self.ax.plot(x, y, color=colors["accent"], linewidth=2, marker="o", markersize=4)
        self.ax.fill_between(x, y, color=colors["accent"], alpha=0.15)

        # a handful of evenly spaced time labels so they never overlap
        step = max(1, -(-len(x) // MAX_TIME_LABELS))
        ticks = x[::step]
        if ticks[-1] != x[-1]:
            ticks.append(x[-1])
        self.ax.set_xticks(ticks)
        self.ax.set_xticklabels([self.history[i][0] for i in ticks])
        self.ax.set_xlim(-0.5, max(len(x) - 0.5, 1))
        top = max(latency for _i, latency in points)
        self.ax.set_ylim(0, max(top * 1.25, 5))
        refresh_canvas(self.canvas)

    # ---- event log ----

    # adds a row to the top of the event log and trims it to the newest MAX_LOG_ROWS
    def log_event(self, event, ip="\u2014", details="", tag="", time=None):
        from datetime import datetime
        time = time or datetime.now().strftime("%H:%M:%S")
        self.log_table.insert("", 0, values=(time, ip, event, details), tags=(tag,) if tag else ())
        rows = self.log_table.get_children()
        if len(rows) > MAX_LOG_ROWS:
            self.log_table.delete(*rows[MAX_LOG_ROWS:])
        self.empty_state.place_forget()

    # resets the chart history and event log; monitoring itself keeps running
    def clear_log(self):
        self.history.clear()
        self.sample_count = 0
        self.log_table.delete(*self.log_table.get_children())
        self.empty_state.place(relx=0.5, rely=0.5, anchor="center")
        self.set_card("status", "Active" if self.running else "Stopped", self.samples_text())
        self.draw_chart()

    # ---- idle state and cross-tab sync ----

    # resets cards and chart to their not-monitoring look
    def show_idle(self):
        self.set_card("status", "Stopped", self.samples_text())
        self.preview_devices(self.app.devices)
        self.set_card("latency", "\u2014", "Not monitoring")
        self.set_card("health", "\u2014", "Not monitoring")
        self.empty_state.place(relx=0.5, rely=0.5, anchor="center")
        self.draw_chart()

    # online count from the shared list while the monitor is not running
    def preview_devices(self, devices):
        if devices:
            online = sum(1 for device in devices if device.get("status") == "up")
            self.set_card("online", f"{online} / {len(devices)}", "From last scan or ping")
        else:
            self.set_card("online", "\u2014", "No devices yet")

    # called whenever any page updates the shared device list
    def on_devices_updated(self, devices):
        if not self.running:
            self.preview_devices(devices)
            return
        # never restart the loop here (this tab's own broadcasts land here too); only follow a
        # brand-new list from discovery, which the monitor picks up on its next cycle
        if devices is not self.monitor.devices:
            self.monitor.devices = devices
            self.previous_status = {}
            self.degraded = set()
            self.log_event("Device List Updated", details=f"Now monitoring {len(devices)} devices")
