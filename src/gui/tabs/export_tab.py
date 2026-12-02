# Reports page: saves txt, csv and pdf reports of the latest scan and emails them
import os
from datetime import datetime
from pathlib import Path

import customtkinter as ctk

from core import stats
from gui.tabs.base_tab import BaseTab
from gui.widgets import MUTED_TEXT, make_card, make_empty_state, make_table
from gui.worker import run_in_background
from reports import pdf_export, report  # adjust to the folder that holds report.py and pdf_export.py
from services import notify
from utils import config

# (column key, heading text, width in pixels) for the activity table
COLUMNS = (
    ("time", "Time", 90),
    ("action", "Action", 110),
    ("details", "Details", 740),
)

# (card key, label) for the summary cards above the table
CARDS = (
    ("devices", "Devices in Report"),
    ("files", "Reports Saved"),
    ("email", "Email"),
)

# (format key, checkbox text)
FORMATS = (("txt", "TXT"), ("csv", "CSV"), ("pdf", "PDF"))


# all reports are written here, in the project's data folder
def reports_folder():
    return config.PROJECT_ROOT / "data" / "reports"


# writes the chosen report files, returns (paths, summary); runs in a background thread
def make_reports(devices, formats, folder):
    summary = stats.summarize(devices)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    paths = []
    if "txt" in formats:
        paths.append(report.write_txt(devices, summary, folder / f"network_report_{stamp}.txt"))
    if "csv" in formats:
        paths.append(report.write_csv(devices, folder / f"network_report_{stamp}.csv"))
    if "pdf" in formats:
        paths.append(pdf_export.export_pdf(devices, summary, folder / f"network_report_{stamp}.pdf"))
    return paths, summary


# writes the reports, then emails them as attachments; runs in a background thread
def email_reports(devices, formats, folder, to):
    paths, summary = make_reports(devices, formats, folder)
    lines = [f"{label}: {text}" for label, text in report.summary_rows(summary)]
    body = ("Network report from " + datetime.now().strftime("%Y-%m-%d %H:%M") + "\n\n"
            + "\n".join(lines) + "\n\nThe full reports are attached.")
    try:
        notify.send_email("Network monitoring report", body, to=to, attachments=paths)
    except notify.EmailError as error:
        # the files were still written, so say so instead of only reporting the failure
        raise notify.EmailError(f"The reports were saved in {folder}, but the email failed: {error}") from None
    return paths, summary


