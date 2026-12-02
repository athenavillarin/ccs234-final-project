# Security page: connectivity alerts, unreachable hosts and risky open ports, plus general tips
from collections import Counter

import customtkinter as ctk

from core.security import GENERAL_TIPS, find_issues
from gui.tabs.base_tab import BaseTab
from gui.widgets import MUTED_TEXT, make_card, make_empty_state, make_table

# (column key, heading text, width in pixels) for the findings table
COLUMNS = (
    ("severity", "Severity", 90),
    ("device", "Device", 200),
    ("finding", "Finding", 640),
)

# (card key, label, short note) for the summary cards above the table
CARDS = (
    ("devices", "Devices Checked", ""),
    ("high", "High", "Fix first"),
    ("medium", "Medium", "Fix soon"),
    ("low", "Low", "Good to know"),
)

# text colour per severity, used for the card numbers and the table rows
SEVERITY_COLORS = {"high": "#e74c3c", "medium": "#e67e22", "low": "#3b8ed0"}

# table rows are plain tk, which needs one colour string (MUTED_TEXT may be a light/dark pair)
INFO_COLOR = "#8a8a8a"


# checks the latest scan results and lists problems, most serious first
class SecurityTab(BaseTab):
    title = "Security"
    description = "Weak connectivity alerts, unreachable hosts and security tips"

    # builds the cards, controls, findings table, detail line and tips
    def build(self):
        self.findings = []
        self.build_cards()
        self.build_controls()
        self.build_table()
        self.build_tips()

    # row of summary cards: devices checked and findings per severity
    def build_cards(self):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=16)
        self.cards = {}
        for index, (key, label, note) in enumerate(CARDS):
            card = make_card(row)
            card.pack(side="left", fill="x", expand=True, padx=(0 if index == 0 else 8, 0))
            ctk.CTkLabel(card, text=label, text_color=MUTED_TEXT, font=ctk.CTkFont(size=12)).pack(anchor="w", padx=14, pady=(10, 0))
            value = ctk.CTkLabel(card, text="-", text_color=SEVERITY_COLORS.get(key), font=ctk.CTkFont(size=18, weight="bold"))
            value.pack(anchor="w", padx=14)
            detail = ctk.CTkLabel(card, text=note, text_color=MUTED_TEXT, font=ctk.CTkFont(size=11))
            detail.pack(anchor="w", padx=14, pady=(0, 10))
            self.cards[key] = (value, detail)

    # check button and a status message
    def build_controls(self):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=12)
        self.check_button = ctk.CTkButton(row, text="Run Security Check", width=160, height=34, command=self.run_check)
        self.check_button.pack(side="left")
        self.message_label = ctk.CTkLabel(row, text="Uses the latest Discovery, Connectivity and Port Scan results.",
                                          text_color=MUTED_TEXT, anchor="w")
        self.message_label.pack(side="left", padx=12)

    # table of findings plus a line that shows the full text of the selected row
    def build_table(self):
        frame, self.table = make_table(self, COLUMNS)
        frame.pack(fill="both", expand=True, padx=16, pady=(0, 6))
        self.empty_state = make_empty_state(frame, "No check yet. Run Discovery, then click Run Security Check.")
        self.empty_state.place(relx=0.5, rely=0.5, anchor="center")
        for severity, color in SEVERITY_COLORS.items():
            self.table.tag_configure(severity, foreground=color)
        self.table.tag_configure("info", foreground=INFO_COLOR)
        self.table.bind("<<TreeviewSelect>>", self.show_detail)
        self.detail_label = ctk.CTkLabel(self, text="", text_color=MUTED_TEXT, anchor="w", justify="left", wraplength=900)
        self.detail_label.pack(fill="x", padx=16, pady=(0, 6))

    # card with the general advice that applies to every network
    def build_tips(self):
        card = make_card(self)
        card.pack(fill="x", padx=16, pady=(0, 12))
        ctk.CTkLabel(card, text="Security tips", font=ctk.CTkFont(size=13, weight="bold")).pack(anchor="w", padx=14, pady=(10, 2))
        for tip in GENERAL_TIPS:
            ctk.CTkLabel(card, text=f"•  {tip}", text_color=MUTED_TEXT, anchor="w", justify="left",
                         wraplength=900, font=ctk.CTkFont(size=12)).pack(anchor="w", padx=14)
        ctk.CTkFrame(card, height=8, fg_color="transparent").pack()

    # sets the big value and small detail text of one card
    def set_card(self, key, value, detail=None):
        value_label, detail_label = self.cards[key]
        value_label.configure(text=value)
        if detail is not None:
            detail_label.configure(text=detail)

    # analyses app.devices and fills the table; the work is quick, so no background thread
    def run_check(self):
        devices = getattr(self.app, "devices", [])
        self.table.delete(*self.table.get_children())
        self.findings = []
        self.detail_label.configure(text="")
        if not devices:
            for key in ("devices", "high", "medium", "low"):
                self.set_card(key, "-")
            self.empty_state.configure(text="No devices yet. Run Discovery first.")
            self.empty_state.place(relx=0.5, rely=0.5, anchor="center")
            self.app.set_status("Security check needs devices: run Discovery first")
            return

        # a bug in the analysis must show on the page, not only in the console
        try:
            self.findings = find_issues(devices)
        except Exception as error:
            self.show_failure(error)
            return
        counts = Counter(item["severity"] for item in self.findings)
        for index, item in enumerate(self.findings):
            self.table.insert("", "end", iid=str(index),
                              values=(item["severity"].upper(), item["device"] or "-", item["text"]),
                              tags=(item["severity"],))

        if self.findings:
            self.empty_state.place_forget()
        else:
            self.empty_state.configure(text="No problems found in the latest scan.")
            self.empty_state.place(relx=0.5, rely=0.5, anchor="center")

        with_ping = sum(1 for d in devices if d.get("avg_latency") is not None)
        with_ports = sum(1 for d in devices if d.get("open_ports"))
        self.set_card("devices", str(len(devices)), f"{with_ping} pinged, {with_ports} with open ports")
        for key in ("high", "medium", "low"):
            self.set_card(key, str(counts[key]))
        problems = counts["high"] + counts["medium"] + counts["low"]
        self.message_label.configure(text=f"{problems} findings across {len(devices)} devices. Click a row to read it in full.")
        self.app.set_status(f"Security check finished: {problems} findings")

    # shows a failed check on the page instead of failing silently
    def show_failure(self, error):
        for key in ("devices", "high", "medium", "low"):
            self.set_card(key, "-")
        text = f"Security check failed: {type(error).__name__}: {error}"
        self.empty_state.configure(text=text)
        self.empty_state.place(relx=0.5, rely=0.5, anchor="center")
        self.message_label.configure(text=text)
        self.app.set_status("Security check failed")

    # long findings are cut off in the table, so the selected row is shown in full below it
    def show_detail(self, _event=None):
        selected = self.table.selection()
        if selected:
            self.detail_label.configure(text=self.findings[int(selected[0])]["message"])