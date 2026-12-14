"""Time-Current Characteristic (TCC) Coordinator

A desktop tool for plotting and coordinating radial overcurrent relays.

Built-in curves: IEC standard inverse, very inverse, extremely inverse,
and long-time inverse. Manufacturer-specific curves can be imported as CSV
points at TMS = 1 using columns: PSM,time_s.

The program does not contain vendor curves. Import curve data taken from the
exact relay manufacturer's manual/datasheet and verify the resulting settings
against the manufacturer's approved coordination software and requirements.
"""
from __future__ import annotations

import csv
import json
import math
import random
import tkinter as tk
from dataclasses import asdict, dataclass, field
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Optional

import numpy as np
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure

APP_TITLE = "Overcurrent Relay TCC Coordinator"
CURVE_TYPES = [
    "IEC Standard Inverse",
    "IEC Very Inverse",
    "IEC Extremely Inverse",
    "IEC Long-time Inverse",
    "Manufacturer CSV",
]


@dataclass
class Relay:
    name: str
    manufacturer: str
    model: str
    ct_primary: float
    ct_secondary: float
    pickup_secondary: float
    max_load_primary: float
    curve_type: str
    tms: float
    tms_min: float
    tms_max: float
    zone_fault_current: float
    custom_curve: list[list[float]] = field(default_factory=list)
    custom_curve_path: str = ""

    @property
    def ct_ratio(self) -> float:
        return self.ct_primary / self.ct_secondary

    @property
    def pickup_primary(self) -> float:
        return self.pickup_secondary * self.ct_ratio

    def psm(self, primary_current: float) -> float:
        return primary_current / self.pickup_primary

    def base_time(self, psm: float) -> float:
        """Operating time at TMS=1.0. Returns NaN outside curve domain."""
        if not math.isfinite(psm) or psm <= 1.0:
            return float("nan")
        if self.curve_type == "IEC Standard Inverse":
            denominator = psm**0.02 - 1.0
            return 0.14 / denominator if denominator > 0 else float("nan")
        if self.curve_type == "IEC Very Inverse":
            denominator = psm - 1.0
            return 13.5 / denominator if denominator > 0 else float("nan")
        if self.curve_type == "IEC Extremely Inverse":
            denominator = psm**2 - 1.0
            return 80.0 / denominator if denominator > 0 else float("nan")
        if self.curve_type == "IEC Long-time Inverse":
            denominator = psm - 1.0
            return 120.0 / denominator if denominator > 0 else float("nan")
        if self.curve_type == "Manufacturer CSV":
            pts = np.asarray(self.custom_curve, dtype=float)
            if pts.ndim != 2 or pts.shape[0] < 2 or pts.shape[1] != 2:
                return float("nan")
            x, y = pts[:, 0], pts[:, 1]
            if psm < x[0] or psm > x[-1]:
                return float("nan")
            # Interpolate in log-log coordinates, appropriate for a log-log TCC.
            return float(10 ** np.interp(np.log10(psm), np.log10(x), np.log10(y)))
        return float("nan")

    def operating_time(self, primary_current: float) -> float:
        base = self.base_time(self.psm(primary_current))
        return self.tms * base if math.isfinite(base) else float("nan")

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Relay":
        allowed = {f.name for f in cls.__dataclass_fields__.values()}
        clean = {k: v for k, v in data.items() if k in allowed}
        clean.setdefault("custom_curve", [])
        clean.setdefault("custom_curve_path", "")
        return cls(**clean)


def read_manufacturer_curve(path: str) -> list[list[float]]:
    """Read a manufacturer-provided TMS=1 curve: PSM,time_s."""
    points: list[tuple[float, float]] = []
    with open(path, "r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise ValueError("CSV is empty. Required columns: PSM,time_s")
        normalized = {h.strip().lower().replace(" ", "_"): h for h in reader.fieldnames}
        psm_col = next((normalized[k] for k in ("psm", "current_multiple", "multiple_of_pickup") if k in normalized), None)
        time_col = next((normalized[k] for k in ("time_s", "time_seconds", "operating_time_s") if k in normalized), None)
        if not psm_col or not time_col:
            raise ValueError("CSV must contain columns PSM and time_s (or supported equivalent names).")
        for line_no, row in enumerate(reader, start=2):
            try:
                psm = float(row[psm_col])
                seconds = float(row[time_col])
            except (TypeError, ValueError):
                continue
            if not (math.isfinite(psm) and math.isfinite(seconds) and psm > 1.0 and seconds > 0):
                raise ValueError(f"Invalid point on CSV line {line_no}: PSM must be > 1 and time_s > 0.")
            points.append((psm, seconds))
    if len(points) < 2:
        raise ValueError("At least two valid PSM,time_s rows are required.")
    points.sort(key=lambda p: p[0])
    if len({p[0] for p in points}) != len(points):
        raise ValueError("PSM values must be unique.")
    return [[float(x), float(y)] for x, y in points]


class ScrollableFrame(ttk.Frame):
    def __init__(self, parent: tk.Widget):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0, background="#f5f6f3")
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas, padding=(10, 10, 10, 14))
        self.inner.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.window_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.canvas.bind("<Configure>", self._resize_inner)
        self.canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)

    def _resize_inner(self, event: tk.Event) -> None:
        self.canvas.itemconfigure(self.window_id, width=event.width)

    def _on_mousewheel(self, event: tk.Event) -> None:
        # Scroll only when the pointer is over the left panel.
        x0 = self.canvas.winfo_rootx()
        if x0 <= event.x_root <= x0 + self.canvas.winfo_width():
            self.canvas.yview_scroll(int(-event.delta / 120), "units")