# generates, saves and emails reports for the devices found by the other pages
class ExportTab(BaseTab):
    title = "Reports"
    description = "Generate TXT, CSV and PDF reports and send them by email"

    # builds the cards, controls and activity table
    def build(self):
        self.working = False
        self.files_saved = 0
        self.row_number = 0
        # last folder the user saved to, reused as the starting point of the next save
        self.last_folder = None
        self.build_cards()
        self.build_controls()
        self.build_table()
        self.show_cards()

    # row of summary cards: devices, reports saved and whether email is set up
    def build_cards(self):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=16)
        self.cards = {}
        for index, (key, label) in enumerate(CARDS):
            card = make_card(row)
            card.pack(side="left", fill="x", expand=True, padx=(0 if index == 0 else 8, 0))
            ctk.CTkLabel(card, text=label, text_color=MUTED_TEXT, font=ctk.CTkFont(size=12)).pack(anchor="w", padx=14, pady=(10, 0))
            value = ctk.CTkLabel(card, text="-", font=ctk.CTkFont(size=18, weight="bold"))
            value.pack(anchor="w", padx=14)
            detail = ctk.CTkLabel(card, text="", text_color=MUTED_TEXT, font=ctk.CTkFont(size=11))
            detail.pack(anchor="w", padx=14, pady=(0, 10))
            self.cards[key] = (value, detail)

    # first row: formats and recipient; second row: the three action buttons and a message
    def build_controls(self):
        options = ctk.CTkFrame(self, fg_color="transparent")
        options.pack(fill="x", padx=16, pady=(12, 0))
        ctk.CTkLabel(options, text="Formats:", text_color=MUTED_TEXT).pack(side="left")
        self.format_boxes = {}
        for key, text in FORMATS:
            box = ctk.CTkCheckBox(options, text=text, width=70)
            box.select()
            box.pack(side="left", padx=(10, 0))
            self.format_boxes[key] = box
        self.recipient_entry = ctk.CTkEntry(options, width=300, placeholder_text="Email to (default: ALERT_EMAIL_TO in .env)")
        self.recipient_entry.pack(side="left", padx=20)

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.pack(fill="x", padx=16, pady=12)
        self.generate_button = ctk.CTkButton(actions, text="Generate Reports", width=150, height=34, command=self.generate)
        self.generate_button.pack(side="left")
        self.email_button = ctk.CTkButton(actions, text="Email Reports", width=130, height=34, command=self.email)
        self.email_button.pack(side="left", padx=8)
        self.folder_button = ctk.CTkButton(actions, text="Open Folder", width=110, height=34, command=self.open_folder)
        self.folder_button.pack(side="left")
        self.message_label = ctk.CTkLabel(actions, text="", text_color=MUTED_TEXT, anchor="w")
        self.message_label.pack(side="left", padx=12)

    # table that lists what was saved or sent, newest first
    def build_table(self):
        frame, self.table = make_table(self, COLUMNS)
        frame.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        self.empty_state = make_empty_state(frame, "No reports yet. Run Discovery, then click Generate Reports.")
        self.empty_state.place(relx=0.5, rely=0.5, anchor="center")

    # sets the big value and small detail text of one card
    def set_card(self, key, value, detail=""):
        value_label, detail_label = self.cards[key]
        value_label.configure(text=value)
        detail_label.configure(text=detail)

    # refreshes the cards; the email card shows whether the .env settings are filled in
    def show_cards(self, device_count=None):
        self.set_card("devices", "-" if device_count is None else str(device_count), "")
        self.set_card("files", str(self.files_saved), str(reports_folder()))
        if config.SMTP_HOST and config.ALERT_EMAIL_TO:
            self.set_card("email", "Ready", config.ALERT_EMAIL_TO)
        else:
            self.set_card("email", "Not set up", "Set it up in Settings")

    # the email account was changed in Settings, so refresh the email card
    def on_settings_saved(self):
        self.show_cards(self.device_count_after())

    # text shown next to the buttons
    def say(self, text):
        self.message_label.configure(text=text)

    # adds one line to the activity table, newest on top
    def log(self, action, details):
        self.row_number += 1
        self.table.insert("", 0, iid=str(self.row_number),
                          values=(datetime.now().strftime("%H:%M:%S"), action, details))
        self.empty_state.place_forget()

    # the formats whose checkbox is ticked
    def selected_formats(self):
        return [key for key, box in self.format_boxes.items() if box.get()]

    # enables or disables the buttons while a job runs
    def set_buttons(self, state):
        for button in (self.generate_button, self.email_button):
            button.configure(state=state)

    # save the reports only
    def generate(self):
        self.start(send=False)

    # save the reports and email them
    def email(self):
        self.start(send=True)

    # checks the inputs and runs the job in a background thread (the pdf can take a moment)
    def start(self, send):
        if self.working:
            return
        # a copy, so a scan finishing mid-report cannot change the numbers halfway through
        devices = [dict(device) for device in getattr(self.app, "devices", [])]
        self.show_cards(len(devices) or None)
        if not devices:
            self.say("No devices yet. Run Discovery first.")
            self.app.set_status("Reports need devices: run Discovery first")
            return
        formats = self.selected_formats()
        if not formats:
            self.say("Tick at least one format.")
            return
        to = self.recipient_entry.get().strip()
        if send and not (config.SMTP_HOST and (to or config.ALERT_EMAIL_TO)):
            self.say("Email is not set up. Open Settings to enter your email account.")
            return

        # emailed copies go to the default folder; a plain save lets the user pick where
        if send:
            folder = reports_folder()
        else:
            folder = self.ask_folder()
            if folder is None:
                self.say("Cancelled.")
                return

        self.working = True
        self.set_buttons("disabled")
        self.say("Working...")
        self.app.set_status("Sending reports..." if send else "Generating reports...")
        if send:
            run_in_background(self, email_reports, devices, formats, folder, to or None,
                              on_done=lambda result: self.show_done(result, to or config.ALERT_EMAIL_TO),
                              on_error=self.show_error)
        else:
            run_in_background(self, make_reports, devices, formats, folder,
                              on_done=lambda result: self.show_done(result, ""), on_error=self.show_error)

    # lists the saved files (and the email, if one was sent)
    def show_done(self, result, emailed_to):
        paths, _summary = result
        self.finish()
        for path in paths:
            self.log("Saved", str(path))
        self.files_saved += len(paths)
        if emailed_to:
            self.log("Emailed", f"{len(paths)} files sent to {emailed_to}")
        self.show_cards(self.device_count_after())
        text = f"Saved {len(paths)} reports" + (f" and emailed them to {emailed_to}" if emailed_to else "")
        self.say(text)
        self.app.set_status(text)

    # device count for the card after a job: whatever the app holds right now
    def device_count_after(self):
        return len(getattr(self.app, "devices", [])) or None

    # shows a failed job without crashing the app
    def show_error(self, error):
        self.finish()
        self.log("Failed", str(error))
        self.say(f"Failed: {error}")
        self.app.set_status("Report job failed")

    # puts the buttons back after a job ends
    def finish(self):
        self.working = False
        self.set_buttons("normal")

    # asks where to save the reports, starting at the last used or default folder; None if cancelled
    def ask_folder(self):
        from tkinter import filedialog
        start = self.last_folder or reports_folder()
        start.mkdir(parents=True, exist_ok=True)
        chosen = filedialog.askdirectory(initialdir=str(start), title="Save reports to")
        if not chosen:
            return None
        self.last_folder = Path(chosen)
        return self.last_folder

    # opens the reports folder in the file explorer (windows only)
    def open_folder(self):
        folder = self.last_folder or reports_folder()
        folder.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(folder)
        except (AttributeError, OSError) as error:
            self.say(f"Could not open the folder: {error}")
            return
        self.app.set_status(f"Reports folder: {folder}")
