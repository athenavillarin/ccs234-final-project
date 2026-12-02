# Dashboard page: executive overview with KPI cards, quick actions, availability donut and latency bars
from datetime import datetime

import customtkinter as ctk
from matplotlib.patches import Patch

from core.stats import summarize
from gui.charts import embed_figure, refresh_canvas, show_empty, style_axes
from gui.tabs.base_tab import BaseTab
from gui.widgets import MUTED_TEXT, make_card

# (card key, label) for the top KPI row
CARDS = (
    ("health", "Network Health"),
    ("active", "Active Devices"),
    ("latency", "Average Latency"),
    ("loss", "Packet Loss"),
)

# latency thresholds (ms) for horizontal bar colors
GOOD_LATENCY_MS = 50
FAIR_LATENCY_MS = 150
MAX_LATENCY_BARS = 8
MAX_LABEL_LEN = 16

# (light, dark) colors aligned with the chart palette in gui/charts.py
GREEN_TEXT = ("#1A7F4B", "#5BD69A")
ACCENT_TEXT = ("#1F6AA5", "#3B8ED0")
AMBER_TEXT = ("#B45309", "#F5B041")
RED_TEXT = ("#C0392B", "#E05A5A")
HEALTH_COLORS = {
    "Excellent": GREEN_TEXT,
    "Good": ACCENT_TEXT,
    "Fair": AMBER_TEXT,
    "Poor": RED_TEXT,
}
SECONDARY_HOVER = ("#DCE2EA", "#303136")

DONUT_TITLE = "Device availability"
BARS_TITLE = "Highest latency devices"


# True once a device has been pinged (has latency or failed a ping)
def has_ping_data(device):
    return device.get("avg_latency") is not None or device.get("status") == "down"


# picks hostname if available (truncated to fit), otherwise ip address
def short_device_label(device):
    name = (device.get("hostname") or "").strip()
    if not name:
        return device["ip"]
    return name if len(name) <= MAX_LABEL_LEN else name[: MAX_LABEL_LEN - 1] + "\u2026"


