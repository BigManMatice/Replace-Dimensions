#!/usr/bin/env python3
"""
Replace Dimensions - Minecraft (NeoForge / Vanilla) world tool

Copies one or more dimensions (Overworld, Nether, End) from a SOURCE world
into a TARGET world. Everything else in the target (level.dat, player data,
the dimensions you did not pick) is left untouched.

Before anything is changed, the tool ALWAYS checks that every selected
dimension of the source world has actually been generated and saved. If one
has not, nothing is touched. The old dimension data of the target world is
moved to a backup folder first, and rolled back automatically on errors.

Where each dimension is stored inside a world folder:
    Overworld -> region/, entities/, poi/   (world root)
    Nether    -> DIM-1/
    End       -> DIM1/

Usage:
    GUI:   python replace_dimensions.py
    CLI:   python replace_dimensions.py <source_world> <target_world> [--dims end]
           --dims accepts: overworld, nether, end (comma separated) or "all"
    Check: python replace_dimensions.py --check <world>
"""

import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path

DIMENSIONS = {
    "overworld": {
        "label": "Overworld",
        "paths": ["region", "entities", "poi"],
        "region": "region",
        "execute_in": "minecraft:overworld",
    },
    "nether": {
        "label": "Nether",
        "paths": ["DIM-1"],
        "region": "DIM-1/region",
        "execute_in": "minecraft:the_nether",
    },
    "end": {
        "label": "End",
        "paths": ["DIM1"],
        "region": "DIM1/region",
        "execute_in": "minecraft:the_end",
    },
}


# ------------------------------------------------------------ world checks --
def is_world(path: Path) -> bool:
    return path.is_dir() and (path / "level.dat").is_file()


def is_world_open(path: Path) -> bool:
    """Best-effort check whether Minecraft currently has the world open."""
    lock = path / "session.lock"
    if not lock.exists():
        return False
    try:
        with open(lock, "r+b"):
            pass
        return False
    except OSError:
        return True


def count_chunks(world: Path, dim: str) -> int:
    """
    Count how many chunks are actually saved for a dimension.

    Reads the 4 KB location table at the start of every .mca region file;
    each non-zero entry is one saved chunk.
    """
    region_dir = Path(world) / DIMENSIONS[dim]["region"]
    if not region_dir.is_dir():
        return 0

    total = 0
    for mca in region_dir.glob("*.mca"):
        try:
            with open(mca, "rb") as f:
                header = f.read(4096)
        except OSError:
            continue
        for i in range(0, len(header) - 3, 4):
            if header[i:i + 4] != b"\x00\x00\x00\x00":
                total += 1
    return total


def check_dimension(world: Path, dim: str):
    """Return (loaded, chunk_count, message) for one dimension of a world."""
    region_dir = Path(world) / DIMENSIONS[dim]["region"]
    if not region_dir.is_dir():
        return False, 0, "no region folder (never generated or never saved)"
    chunks = count_chunks(world, dim)
    if chunks == 0:
        return False, 0, "region folder exists but has no saved chunks"
    return True, chunks, f"{chunks} chunk(s) saved"


def generate_hint(dim: str) -> str:
    where = DIMENSIONS[dim]["execute_in"]
    return (f"    execute in {where} run forceload add 0 0\n"
            f"    save-all flush")


def report_world(world: Path, title: str, log=print) -> dict:
    """Log the loaded status of all three dimensions. Returns {dim: loaded}."""
    world = Path(world)
    log(f"{title}: {world.name}")
    if not is_world(world):
        log("  Not a Minecraft world (no level.dat).")
        return {d: False for d in DIMENSIONS}
    result = {}
    for dim, info in DIMENSIONS.items():
        loaded, _, msg = check_dimension(world, dim)
        status = "LOADED    " if loaded else "NOT LOADED"
        log(f"  {info['label']:<10} {status} - {msg}")
        result[dim] = loaded
    return result


