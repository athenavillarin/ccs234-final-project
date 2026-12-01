# login gate shown before the main window: admin sign-in, viewer entry, first-run setup
import customtkinter as ctk

from gui.widgets import CARD_BG, MUTED_TEXT, PAGE_BG, make_card
from services import auth


# full-window screen that resolves to a role ("admin" or "user") via on_success(role)
class LoginFrame(ctk.CTkFrame):
    # builds either the first-run setup form or the normal login form
    def __init__(self, master, on_success):
        super().__init__(master, fg_color=PAGE_BG)
        self.on_success = on_success
        self.first_run = not auth.has_admin()
        self.build()

    # centers a single card with the title, fields and buttons
    def build(self):
        card = make_card(self, width=380)
        card.place(relx=0.5, rely=0.5, anchor="center")
        card.pack_propagate(False)
        card.configure(height=360 if self.first_run else 340)

        ctk.CTkLabel(card, text="Network Monitor", font=ctk.CTkFont(size=20, weight="bold")).pack(pady=(26, 0))
        subtitle = "Create the admin account" if self.first_run else "Sign in to continue"
        ctk.CTkLabel(card, text=subtitle, text_color=MUTED_TEXT).pack(pady=(2, 16))

        self.username = ctk.CTkEntry(card, placeholder_text="Username", width=300, height=38)
        self.username.pack(pady=6)
        self.password = ctk.CTkEntry(card, placeholder_text="Password", show="•", width=300, height=38)
        self.password.pack(pady=6)
        if self.first_run:
            self.confirm = ctk.CTkEntry(card, placeholder_text="Confirm password", show="•", width=300, height=38)
            self.confirm.pack(pady=6)

        self.error = ctk.CTkLabel(card, text="", text_color=("#B00020", "#FF6B6B"), wraplength=300)
        self.error.pack(pady=(6, 0))

        if self.first_run:
            ctk.CTkButton(card, text="Create admin account", width=300, height=40,
                          command=self.create_admin).pack(pady=(8, 10))
        else:
            ctk.CTkButton(card, text="Log in as admin", width=300, height=40,
                          command=self.login_admin).pack(pady=(8, 6))
            ctk.CTkButton(card, text="Continue as viewer", width=300, height=38, fg_color="transparent",
                          border_width=1, text_color=MUTED_TEXT,
                          command=lambda: self.on_success("user")).pack(pady=2)
            # enter submits the admin form
            self.password.bind("<Return>", lambda _e: self.login_admin())

    # first-run: validate the two passwords match, create the admin, then enter as admin
    def create_admin(self):
        name = self.username.get().strip()
        pw = self.password.get()
        if not name or not pw:
            return self.show_error("Enter a username and password.")
        if pw != self.confirm.get():
            return self.show_error("Passwords do not match.")
        if len(pw) < 6:
            return self.show_error("Use a password of at least 6 characters.")
        try:
            auth.create_user(name, pw, "admin")
        except Exception as error:
            return self.show_error(f"Could not create account: {error}")
        self.on_success("admin")

    # normal login: check the credentials and enter as admin on success
    def login_admin(self):
        role = auth.verify(self.username.get(), self.password.get())
        if role:
            self.on_success(role)
        else:
            self.show_error("Incorrect username or password.")

    # shows a validation or login error under the fields
    def show_error(self, message):
        self.error.configure(text=message)