# executive overview of discovered devices, health score, availability and latency
class DashboardTab(BaseTab):
    title = "Dashboard"
    description = "Network health score, charts and live latency graph"

    # builds the KPI row, quick actions bar and two side-by-side chart cards
    def build(self):
        self.build_cards()
        self.build_actions()
        self.build_charts()
        self.refresh(self.app.devices, timestamp=None)

    # row of 4 equal-width KPI cards matching DiscoveryTab
    def build_cards(self):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=16)
        self.cards = {}
        for index, (key, label) in enumerate(CARDS):
            card = make_card(row)
            card.pack(side="left", fill="x", expand=True, padx=(0 if index == 0 else 8, 0))
            ctk.CTkLabel(card, text=label, text_color=MUTED_TEXT,
                         font=ctk.CTkFont(size=12)).pack(anchor="w", padx=14, pady=(10, 0))
            value = ctk.CTkLabel(card, text="\u2014", font=ctk.CTkFont(size=18, weight="bold"))
            value.pack(anchor="w", padx=14)
            detail = ctk.CTkLabel(card, text="", text_color=MUTED_TEXT, font=ctk.CTkFont(size=11))
            detail.pack(anchor="w", padx=14, pady=(0, 10))
            self.cards[key] = (value, detail)
        self.default_value_color = self.cards["active"][0].cget("text_color")

    # quick navigation buttons and last-updated timestamp
    def build_actions(self):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=12)

        ctk.CTkButton(row, text="Go to Discovery", width=140, height=34,
                      command=lambda: self.app.show_tab("Discovery")).pack(side="left")
        ctk.CTkButton(row, text="Run Connectivity Test", width=165, height=34,
                      fg_color="transparent", border_width=1, border_color=ACCENT_TEXT,
                      text_color=ACCENT_TEXT, hover_color=SECONDARY_HOVER,
                      command=lambda: self.app.show_tab("Connectivity")).pack(side="left", padx=(8, 0))
        ctk.CTkButton(row, text="Open Live Monitor", width=145, height=34,
                      fg_color="transparent", border_width=1, border_color=ACCENT_TEXT,
                      text_color=ACCENT_TEXT, hover_color=SECONDARY_HOVER,
                      command=lambda: self.app.show_tab("Monitor")).pack(side="left", padx=(8, 0))

        self.updated_label = ctk.CTkLabel(row, text="No scan data yet", text_color=MUTED_TEXT, anchor="e")
        self.updated_label.pack(side="right")

    # two side-by-side chart cards sharing remaining space equally
    def build_charts(self):
        grid = ctk.CTkFrame(self, fg_color="transparent")
        grid.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        grid.grid_columnconfigure(0, weight=1, uniform="charts")
        grid.grid_columnconfigure(1, weight=1, uniform="charts")
        grid.grid_rowconfigure(0, weight=1)

        left_card = make_card(grid)
        left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.donut_fig, self.donut_ax, self.donut_canvas = embed_figure(left_card, figsize=(4.5, 3.0))

        right_card = make_card(grid)
        right_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        self.bars_fig, self.bars_ax, self.bars_canvas = embed_figure(right_card, figsize=(4.5, 3.0))

    # sets value and detail text (and optional colors) on one KPI card
    def set_card(self, key, value, detail="", value_color=None, detail_color=None):
        value_label, detail_label = self.cards[key]
        value_label.configure(text=value, text_color=value_color or self.default_value_color)
        detail_label.configure(text=detail, text_color=detail_color or MUTED_TEXT)

    # refreshes KPI cards, timestamp label and both charts
    def refresh(self, devices, timestamp=None):
        self.update_cards(devices)
        self.draw_donut(devices)
        self.draw_latency_bars(devices)
        if timestamp:
            self.updated_label.configure(text=f"Updated {timestamp}")
        elif not devices:
            self.updated_label.configure(text="No scan data yet")

    # fills the 4 KPI cards from shared device records
    def update_cards(self, devices):
        if not devices:
            self.set_card("health", "\u2014", "No scan data yet")
            self.set_card("active", "\u2014", "No devices yet")
            self.set_card("latency", "\u2014", "Ping devices to measure")
            self.set_card("loss", "\u2014", "Across all devices")
            return

        online = sum(1 for d in devices if d.get("status") == "up")
        self.set_card("active", f"{online} / {len(devices)}", "Online devices")

        pinged = [d for d in devices if has_ping_data(d)]
        if not pinged:
            self.set_card("health", "\u2014", "Run Connectivity ping")
            self.set_card("latency", "\u2014", "Ping devices to measure")
            self.set_card("loss", "\u2014", "Across all devices")
            return

        summary = summarize(pinged)
        label = summary["health_label"]
        score_color = HEALTH_COLORS[label]
        self.set_card("health", f"{summary['health_score']} / 100", label,
                      value_color=score_color, detail_color=score_color)

        if summary["avg_latency"] is None:
            self.set_card("latency", "\u2014", "No replies")
        else:
            self.set_card("latency", f"{summary['avg_latency']:.1f} ms", f"Max: {summary['max_latency']:.1f} ms")

        self.set_card("loss", f"{summary['avg_packet_loss']:.1f}%", "Across all devices")

    # left chart: flat donut of online vs offline devices with total count in the center
    def draw_donut(self, devices):
        if not devices:
            show_empty(self.donut_fig, self.donut_ax, "Run a Discovery scan to see device status", title=DONUT_TITLE)
            refresh_canvas(self.donut_canvas)
            return

        self.donut_ax.clear()
        colors = style_axes(self.donut_fig, self.donut_ax, title=DONUT_TITLE)
        self.donut_ax.grid(False)
        for side in ("left", "bottom"):
            self.donut_ax.spines[side].set_visible(False)
        self.donut_ax.set_xticks([])
        self.donut_ax.set_yticks([])

        online = sum(1 for d in devices if d.get("status") == "up")
        offline = len(devices) - online
        slices = [(val, col) for val, col in ((online, colors["green"]), (offline, colors["red"])) if val > 0]
        values = [val for val, _col in slices]
        slice_colors = [col for _val, col in slices]

        self.donut_ax.pie(
            values,
            colors=slice_colors,
            startangle=90,
            counterclock=False,
            wedgeprops=dict(width=0.35, edgecolor=colors["bg"], linewidth=2),
        )
        self.donut_ax.set_aspect("equal")
        self.donut_ax.text(0, 0.06, str(len(devices)), ha="center", va="center",
                           fontsize=18, fontweight="bold", color=colors["text"])
        self.donut_ax.text(0, -0.22, "devices" if len(devices) != 1 else "device", ha="center", va="center",
                           fontsize=9, color=colors["muted"])

        handles = [
            Patch(facecolor=colors["green"], label=f"Online ({online})"),
            Patch(facecolor=colors["red"], label=f"Offline ({offline})"),
        ]
        self.donut_ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, 0.02),
                             ncol=2, frameon=False, fontsize=9, labelcolor=colors["text"])
        refresh_canvas(self.donut_canvas)

    # right chart: horizontal bar chart of top 8 highest-latency devices
    def draw_latency_bars(self, devices):
        with_latency = [d for d in devices if d.get("avg_latency") is not None]
        if not with_latency:
            show_empty(self.bars_fig, self.bars_ax, "Run a Connectivity ping to see latency", title=BARS_TITLE)
            refresh_canvas(self.bars_canvas)
            return

        shown = sorted(with_latency, key=lambda d: d["avg_latency"], reverse=True)[:MAX_LATENCY_BARS]
        # reverse for barh so the slowest device appears at the top
        shown = list(reversed(shown))

        self.bars_ax.clear()
        colors = style_axes(self.bars_fig, self.bars_ax, title=BARS_TITLE, xlabel="Avg latency (ms)")
        self.bars_ax.grid(axis="y", visible=False)
        self.bars_ax.grid(axis="x", color=colors["grid"], linestyle="--", linewidth=0.8, alpha=0.5)

        values = [d["avg_latency"] for d in shown]
        bar_colors = [
            colors["green"] if v <= GOOD_LATENCY_MS else colors["amber"] if v <= FAIR_LATENCY_MS else colors["red"]
            for v in values
        ]
        positions = list(range(len(shown)))
        bars = self.bars_ax.barh(positions, values, height=0.6, color=bar_colors)

        top = max(values + [10.0])
        self.bars_ax.set_xlim(0, top * 1.24)
        self.bars_ax.set_yticks(positions)
        self.bars_ax.set_yticklabels([short_device_label(d) for d in shown])

        for bar, val in zip(bars, values):
            self.bars_ax.annotate(f"{val:.1f} ms", (bar.get_width(), bar.get_y() + bar.get_height() / 2),
                                  xytext=(4, 0), textcoords="offset points", ha="left", va="center",
                                  fontsize=8, color=colors["muted"])

        refresh_canvas(self.bars_canvas)

    # called by the app whenever Discovery, Connectivity or Monitor updates devices
    def on_devices_updated(self, devices):
        self.refresh(devices, timestamp=datetime.now().strftime("%H:%M:%S"))
