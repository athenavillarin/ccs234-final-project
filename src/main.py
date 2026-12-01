# entry point: run with `python src/main.py` from the project root
import customtkinter as ctk

from gui.app import App
from utils.system import relaunch_as_admin


# applies the theme and starts the gui event loop
def main():
    # request admin rights up front so the device controls work; if an elevated copy
    # was started, this one exits and lets it take over
    if relaunch_as_admin():
        return
    ctk.set_appearance_mode("system")
    ctk.set_default_color_theme("blue")
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