# --------------------------------------------------------------- replacing --
def parse_dims(text: str) -> list:
    text = text.strip().lower()
    if text == "all":
        return list(DIMENSIONS)
    dims = [d.strip() for d in text.split(",") if d.strip()]
    for d in dims:
        if d not in DIMENSIONS:
            raise ValueError(f"Unknown dimension '{d}'. Use: overworld, nether, end, all")
    return [d for d in DIMENSIONS if d in dims]  # keep a stable order


def replace_dimensions(source: Path, target: Path, dims, log=print):
    """
    Replace the chosen dimensions of target with those of source.
    Returns the backup folder path (or None if there was nothing to back up).
    """
    dims = [d for d in DIMENSIONS if d in dims]
    if not dims:
        raise ValueError("No dimension selected.")

    source, target = Path(source).resolve(), Path(target).resolve()
    if source == target:
        raise ValueError("Source and target are the same world.")
    if not is_world(source):
        raise ValueError(f"Source is not a Minecraft world (no level.dat): {source}")
    if not is_world(target):
        raise ValueError(f"Target is not a Minecraft world (no level.dat): {target}")
    if is_world_open(source) or is_world_open(target):
        raise RuntimeError(
            "One of the worlds seems to be in use. Close Minecraft / the server first."
        )

    # ---- mandatory check: every selected dimension must be loaded in source
    log("Checking that the selected dimensions are loaded in the source world ...")
    missing = []
    for dim in dims:
        loaded, _, msg = check_dimension(source, dim)
        log(f"  {DIMENSIONS[dim]['label']:<10} {'LOADED' if loaded else 'NOT LOADED'} - {msg}")
        if not loaded:
            missing.append(dim)
    if missing:
        lines = ["These dimensions are not generated/saved in the source world:"]
        for dim in missing:
            lines.append(f"\n{DIMENSIONS[dim]['label']} - run in that world:\n{generate_hint(dim)}")
        lines.append("\nNothing was changed.")
        raise ValueError("\n".join(lines))

    # ---- back up old data, then copy the new data in
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_root = target.parent / f"{target.name}_backup_{stamp}"
    n = 2
    while backup_root.exists():  # never reuse (or roll back into) an older backup
        backup_root = target.parent / f"{target.name}_backup_{stamp}_{n}"
        n += 1
    moved, copied = [], []

    try:
        for dim in dims:
            for rel in DIMENSIONS[dim]["paths"]:
                src_p, dst_p = source / rel, target / rel
                if dst_p.exists():
                    backup_p = backup_root / rel
                    backup_p.parent.mkdir(parents=True, exist_ok=True)
                    log(f"Backing up old {rel} ...")
                    shutil.move(str(dst_p), str(backup_p))
                    moved.append((dst_p, backup_p))
                if src_p.exists():
                    log(f"Copying new {rel} ...")
                    copied.append(dst_p)
                    shutil.copytree(src_p, dst_p)
    except Exception:
        log("Error - rolling back ...")
        for p in copied:
            shutil.rmtree(p, ignore_errors=True)
        for dst_p, backup_p in reversed(moved):
            if not dst_p.exists():
                shutil.move(str(backup_p), str(dst_p))
        shutil.rmtree(backup_root, ignore_errors=True)
        raise

    names = ", ".join(DIMENSIONS[d]["label"] for d in dims)
    log(f"Done! Replaced: {names}.")
    if moved:
        log(f"Old data was backed up to: {backup_root}")
    return backup_root if moved else None


