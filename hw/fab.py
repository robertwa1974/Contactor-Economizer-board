"""Fabrication outputs for JLCPCB: Gerbers + drill (zipped), BOM and CPL CSVs, 3D renders.

usage: python fab.py      (writes hw/fab/)
"""
import csv
import os
import subprocess
import zipfile
from collections import OrderedDict

import design

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "fab")
GERB = os.path.join(OUT, "gerbers")
HAND = {"J1", "J2", "J3", "J4"}   # through-hole: hand-soldered, kept out of the CPL
CLI = r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe"
PCB = os.path.join(HERE, "econ.kicad_pcb")


def run(*args):
    subprocess.run([CLI, *args], check=True, capture_output=True)


def gerbers():
    os.makedirs(GERB, exist_ok=True)
    for f in os.listdir(GERB):
        os.remove(os.path.join(GERB, f))
    layers = "F.Cu,B.Cu,F.Paste,B.Paste,F.SilkS,B.SilkS,F.Mask,B.Mask,Edge.Cuts"
    run("pcb", "export", "gerbers", "-l", layers, "--subtract-soldermask", "--no-x2", "--use-drill-file-origin",
        "-o", GERB + os.sep, PCB)
    run("pcb", "export", "drill", "--format", "excellon", "--drill-origin", "plot", "--excellon-units", "mm",
        "--excellon-separate-th", "--generate-map", "--map-format", "gerberx2", "-o", GERB + os.sep, PCB)
    z = os.path.join(OUT, "econ_gerbers_jlcpcb.zip")
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(os.listdir(GERB)):
            zf.write(os.path.join(GERB, f), f)
    return z


def bom():
    """JLCPCB BOM: Comment, Designator, Footprint, LCSC Part #.

    Grouped by LCSC number where there is one, since JLCPCB rejects an LCSC number that appears on
    two lines (e.g. "100n" and "100n 50V", both C14663). The first part's value is the comment.
    Parts without an LCSC number are grouped by value+footprint+MPN.
    """
    groups = OrderedDict()
    for p in design.parts:
        if not p["footprint"] or p["ref"].startswith(("#", "H")):
            continue
        fp = p["footprint"].split(":")[1]
        gk = p["lcsc"] or (p["value"], fp, p["mpn"])
        if gk not in groups:
            groups[gk] = ((p["value"], fp, p["lcsc"], p["mpn"]), [])
        groups[gk][1].append(p)
    groups = OrderedDict(groups.values())
    path = os.path.join(OUT, "econ_bom_jlcpcb.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #", "MPN", "Qty", "Notes"])
        for (val, fp, lcsc, mpn), ps in groups.items():
            refs = sorted((p["ref"] for p in ps), key=lambda r: (r.rstrip("0123456789"), int(r.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ#"))))
            uniq = {p["note"] for p in ps if p["note"]}
            if len(uniq) == 1 and all(p["note"] for p in ps):
                notes = uniq.pop()
            else:
                notes = "; ".join(f"{p['ref']}: {p['note']}" for p in ps if p["note"])
            if set(refs) & HAND:
                notes = ("HAND-SOLDER (not in CPL). " + notes).strip()
            w.writerow([val, ",".join(refs), fp, lcsc, mpn, len(ps), notes])
    return path


# JLCPCB's part models are not always oriented like KiCad's footprints. Degrees added to KiCad's
# rotation, matched on the start of the footprint name. These are the standard KiCad -> JLCPCB
# offsets for these packages. Anything not listed is passed through unchanged: check it in
# JLCPCB's placement preview and add it here.
ROT_FIX = (
    ("SOT-23", 180),      # SOT-23, SOT-23-5, SOT-23-6
    ("LQFP-", 270),
    ("TSSOP-", 270),
    ("Texas_HTSSOP-", 270),
    ("CP_Elec_", 180),
)


# JLCPCB's models differ between parts in the same package (AOD2610E vs AOD4185, TPS7B6950 and
# AP2112K vs UCC27517), so these override ROT_FIX by LCSC number. Found in JLCPCB's placement
# preview, 2026-11-30. Degrees added to KiCad's rotation (counter-clockwise positive).
ROT_FIX_LCSC = {
    "C282428": 270,   # AOD2610E, TO-252 (Q1, Q2)
    "C400894": 180,   # AOD4185, TO-252 (Q9)
    "C132202": 270,   # TPS7B6950, SOT-23-5 (U2)
    "C51118": 270,    # AP2112K-3.3, SOT-23-5 (U3)
}
LCSC_BY_REF = {p["ref"]: p["lcsc"] for p in design.parts}


def rot_fix(footprint, rot, ref=""):
    lcsc = LCSC_BY_REF.get(ref, "")
    if lcsc in ROT_FIX_LCSC:
        return (rot + ROT_FIX_LCSC[lcsc]) % 360
    for prefix, add in ROT_FIX:
        if footprint.startswith(prefix):
            return (rot + add) % 360
    return rot % 360


def cpl():
    """JLCPCB CPL: Designator, Mid X, Mid Y, Layer, Rotation (from KiCad's position file)."""
    tmp = os.path.join(OUT, "pos_raw.csv")
    run("pcb", "export", "pos", "--format", "csv", "--units", "mm", "--side", "both", "--use-drill-file-origin",
        "--exclude-dnp", "-o", tmp, PCB)
    path = os.path.join(OUT, "econ_cpl_jlcpcb.csv")
    with open(tmp, encoding="utf-8") as fi, open(path, "w", newline="", encoding="utf-8") as fo:
        r = csv.DictReader(fi)
        w = csv.writer(fo)
        w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for row in r:
            ref = row["Ref"]
            if ref in HAND or ref.startswith("H"):
                continue
            w.writerow([ref, row["PosX"] + "mm", row["PosY"] + "mm",
                        "Top" if row["Side"].lower() == "top" else "Bottom",
                        f'{rot_fix(row["Package"], float(row["Rot"]), ref):.6f}'])
    os.remove(tmp)
    return path


def renders():
    paths = []
    for side in ("top", "bottom"):
        p = os.path.join(OUT, f"econ_3d_{side}.png")
        try:
            run("pcb", "render", "--side", side, "--quality", "high", "--width", "1600", "--height", "1300",
                "--background", "opaque", "-o", p, PCB)
            paths.append(p)
        except subprocess.CalledProcessError as e:
            print("render failed:", e.stderr.decode(errors="replace")[:300])
    return paths


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    for f in (gerbers(), bom(), cpl(), *renders()):
        print("wrote", os.path.relpath(f, HERE))
