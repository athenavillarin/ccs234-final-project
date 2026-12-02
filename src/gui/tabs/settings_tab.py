# Settings page: enter the email (smtp) details used to send reports
import customtkinter as ctk

from gui.tabs.base_tab import BaseTab
from gui.widgets import MUTED_TEXT, WARNING_TEXT, make_card
from gui.worker import run_in_background
from services import notify
from utils import config

# (config attribute, label, placeholder, hidden) for each field
FIELDS = (
    ("SMTP_HOST", "Mail server", "smtp.gmail.com", False),
    ("SMTP_PORT", "Port", "587", False),
    ("SMTP_USER", "Your email", "you@gmail.com", False),
    ("SMTP_PASSWORD", "App password", "16-character app password", True),
    ("ALERT_EMAIL_TO", "Send reports to", "where reports are sent", False),
)

NOTE = ("Email is sent through your own mail account. For Gmail or Outlook, turn on 2-step "
        "verification and use an app password here, not your normal password.")


# lets the user set and test the email account used by the Reports page
class SettingsTab(BaseTab):
    title = "Settings"
    description = "Email account used to send reports"

    # builds the form, the note and the action row, filled from the saved settings
    def build(self):
        self.testing = False
        card = make_card(self)
        card.pack(fill="x", padx=16, pady=(0, 12))
        ctk.CTkLabel(card, text=NOTE, text_color=MUTED_TEXT, wraplength=620, justify="left").pack(
            anchor="w", padx=16, pady=(14, 6))

        self.entries = {}
        for key, label, placeholder, hidden in FIELDS:
            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=16, pady=4)
            ctk.CTkLabel(row, text=label, width=130, anchor="w").pack(side="left")
            entry = ctk.CTkEntry(row, width=360, placeholder_text=placeholder,
                                 show="*" if hidden else "")
            current = getattr(config, key)
            if current:
                entry.insert(0, str(current))
            entry.pack(side="left")
            self.entries[key] = entry

        actions = ctk.CTkFrame(card, fg_color="transparent")
        actions.pack(fill="x", padx=16, pady=(8, 14))
        ctk.CTkButton(actions, text="Save", width=120, command=self.save).pack(side="left")
        self.test_button = ctk.CTkButton(actions, text="Send test email", width=150, command=self.send_test)
        self.test_button.pack(side="left", padx=8)
        self.message = ctk.CTkLabel(actions, text="", text_color=MUTED_TEXT, anchor="w")
        self.message.pack(side="left", padx=10)

    # the trimmed value typed into one field
    def value(self, key):
        return self.entries[key].get().strip()

    # shows an info or warning line next to the buttons
    def say(self, text, warn=False):
        self.message.configure(text=text, text_color=WARNING_TEXT if warn else MUTED_TEXT)

    # checks the inputs; returns True when they are usable
    def valid(self):
        if not self.value("SMTP_HOST"):
            self.say("Enter the mail server.", warn=True)
            return False
        if not self.value("SMTP_PORT").isdigit():
            self.say("Port must be a number, e.g. 587.", warn=True)
            return False
        for key in ("SMTP_USER", "ALERT_EMAIL_TO"):
            if "@" not in self.value(key):
                self.say("Enter a valid email address.", warn=True)
                return False
        return True

    # saves the settings so the Reports page can send mail, and refreshes it
    def save(self):
        if not self.valid():
            return
        config.save_email_settings(self.value("SMTP_HOST"), self.value("SMTP_PORT"),
                                   self.value("SMTP_USER"), self.entries["SMTP_PASSWORD"].get(),
                                   self.value("ALERT_EMAIL_TO"))
        self.app.broadcast("on_settings_saved")
        self.say("Settings saved.")

    # saves, then sends a short email to the recipient to confirm the setup works
    def send_test(self):
        if self.testing or not self.valid():
            return
        self.save()
        self.testing = True
        self.test_button.configure(state="disabled", text="Sending...")
        self.say("Sending test email...")
        recipient = self.value("ALERT_EMAIL_TO")
        run_in_background(self, notify.send_email, "Test email",
                          "This is a test from the network monitoring app. Email is set up.",
                          recipient, on_done=lambda _r: self.test_done(recipient), on_error=self.test_failed)

    # test email sent
    def test_done(self, recipient):
        self.finish_test()
        self.say(f"Test email sent to {recipient}.")

    # test email failed
    def test_failed(self, error):
        self.finish_test()
        self.say(f"Could not send: {error}", warn=True)

    # puts the test button back after an attempt
    def finish_test(self):
        self.testing = False
        self.test_button.configure(state="normal", text="Send test email")