def parse_positive(value: str, label: str, *, allow_zero: bool = False) -> float:
    try:
        number = float(value.strip())
    except (AttributeError, ValueError):
        raise ValueError(f"{label} must be a number.")
    if not math.isfinite(number) or (number < 0 if allow_zero else number <= 0):
        op = "zero or greater" if allow_zero else "greater than zero"
        raise ValueError(f"{label} must be {op}.")
    return number


class TCCApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(APP_TITLE)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        self.root.geometry(f"{min(1400, sw-40)}x{min(850, sh-100)}+10+10")
        self.root.minsize(min(850, sw-40), min(520, sh-100))
        self.relays: list[Relay] = []
        self.editing_index: Optional[int] = None
        self.editor_curve: list[list[float]] = []
        self.editor_curve_path = ""
        self.last_checks: list[dict] = []

        self._configure_style()
        self._build_layout()
        self._plot_empty()
        self.clear_editor()

    def _configure_style(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Title.TLabel", font=("Segoe UI", 15, "bold"))
        style.configure("Section.TLabelframe.Label", font=("Segoe UI", 10, "bold"))
        style.configure("Accent.TButton", font=("Segoe UI", 10), padding=6, background="#e5ebe5", foreground="#253b31")
        style.map("Accent.TButton", background=[("active", "#dce6df")])
        style.configure(".", background="#f5f6f3")
        style.configure("TFrame", background="#f5f6f3")
        style.configure("TLabelframe", background="#f5f6f3")
        style.configure("Section.TLabelframe", background="#f5f6f3")
        style.configure("TLabelframe.Label", background="#f5f6f3")
        style.configure("Section.TLabelframe.Label", background="#f5f6f3")
        style.map("TCombobox", selectbackground=[("readonly", "#f5f6f3")], selectforeground=[("readonly", "#24364b")])
        style.configure("TLabel", background="#f5f6f3", foreground="#24364b")
        style.configure("Treeview", background="white", fieldbackground="white")
        style.configure("Treeview", rowheight=25, font=("Segoe UI", 9))
        style.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"))

    def _build_layout(self) -> None:
        banner = tk.Frame(self.root, bg="#38594e", padx=14, pady=7)
        banner.pack(fill="x")
        tk.Label(banner, text="OVERCURRENT RELAY COORDINATOR", bg="#38594e", fg="white", font=("Segoe UI", 15, "bold")).pack(anchor="w")
        tk.Label(banner, text="Protection engineering  |  Time–current coordination", bg="#38594e", fg="#e4eee7").pack(anchor="w")
        credits = tk.Frame(self.root, bg="#e9eee8", pady=5)
        credits.pack(side="bottom", fill="x")
        credits.columnconfigure(0, weight=1)
        credits.columnconfigure(1, weight=2)
        for col, title, names in [(0, "Prepared By:", "Ali Abdul-Hussein Mohammed"), (1, "Supervised By:", "Dr. Hatim G. Abood     |     Dr. Ali Abdul Razzaq Altahir")]:
            tk.Label(credits, text=title, fg="#426456", bg="#e9eee8", font=("Segoe UI", 10, "bold")).grid(row=0, column=col)
            tk.Label(credits, text=names, fg="#38594e", bg="#e9eee8", justify="center", font=("Segoe UI", 12)).grid(row=1, column=col, sticky="n")
        outer = ttk.Panedwindow(self.root, orient="horizontal")
        outer.pack(fill="both", expand=True)

        left_host = ttk.Frame(outer, width=440)
        right = ttk.Frame(outer, padding=(8, 8, 10, 8))
        outer.add(left_host, weight=0)
        outer.add(right, weight=1)
        left_host.pack_propagate(False)

        self.left_scroll = ScrollableFrame(left_host)
        self.left_scroll.pack(fill="both", expand=True)
        p = self.left_scroll.inner

        ttk.Label(p, text="Overcurrent Relay Coordinator", style="Title.TLabel").pack(anchor="w")
        ttk.Label(p, text="Configure relays, plot manufacturer/IEC TCCs, and tune grading settings.", wraplength=470).pack(anchor="w", pady=(3, 10))

        global_box = ttk.LabelFrame(p, text="Coordination settings", style="Section.TLabelframe", padding=8)
        global_box.pack(fill="x", pady=(0, 9))
        ttk.Label(global_box, text="Grading method").grid(row=0, column=0, sticky="w", padx=(0, 6), pady=1)
        self.grading_mode = tk.StringVar(value="Fixed CDT")
        ttk.Combobox(global_box, textvariable=self.grading_mode, values=["Fixed CDT", "Variable t' = 0.25t + 0.25"], state="readonly", width=19).grid(row=0, column=1, sticky="ew", pady=1)
        ttk.Label(global_box, text="Fixed grading margin (s)").grid(row=1, column=0, sticky="w", padx=(0, 6), pady=1)
        self.margin_var = tk.StringVar(value="0.40")
        ttk.Entry(global_box, textvariable=self.margin_var, width=12).grid(row=1, column=1, sticky="w", pady=1)
        ttk.Label(global_box, text="Variable mode follows the lecture's t' expression; fixed mode defaults to 0.4 s.", wraplength=440, foreground="#555").grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))
        global_box.columnconfigure(1, weight=1)

        action_row = ttk.Frame(right)
        action_row.pack(fill="x", pady=(0, 5))
        ttk.Button(action_row, text="Check coordination", command=self.check_coordination, style="Accent.TButton").pack(side="left", fill="x", expand=True, padx=(0, 4))
        ttk.Button(action_row, text="Auto-tune TMS", command=self.auto_tune, style="Accent.TButton").pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(action_row, text="Save project", command=self.save_project).pack(side="left", fill="x", expand=True, padx=(4, 0))

        demo_row = ttk.Frame(right)
        demo_row.pack(fill="x", pady=(0, 5))
        ttk.Label(demo_row, text="Demo relays:").pack(side="left")
        self.demo_count = tk.StringVar(value="4")
        ttk.Spinbox(demo_row, from_=2, to=6, textvariable=self.demo_count, width=4).pack(side="left", padx=5)
        ttk.Button(demo_row, text="Generate random feeder", command=self.generate_demo).pack(side="left", padx=4)
        ttk.Button(demo_row, text="Random new relay", command=self.random_relay).pack(side="left", padx=4)

        editor = ttk.LabelFrame(p, text="Relay data entry", style="Section.TLabelframe", padding=8)
        editor.pack(fill="x", pady=(0, 9))
        fields = [
            ("name", "Relay name"),
            ("manufacturer", "Manufacturer"),
            ("model", "Relay model"),
            ("ct_primary", "CT primary rating (A)"),
            ("ct_secondary", "CT secondary rating (A)"),
            ("pickup_secondary", "Pickup / plug setting (A sec.)"),
            ("max_load_primary", "Maximum load current (A primary)"),
            ("curve_type", "TCC curve family"),
            ("tms", "Current TMS"),
            ("tms_min", "Minimum TMS"),
            ("tms_max", "Maximum TMS"),
            ("zone_fault_current", "Zone-end fault current (A primary)"),
        ]
        self.vars: dict[str, tk.StringVar] = {}
        for index, (key, label) in enumerate(fields):
            row = index
            ttk.Label(editor, text=label).grid(row=row, column=0, sticky="w", padx=(0, 7), pady=1)
            var = tk.StringVar()
            self.vars[key] = var
            if key == "curve_type":
                widget = ttk.Combobox(editor, textvariable=var, values=CURVE_TYPES, state="readonly", width=19)
                var.set(CURVE_TYPES[0])
            else:
                widget = ttk.Entry(editor, textvariable=var, width=16)
            widget.grid(row=row, column=1, sticky="ew", pady=1)
        editor.columnconfigure(1, weight=1)

        ttk.Label(editor, text="Pickup primary and PSM are calculated from CT and secondary pickup.", foreground="#555", wraplength=450).grid(row=len(fields), column=0, columnspan=2, sticky="w", pady=(5, 1))
        self.curve_status = tk.StringVar(value="No manufacturer CSV loaded")
        ttk.Label(editor, textvariable=self.curve_status, foreground="#555", wraplength=450).grid(row=len(fields)+1, column=0, columnspan=2, sticky="w", pady=(0, 4))

        editor_buttons = ttk.Frame(editor)
        editor_buttons.grid(row=len(fields)+2, column=0, columnspan=2, sticky="ew", pady=(5, 0))
        self.add_button = ttk.Button(editor_buttons, text="Add new relay", command=self.add_relay, style="Accent.TButton")
        self.add_button.grid(row=0, column=0, sticky="ew", padx=2)
        self.update_button = ttk.Button(editor_buttons, text="Update selected", command=self.update_selected_relay)
        self.update_button.grid(row=0, column=1, sticky="ew", padx=2)
        ttk.Button(editor_buttons, text="Import manufacturer CSV", command=self.import_curve).grid(row=1, column=0, sticky="ew", padx=2, pady=4)
        ttk.Button(editor_buttons, text="New / Clear form", command=self.clear_editor).grid(row=1, column=1, sticky="ew", padx=2, pady=4)
        editor_buttons.columnconfigure((0, 1), weight=1)
        self.relay_count = tk.StringVar(value="0 saved relays")
        ttk.Label(editor, textvariable=self.relay_count).grid(row=len(fields)+3, column=0, columnspan=2, sticky="w")

        list_box = ttk.LabelFrame(p, text="Relay chain (source / upstream → load / downstream)", style="Section.TLabelframe", padding=7)
        list_box.pack(fill="x", pady=(0, 9))
        cols = ("name", "manufacturer", "ct", "pickup", "curve", "tms", "zone_fault")
        self.relay_tree = ttk.Treeview(list_box, columns=cols, show="headings", height=6, selectmode="browse")
        headings = {"name": "Relay", "manufacturer": "Manufacturer", "ct": "CT", "pickup": "Pickup sec.", "curve": "Curve", "tms": "TMS", "zone_fault": "Zone fault A"}
        widths = {"name": 72, "manufacturer": 88, "ct": 72, "pickup": 68, "curve": 115, "tms": 48, "zone_fault": 82}
        for c in cols:
            self.relay_tree.heading(c, text=headings[c])
            self.relay_tree.column(c, width=widths[c], minwidth=45, anchor="center")
        relay_scroll = ttk.Scrollbar(list_box, orient="horizontal", command=self.relay_tree.xview)
        self.relay_tree.configure(xscrollcommand=relay_scroll.set)
        self.relay_tree.pack(fill="x", expand=True)
        relay_scroll.pack(fill="x")
        self.relay_tree.bind("<<TreeviewSelect>>", self.on_relay_select)
        list_buttons = ttk.Frame(list_box)
        list_buttons.pack(fill="x", pady=(5, 0))
        ttk.Button(list_buttons, text="Remove", command=self.remove_selected).pack(side="left")
        ttk.Button(list_buttons, text="Up", command=lambda: self.move_selected(-1)).pack(side="left", padx=5)
        ttk.Button(list_buttons, text="Down", command=lambda: self.move_selected(1)).pack(side="left")
        ttk.Button(list_buttons, text="Load", command=self.load_project).pack(side="right")

        info = ttk.LabelFrame(p, text="Important modelling notes", style="Section.TLabelframe", padding=8)
        info.pack(fill="x")
        notes = (
            "• Enter relays in electrical order: source end first, load end last.\n"
            "• For each downstream relay, enter the fault current at the end of its protected zone. "
            "That current is used to test the adjacent upstream/downstream pair.\n"
            "• A manufacturer CSV must represent the relay's TMS = 1 curve, with PSM and time in seconds. "
            "Times are scaled linearly by TMS.\n"
            "• Imported curves are interpolated in log-log space and are not extrapolated beyond their data.\n"
            "• Verify CTs, pickup, curve family, tolerances, breaker time and final settings against the exact manufacturer documentation."
        )
        ttk.Label(info, text=notes, wraplength=460, justify="left").pack(anchor="w")

        # Right side: graph on top, coordination results below.
        header = ttk.Frame(right)
        header.pack(fill="x", pady=(0, 4))
        ttk.Label(header, text="Time–current characteristics", style="Title.TLabel").pack(side="left")
        

        self.figure = Figure(figsize=(5, 3), dpi=100, facecolor="#f5f6f3")
        self.ax = self.figure.add_subplot(111)
        self.figure.subplots_adjust(left=0.10, right=0.97, top=0.93, bottom=0.12)
        self.canvas = FigureCanvasTkAgg(self.figure, master=right)
        self.canvas.get_tk_widget().configure(width=200, height=120)
        toolbar_frame = ttk.Frame(right)
        toolbar_frame.pack(fill="x")
        self.toolbar = NavigationToolbar2Tk(self.canvas, toolbar_frame, pack_toolbar=False)
        self.toolbar.update()
        self.toolbar.pack(side="left")

        results_box = ttk.LabelFrame(right, text="Adjacent relay coordination results", style="Section.TLabelframe", padding=6)
        results_box.pack(fill="x", pady=(6, 0))
        result_cols = ("pair", "fault", "psm_up", "t_up", "psm_down", "t_down", "gap", "required", "status")
        self.results_tree = ttk.Treeview(results_box, columns=result_cols, show="headings", height=3)
        result_heads = {"pair": "Pair (up → down)", "fault": "Fault A", "psm_up": "PSM up", "t_up": "t up (s)", "psm_down": "PSM down", "t_down": "t down (s)", "gap": "Actual gap (s)", "required": "Required (s)", "status": "Status"}
        result_widths = {"pair": 120, "fault": 85, "psm_up": 70, "t_up": 75, "psm_down": 78, "t_down": 78, "gap": 90, "required": 85, "status": 75}
        for c in result_cols:
            self.results_tree.heading(c, text=result_heads[c])
            self.results_tree.column(c, width=result_widths[c], minwidth=55, anchor="center")
        result_scroll = ttk.Scrollbar(results_box, orient="horizontal", command=self.results_tree.xview)
        self.results_tree.configure(xscrollcommand=result_scroll.set)
        result_scroll.pack(side="bottom", fill="x")
        self.results_tree.pack(fill="x", expand=True)
        self.status_var = tk.StringVar(value="Add two or more relays to begin coordination.")
        status = ttk.Label(right, textvariable=self.status_var, foreground="#49665b", wraplength=500)
        status.pack(anchor="w", pady=(5, 0))
        right.bind("<Configure>", lambda e: status.configure(wraplength=max(200, e.width-25)))
        self.canvas.get_tk_widget().pack(fill="both", expand=True, before=toolbar_frame)

    def _plot_empty(self) -> None:
        self.ax.clear()
        self.ax.set_xscale("log")
        self.ax.set_yscale("log")
        self.ax.set_xlabel("Primary fault current (A)")
        self.ax.set_ylabel("Relay operating time (s)")
        self.ax.set_title("Time–current characteristic (TCC)")
        self.ax.grid(True, which="both", linestyle="--", alpha=0.35)
        self.ax.text(0.5, 0.5, "Add relay data to display TCC curves", transform=self.ax.transAxes, ha="center", va="center", color="#666")
        self.canvas.draw_idle()

    def _selected_index(self) -> Optional[int]:
        selection = self.relay_tree.selection()
        if not selection:
            return None
        try:
            return int(selection[0])
        except ValueError:
            return None

    def _refresh_relay_tree(self) -> None:
        self.relay_count.set(f"{len(self.relays)} saved relays")
        for item in self.relay_tree.get_children():
            self.relay_tree.delete(item)
        for i, r in enumerate(self.relays):
            curve_short = r.curve_type.replace("IEC ", "").replace(" Inverse", "")
            self.relay_tree.insert("", "end", iid=str(i), values=(
                r.name, r.manufacturer, f"{r.ct_primary:g}/{r.ct_secondary:g}",
                f"{r.pickup_secondary:g}", curve_short, f"{r.tms:.6f}",
                f"{r.zone_fault_current:g}" if r.zone_fault_current > 0 else "—"
            ))

    def _validate_editor(self) -> Relay:
        v = {k: var.get().strip() for k, var in self.vars.items()}
        if not v["name"]:
            raise ValueError("Relay name is required.")
        if not v["manufacturer"]:
            raise ValueError("Manufacturer is required (enter 'Generic IEC' for a standard IEC curve).")
        if not v["model"]:
            raise ValueError("Relay model is required (enter the exact model or 'IEC generic').")
        ct_primary = parse_positive(v["ct_primary"], "CT primary rating")
        ct_secondary = parse_positive(v["ct_secondary"], "CT secondary rating")
        pickup = parse_positive(v["pickup_secondary"], "Pickup / plug setting")
        max_load = parse_positive(v["max_load_primary"] or "0", "Maximum load current", allow_zero=True)
        tms = parse_positive(v["tms"], "TMS")
        tms_min = parse_positive(v["tms_min"], "Minimum TMS")
        tms_max = parse_positive(v["tms_max"], "Maximum TMS")
        zone_fault = parse_positive(v["zone_fault_current"] or "0", "Zone-end fault current", allow_zero=True)
        if tms_min > tms_max:
            raise ValueError("Minimum TMS cannot exceed maximum TMS.")
        if not tms_min <= tms <= tms_max:
            raise ValueError("Current TMS must be within the minimum and maximum TMS limits.")
        curve_type = v["curve_type"]
        if curve_type == "Manufacturer CSV" and len(self.editor_curve) < 2:
            raise ValueError("Import a manufacturer CSV curve before selecting Manufacturer CSV.")
        return Relay(
            name=v["name"], manufacturer=v["manufacturer"], model=v["model"],
            ct_primary=ct_primary, ct_secondary=ct_secondary,
            pickup_secondary=pickup, max_load_primary=max_load,
            curve_type=curve_type, tms=tms, tms_min=tms_min, tms_max=tms_max,
            zone_fault_current=zone_fault, custom_curve=[x[:] for x in self.editor_curve],
            custom_curve_path=self.editor_curve_path,
        )

    def _demo_candidate(self, count):
        """Generate a synthetic radial feeder, not manufacturer settings."""
        names = random.sample(range(100, 1000), count)
        ct = sorted(random.choices([200, 300, 400, 500, 600], k=count), reverse=True)
        faults = sorted(random.sample(range(3000, 9001, 100), count), reverse=True)
        return [Relay(f"R{names[i]}", "Generic IEC", "IEC generic", ct[i], 5,
                      5, round(ct[i]*random.uniform(.45,.75)), random.choice(CURVE_TYPES[:3]),
                      round(random.uniform(.05,.25), 3), .05, 1.0, faults[i]) for i in range(count)]

    def _demo_feasible(self, relays):
        times = [r.tms for r in relays]
        for i in range(len(relays)-1, 0, -1):
            up, down = relays[i-1:i+1]
            fault = down.zone_fault_current
            a, b = up.base_time(up.psm(fault)), down.base_time(down.psm(fault))
            if not (math.isfinite(a) and math.isfinite(b) and a > 0 and b > 0):
                return False
            t = times[i]*b
            times[i-1] = max(up.tms_min, (t+self._grading_requirement(t))/a)
            if times[i-1] > up.tms_max:
                return False
        return True

    def generate_demo(self):
        try:
            count = int(self.demo_count.get())
            if not 2 <= count <= 6: raise ValueError("Choose 2–6 demo relays.")
            self._grading_requirement(0)
            candidate = next((r for _ in range(3000) if self._demo_feasible(r := self._demo_candidate(count))), None)
            if candidate is None: raise ValueError("No feasible demo found for this margin. Try 0.40 s or fewer relays.")
        except ValueError as e:
            messagebox.showerror("Demo feeder", str(e), parent=self.root); return
        if self.relays and not messagebox.askyesno("Replace feeder?", "Replace the current relay list with a synthetic demo? Save your project first if needed.", parent=self.root): return
        self.relays = candidate
        self._refresh_relay_tree(); self.clear_editor(); self._clear_results(); self.plot_curves()
        self.status_var.set(f"Generated {count} synthetic relays. Click Auto-tune TMS to coordinate them.")

    def random_relay(self):
        try:
            self._grading_requirement(0)
            existing = {r.name.casefold() for r in self.relays}
            for _ in range(3000):
                r = self._demo_candidate(1)[0]
                if r.name.casefold() in existing: continue
                if self.relays and self.relays[-1].zone_fault_current > 0 and r.zone_fault_current > self.relays[-1].zone_fault_current: continue
                if self._demo_feasible(self.relays + [r]): break
            else: raise ValueError("Cannot find a feasible additional relay. Check existing fault currents and TMS limits.")
        except ValueError as e:
            messagebox.showerror("Random relay", str(e), parent=self.root); return
        self.clear_editor()
        for key in self.vars: self.vars[key].set(str(getattr(r,key)))
        self.add_relay()

    def add_relay(self) -> None:
        """Always append a new relay, regardless of current selection."""
        try:
            relay = self._validate_editor()
        except ValueError as e:
            messagebox.showerror("Invalid relay data", str(e), parent=self.root)
            return
        if any(r.name.casefold() == relay.name.casefold() for r in self.relays):
            messagebox.showerror("Duplicate relay name", "Use a unique name for a new relay, or Update selected to edit an existing relay.", parent=self.root)
            return
        self.relays.append(relay)
        self._refresh_relay_tree()
        self.clear_editor()
        self._clear_results()
        self.status_var.set(f"Added {relay.name}. {len(self.relays)} relays saved in this project.")
        self.plot_curves()

    def update_selected_relay(self) -> None:
        """Update the relay currently selected in the relay list."""
        idx = self._selected_index()
        if idx is None or idx >= len(self.relays):
            messagebox.showinfo("Update relay", "Select a relay in the relay list first, then edit its fields and click Update selected.", parent=self.root)
            return
        try:
            relay = self._validate_editor()
        except ValueError as e:
            messagebox.showerror("Invalid relay data", str(e), parent=self.root)
            return
        if any(i != idx and r.name.casefold() == relay.name.casefold() for i, r in enumerate(self.relays)):
            messagebox.showerror("Duplicate relay name", "Another relay already uses this name.", parent=self.root)
            return
        self.relays[idx] = relay
        self.editing_index = idx
        self._refresh_relay_tree()
        self.relay_tree.selection_set(str(idx))
        self.relay_tree.focus(str(idx))
        self._clear_results()
        self.status_var.set(f"Updated {relay.name}. {len(self.relays)} relays retained.")
        self.plot_curves()

    def clear_editor(self) -> None:
        self.editing_index = None
        self.editor_curve = []
        self.editor_curve_path = ""
        defaults = {
            "name": "", "manufacturer": "Generic IEC", "model": "IEC generic",
            "ct_primary": "400", "ct_secondary": "5", "pickup_secondary": "5",
            "max_load_primary": "0", "curve_type": CURVE_TYPES[0], "tms": "0.10",
            "tms_min": "0.05", "tms_max": "1.00", "zone_fault_current": "0",
        }
        for k, value in defaults.items():
            self.vars[k].set(value)
        self.curve_status.set("No manufacturer CSV loaded")
        self.relay_tree.selection_remove(self.relay_tree.selection())
        self.update_button.state(["disabled"])
        self.relay_tree.focus("")

    def on_relay_select(self, _event: tk.Event) -> None:
        idx = self._selected_index()
        if idx is None or idx >= len(self.relays):
            self.update_button.state(["disabled"])
            return
        self.update_button.state(["!disabled"])
        r = self.relays[idx]
        self.editing_index = idx
        data = {
            "name": r.name, "manufacturer": r.manufacturer, "model": r.model,
            "ct_primary": str(r.ct_primary), "ct_secondary": str(r.ct_secondary),
            "pickup_secondary": str(r.pickup_secondary), "max_load_primary": str(r.max_load_primary),
            "curve_type": r.curve_type, "tms": str(r.tms), "tms_min": str(r.tms_min),
            "tms_max": str(r.tms_max), "zone_fault_current": str(r.zone_fault_current),
        }
        for k, value in data.items():
            self.vars[k].set(value)
        self.editor_curve = [x[:] for x in r.custom_curve]
        self.editor_curve_path = r.custom_curve_path
        if r.custom_curve_path:
            self.curve_status.set(f"CSV: {Path(r.custom_curve_path).name} ({len(r.custom_curve)} points, TMS=1 base curve)")
        elif r.curve_type == "Manufacturer CSV":
            self.curve_status.set(f"Imported curve loaded ({len(r.custom_curve)} points, TMS=1 base curve)")
        else:
            self.curve_status.set("Built-in IEC mathematical curve selected")

    def remove_selected(self) -> None:
        idx = self._selected_index()
        if idx is None:
            messagebox.showinfo("Remove relay", "Select a relay first.", parent=self.root)
            return
        name = self.relays[idx].name
        del self.relays[idx]
        self.editing_index = None
        self._refresh_relay_tree()
        self._clear_results()
        self.plot_curves()
        self.status_var.set(f"Removed {name}.")
        self.clear_editor()

    def move_selected(self, direction: int) -> None:
        idx = self._selected_index()
        if idx is None:
            return
        target = idx + direction
        if not 0 <= target < len(self.relays):
            return
        self.relays[idx], self.relays[target] = self.relays[target], self.relays[idx]
        self._refresh_relay_tree()
        self.relay_tree.selection_set(str(target))
        self.relay_tree.focus(str(target))
        self.editing_index = target
        self._clear_results()
        self.plot_curves()
        self.status_var.set("Relay order updated. Confirm the source-to-load sequence.")

    def import_curve(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.root, title="Select manufacturer TCC CSV",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")]
        )
        if not path:
            return
        try:
            curve = read_manufacturer_curve(path)
        except (OSError, ValueError) as e:
            messagebox.showerror("Could not import curve", str(e), parent=self.root)
            return
        self.editor_curve = curve
        self.editor_curve_path = path
        self.vars["curve_type"].set("Manufacturer CSV")
        self.curve_status.set(f"Loaded {Path(path).name}: {len(curve)} points (TMS=1 base curve)")
        messagebox.showinfo(
            "Manufacturer curve imported",
            "Curve points imported. Confirm the manufacturer/model fields and that the data is the exact relay's TMS=1 curve. The application scales time linearly by TMS.",
            parent=self.root,
        )

    def _grading_requirement(self, downstream_time: float) -> float:
        if self.grading_mode.get().startswith("Variable"):
            return 0.25 * downstream_time + 0.25
        return parse_positive(self.margin_var.get(), "Fixed grading margin", allow_zero=True)

    def _clear_results(self) -> None:
        for item in self.results_tree.get_children():
            self.results_tree.delete(item)
        self.last_checks = []

    @staticmethod
    def _fmt_time(value: float) -> str:
        return f"{value:.3f}" if math.isfinite(value) else "—"

    def _calculate_checks(self) -> list[dict]:
        checks: list[dict] = []
        if len(self.relays) < 2:
            return checks
        for i in range(1, len(self.relays)):
            up = self.relays[i - 1]
            down = self.relays[i]
            fault = down.zone_fault_current
            if fault <= 0:
                checks.append({"up": up, "down": down, "fault": fault, "status": "NO FAULT DATA"})
                continue
            psm_up = up.psm(fault)
            psm_down = down.psm(fault)
            t_up = up.operating_time(fault)
            t_down = down.operating_time(fault)
            if not math.isfinite(t_up) or not math.isfinite(t_down):
                checks.append({
                    "up": up, "down": down, "fault": fault, "psm_up": psm_up,
                    "psm_down": psm_down, "t_up": t_up, "t_down": t_down,
                    "gap": float("nan"), "required": float("nan"), "status": "NOT COORDINATED",
                })
                continue
            required = self._grading_requirement(t_down)
            gap = t_up - t_down
            status = "PASS" if gap + 1e-9 >= required else "FAIL"
            checks.append({
                "up": up, "down": down, "fault": fault, "psm_up": psm_up,
                "psm_down": psm_down, "t_up": t_up, "t_down": t_down,
                "gap": gap, "required": required, "status": status,
            })
        return checks

    def check_coordination(self) -> None:
        if len(self.relays) < 2:
            messagebox.showinfo("Coordination", "Add at least two relays in source-to-load order.", parent=self.root)
            return
        try:
            if self.grading_mode.get().startswith("Fixed"):
                parse_positive(self.margin_var.get(), "Fixed grading margin", allow_zero=True)
            checks = self._calculate_checks()
        except ValueError as e:
            messagebox.showerror("Coordination setting", str(e), parent=self.root)
            return
        self.last_checks = checks
        self._show_checks(checks)
        self.plot_curves(checks)
        valid = [c for c in checks if c["status"] != "NO FAULT DATA"]
        passed = sum(c["status"] == "PASS" for c in valid)
        self.status_var.set(f"Coordination check: {passed}/{len(valid)} adjacent pairs pass. 'NOT COORDINATED' means a pickup/curve-domain issue or missing calculation.")

    def auto_tune(self) -> None:
        if len(self.relays) < 2:
            messagebox.showinfo("Auto-tune", "Add at least two relays in source-to-load order.", parent=self.root)
            return
        try:
            if self.grading_mode.get().startswith("Fixed"):
                parse_positive(self.margin_var.get(), "Fixed grading margin", allow_zero=True)
        except ValueError as e:
            messagebox.showerror("Coordination setting", str(e), parent=self.root)
            return

        before = {r.name: r.tms for r in self.relays}
        tuning_messages: list[str] = []
        # Work from the remote/load end toward the source. Each relay's TMS is
        # selected after its downstream relay's TMS has already been established.
        for i in range(len(self.relays) - 1, 0, -1):
            up = self.relays[i - 1]
            down = self.relays[i]
            fault = down.zone_fault_current
            if fault <= 0:
                tuning_messages.append(f"{up.name}/{down.name}: missing zone-end fault current")
                continue
            psm_up = up.psm(fault)
            psm_down = down.psm(fault)
            t_down = down.operating_time(fault)
            base_up = up.base_time(psm_up)
            if psm_down <= 1 or not math.isfinite(t_down):
                tuning_messages.append(f"{up.name}/{down.name}: downstream relay is below pickup or outside its curve domain")
                continue
            if psm_up <= 1 or not math.isfinite(base_up) or base_up <= 0:
                tuning_messages.append(f"{up.name}/{down.name}: upstream relay is below pickup or outside its curve domain; backup cannot be calculated")
                continue
            required_margin = self._grading_requirement(t_down)
            required_tms = (t_down + required_margin) / base_up
            selected_tms = max(up.tms_min, required_tms)
            if selected_tms > up.tms_max:
                up.tms = up.tms_max
                tuning_messages.append(f"{up.name}: required TMS {required_tms:.3f} exceeds maximum {up.tms_max:.3f}")
            else:
                up.tms = selected_tms
                tuning_messages.append(f"{up.name}: TMS set to {up.tms:.3f}")

        self._refresh_relay_tree()
        self.clear_editor()
        checks = self._calculate_checks()
        self.last_checks = checks
        self._show_checks(checks)
        self.plot_curves(checks)
        passed = sum(c["status"] == "PASS" for c in checks)
        total = len(checks)
        summary = "; ".join(tuning_messages) if tuning_messages else "No pairs could be tuned. Check zone fault-current entries."
        self.status_var.set(f"Auto-tune finished: {passed}/{total} adjacent pairs pass.")
        self.canvas.draw()
        changes = "\n".join(f"{r.name}: {before[r.name]:.6f} → {r.tms:.6f}" for r in self.relays)
        report = f"{passed}/{total} adjacent pairs pass.\n\nTMS before → after:\n{changes}\n\n" + "\n".join(tuning_messages)
        if passed == total:
            messagebox.showinfo("Auto-tune completed", report, parent=self.root)
        else:
            messagebox.showwarning("Auto-tune incomplete", report, parent=self.root)

    def _show_checks(self, checks: list[dict]) -> None:
        for item in self.results_tree.get_children():
            self.results_tree.delete(item)
        for c in checks:
            if c["status"] == "NO FAULT DATA":
                values = (f"{c['up'].name} → {c['down'].name}", "—", "—", "—", "—", "—", "—", "—", c["status"])
            else:
                values = (
                    f"{c['up'].name} → {c['down'].name}", f"{c['fault']:.1f}",
                    f"{c['psm_up']:.2f}", self._fmt_time(c["t_up"]),
                    f"{c['psm_down']:.2f}", self._fmt_time(c["t_down"]),
                    self._fmt_time(c["gap"]), self._fmt_time(c["required"]), c["status"],
                )
            iid = self.results_tree.insert("", "end", values=values)
            self.results_tree.item(iid, tags=(c["status"].replace(" ", "_"),))
        self.results_tree.tag_configure("PASS", foreground="#303630")
        self.results_tree.tag_configure("FAIL", foreground="#303630")
        self.results_tree.tag_configure("NOT_COORDINATED", foreground="#303630")
        self.results_tree.tag_configure("NO_FAULT_DATA", foreground="#303630")

    def plot_curves(self, checks: Optional[list[dict]] = None) -> None:
        self.ax.clear()
        self.ax.set_xscale("log")
        self.ax.set_yscale("log")
        self.ax.set_xlabel("Primary fault current (A)")
        self.ax.set_ylabel("Operating time (s)")
        self.ax.set_title("Relay time–current characteristics (log–log)")
        self.ax.grid(True, which="both", linestyle="--", alpha=0.32)
        if not self.relays:
            self.canvas.draw_idle()
            return

        max_fault = max([r.zone_fault_current for r in self.relays] + [1.0])
        x_candidates = [r.pickup_primary for r in self.relays]
        xmin = max(min(x_candidates) * 1.005, 0.01)
        xmax = max(max_fault * 1.25, max(x_candidates) * 30.0, xmin * 10)
        plotted: dict[str, tuple[np.ndarray, np.ndarray, str]] = {}

        for r in self.relays:
            psm_low = 1.01
            if r.curve_type == "Manufacturer CSV" and len(r.custom_curve) >= 2:
                psm_low = max(psm_low, r.custom_curve[0][0])
                psm_high = r.custom_curve[-1][0]
            else:
                psm_high = max(2.0, min(500.0, xmax / r.pickup_primary))
            if psm_high <= psm_low:
                continue
            psm_values = np.logspace(np.log10(psm_low), np.log10(psm_high), 350)
            times = np.array([r.base_time(float(psm)) * r.tms for psm in psm_values])
            currents = psm_values * r.pickup_primary
            mask = np.isfinite(times) & (times > 0) & (currents > 0)
            if mask.sum() < 2:
                continue
            line, = self.ax.plot(currents[mask], times[mask], linewidth=2,
                                 label=f"{r.name} | TMS={r.tms:.3f}")
            plotted[r.name] = (currents[mask], times[mask], line.get_color())
            self.ax.axvline(r.pickup_primary, linestyle=":", linewidth=0.8, alpha=0.45, color=line.get_color())

        checks = checks if checks is not None else self.last_checks
        if checks:
            for c in checks:
                if c.get("status") == "NO FAULT DATA" or c.get("fault", 0) <= 0:
                    continue
                fault = c["fault"]
                up_t, down_t = c.get("t_up", float("nan")), c.get("t_down", float("nan"))
                up = c["up"]
                color = plotted.get(up.name, (None, None, "#333333"))[2]
                self.ax.axvline(fault, color=color, linestyle="--", linewidth=0.9, alpha=0.5)
                if math.isfinite(up_t) and up_t > 0:
                    self.ax.scatter([fault], [up_t], marker="^", s=48, color=color, zorder=5)
                if math.isfinite(down_t) and down_t > 0:
                    self.ax.scatter([fault], [down_t], marker="v", s=48, color=color, zorder=5)
                if math.isfinite(up_t) and math.isfinite(down_t) and up_t > 0 and down_t > 0:
                    y_mid = math.sqrt(up_t * down_t)
                    self.ax.annotate(f"Δt={up_t-down_t:.2f}s", (fault, y_mid), xytext=(5, 0),
                                     textcoords="offset points", fontsize=8, color=color)

        if self.ax.lines:
            self.ax.legend(loc="best", fontsize=8, framealpha=0.9)
        self.ax.set_xlim(left=xmin, right=xmax)
        self.figure.tight_layout()
        self.canvas.draw_idle()

    def save_project(self) -> None:
        if not self.relays:
            messagebox.showinfo("Save project", "There are no relays to save.", parent=self.root)
            return
        path = filedialog.asksaveasfilename(parent=self.root, title="Save TCC project", defaultextension=".json", filetypes=[("TCC project", "*.json")])
        if not path:
            return
        payload = {
            "app": APP_TITLE,
            "version": 1,
            "grading_mode": self.grading_mode.get(),
            "grading_margin_s": self.margin_var.get(),
            "relays": [r.to_dict() for r in self.relays],
        }
        try:
            Path(path).write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except OSError as e:
            messagebox.showerror("Save project", str(e), parent=self.root)
            return
        self.status_var.set(f"Project saved: {path}")

    def load_project(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, title="Load TCC project", filetypes=[("TCC project", "*.json"), ("All files", "*.*")])
        if not path:
            return
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            relays = [Relay.from_dict(item) for item in payload.get("relays", [])]
            for r in relays:
                if r.ct_primary <= 0 or r.ct_secondary <= 0 or r.pickup_secondary <= 0:
                    raise ValueError(f"Invalid CT/pickup values in relay {r.name}.")
                if r.curve_type == "Manufacturer CSV" and len(r.custom_curve) < 2:
                    raise ValueError(f"Manufacturer curve data missing for relay {r.name}.")
        except (OSError, json.JSONDecodeError, TypeError, ValueError) as e:
            messagebox.showerror("Load project", f"Could not load project:\n{e}", parent=self.root)
            return
        self.relays = relays
        self.grading_mode.set(payload.get("grading_mode", "Fixed CDT"))
        self.margin_var.set(str(payload.get("grading_margin_s", "0.40")))
        self.editing_index = None
        self._refresh_relay_tree()
        self._clear_results()
        self.clear_editor()
        self.plot_curves()
        self.status_var.set(f"Loaded {len(relays)} relays from {Path(path).name}.")


def main() -> None:
    root = tk.Tk()
    TCCApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
