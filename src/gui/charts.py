# matplotlib helpers for flat, theme-matched charts inside customtkinter cards
import customtkinter as ctk
import matplotlib

# the tk backend must be chosen before pyplot/backends are imported anywhere
matplotlib.use("TkAgg")

from matplotlib import rcParams  # noqa: E402
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

# same font as the ttk tables; matplotlib falls back to its bundled font elsewhere
rcParams["font.family"] = ["Segoe UI", "DejaVu Sans", "sans-serif"]

# chart colors per appearance mode; bg/text/muted/grid match gui/widgets.py
DARK_THEME = {
    "bg": "#2B2B2B", "text": "#E6E6E6", "muted": "#A8ADB3", "grid": "#3A3B3E",
    "accent": "#3B8ED0", "green": "#5BD69A", "amber": "#F5B041", "red": "#E05A5A",
}
LIGHT_THEME = {
    "bg": "#FFFFFF", "text": "#1A1A1A", "muted": "#4D5359", "grid": "#E2E8F0",
    "accent": "#1F6AA5", "green": "#1A7F4B", "amber": "#B45309", "red": "#C0392B",
}


# returns the color set for the current light/dark mode; call it on every redraw
# so charts follow a theme change
def theme_colors():
    return DARK_THEME if ctk.get_appearance_mode() == "Dark" else LIGHT_THEME


# applies the flat card style to a figure and its axes
def style_axes(fig, ax, title="", xlabel="", ylabel=""):
    colors = theme_colors()
    fig.patch.set_facecolor(colors["bg"])
    ax.set_facecolor(colors["bg"])

    # only the left and bottom axis lines stay, in the soft border color
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(colors["grid"])

    # light dashed horizontal guides drawn behind the bars/lines
    ax.set_axisbelow(True)
    ax.grid(axis="y", color=colors["grid"], linestyle="--", linewidth=0.8, alpha=0.5)
    ax.grid(axis="x", visible=False)

    ax.set_title(title, color=colors["text"], fontsize=11, fontweight="bold", loc="left", pad=8)
    ax.set_xlabel(xlabel, color=colors["muted"], fontsize=9)
    ax.set_ylabel(ylabel, color=colors["muted"], fontsize=9)
    ax.tick_params(colors=colors["muted"], labelsize=8, length=0)
    return colors


# draws a centered message instead of data, e.g. before the first measurement
def show_empty(fig, ax, text, title=""):
    ax.clear()
    colors = style_axes(fig, ax, title=title)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.spines["left"].set_visible(False)
    ax.spines["bottom"].set_visible(False)
    ax.text(0.5, 0.5, text, transform=ax.transAxes, ha="center", va="center",
            color=colors["muted"], fontsize=11)


# creates a figure inside parent and returns (fig, ax, canvas); the canvas fills
# parent and the constrained layout keeps labels inside when the window resizes
def embed_figure(parent, figsize=(5, 2.6), dpi=100):
    colors = theme_colors()
    # Figure (not pyplot) so charts are owned by their widget and never leak globally
    fig = Figure(figsize=figsize, dpi=dpi, layout="constrained")
    ax = fig.add_subplot(111)
    style_axes(fig, ax)
    canvas = FigureCanvasTkAgg(fig, master=parent)
    widget = canvas.get_tk_widget()
    widget.configure(bg=colors["bg"], highlightthickness=0)
    widget.pack(fill="both", expand=True, padx=8, pady=8)
    return fig, ax, canvas


# redraws a canvas and keeps its tk background in step with the current theme
def refresh_canvas(canvas):
    canvas.get_tk_widget().configure(bg=theme_colors()["bg"])
    canvas.draw_idle()