# --------------------------------------------------------------------- GUI --
def run_gui():
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext

    root = tk.Tk()
    root.title("Replace Minecraft Dimensions")
    root.geometry("680x600")
    root.columnconfigure(0, weight=1)

    src_var, dst_var = tk.StringVar(), tk.StringVar()
    dim_vars = {d: tk.BooleanVar(value=(d == "end")) for d in DIMENSIONS}

    output = scrolledtext.ScrolledText(root, height=14, state="disabled")

    def log(msg):
        output.configure(state="normal")
        output.insert("end", msg + "\n")
        output.configure(state="disabled")
        output.see("end")
        root.update_idletasks()

    def refresh():
        """Always show the loaded status of all dimensions for chosen worlds."""
        s, t = src_var.get().strip(), dst_var.get().strip()
        if s:
            report_world(Path(s), "SOURCE", log)
        if t:
            report_world(Path(t), "TARGET", log)

    def browse(var, title):
        chosen = filedialog.askdirectory(title=title)
        if chosen:
            var.set(chosen)
            refresh()

    def row(label, var, r):
        tk.Label(root, text=label, anchor="w").grid(row=r, column=0, padx=10, pady=(12, 0), sticky="w")
        tk.Entry(root, textvariable=var, width=60).grid(row=r + 1, column=0, padx=10, sticky="we")
        tk.Button(root, text="Browse...", command=lambda: browse(var, label)).grid(
            row=r + 1, column=1, padx=(0, 10)
        )

    row("SOURCE world (take dimensions FROM this world):", src_var, 0)
    row("TARGET world (put dimensions INTO this world):", dst_var, 2)

    frame = tk.LabelFrame(root, text="Dimensions to replace")
    frame.grid(row=4, column=0, columnspan=2, padx=10, pady=12, sticky="we")
    for d, info in DIMENSIONS.items():
        tk.Checkbutton(frame, text=info["label"], variable=dim_vars[d]).pack(side="left", padx=15, pady=5)

    def go():
        s, t = src_var.get().strip(), dst_var.get().strip()
        dims = [d for d, v in dim_vars.items() if v.get()]
        if not s or not t:
            messagebox.showwarning("Missing info", "Choose both a source and a target world.")
            return
        if not dims:
            messagebox.showwarning("Missing info", "Select at least one dimension.")
            return
        names = ", ".join(DIMENSIONS[d]["label"] for d in dims)
        if not messagebox.askyesno(
            "Confirm",
            f"Replace [{names}] of:\n{t}\n\nwith the same from:\n{s}\n\n"
            "The old data will be backed up first. Continue?",
        ):
            return
        try:
            replace_dimensions(Path(s), Path(t), dims, log)
            messagebox.showinfo("Success", "Replacement finished successfully.")
        except Exception as e:
            log(f"ERROR: {e}")
            messagebox.showerror("Error", str(e))

    buttons = tk.Frame(root)
    buttons.grid(row=5, column=0, columnspan=2, padx=10, sticky="we")
    buttons.columnconfigure(0, weight=1)
    buttons.columnconfigure(1, weight=1)
    tk.Button(buttons, text="Check worlds", command=refresh, height=2).grid(
        row=0, column=0, padx=(0, 5), sticky="we")
    tk.Button(buttons, text="Replace selected", command=go, height=2).grid(
        row=0, column=1, padx=(5, 0), sticky="we")

    output.grid(row=6, column=0, columnspan=2, padx=10, pady=10, sticky="nsew")
    root.rowconfigure(6, weight=1)
    root.mainloop()


# --------------------------------------------------------------------- CLI --
def main():
    parser = argparse.ArgumentParser(
        description="Replace Overworld / Nether / End of a Minecraft world with those of another.")
    parser.add_argument("source", nargs="?", help="world to take dimensions FROM")
    parser.add_argument("target", nargs="?", help="world to put dimensions INTO")
    parser.add_argument("--dims", default="end",
                        help="overworld, nether, end (comma separated) or all (default: end)")
    parser.add_argument("--check", metavar="WORLD",
                        help="only report which dimensions of WORLD are generated/saved")
    parser.add_argument("--yes", action="store_true", help="skip the confirmation question")
    args = parser.parse_args()

    if args.check:
        result = report_world(Path(args.check), "WORLD")
        sys.exit(0 if all(result.values()) else 1)

    if args.source and args.target:
        try:
            dims = parse_dims(args.dims)
            report_world(Path(args.source), "SOURCE")
            report_world(Path(args.target), "TARGET")
            if not args.yes:
                names = ", ".join(DIMENSIONS[d]["label"] for d in dims)
                answer = input(f"\nReplace [{names}] in the target world? Type YES to continue: ")
                if answer.strip() != "YES":
                    print("Cancelled.")
                    sys.exit(1)
            replace_dimensions(Path(args.source), Path(args.target), dims)
        except Exception as e:
            print(f"ERROR: {e}")
            sys.exit(1)
    elif not args.source and not args.target:
        run_gui()
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
