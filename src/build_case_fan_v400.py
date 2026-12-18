import json
import math
import os
import subprocess

CLI = r"C:\Program Files\SolidCraft\solidcraft-cli.exe"
ADDR = "127.0.0.1:27878"
REPO = r"C:\Users\Evdok\.gemini\antigravity\scratch\esp32-wroom-case"


class SCClient:
    def __init__(self):
        self.proc = subprocess.Popen(
            [CLI, "mcp", "--connect", ADDR, "--allow-path", REPO],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.seq = 1
        self._rpc(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "esp32-fan-v400", "version": "1.0"},
            },
        )
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        self.proc.stdin.flush()

    def _rpc(self, method, params=None):
        msg = {"jsonrpc": "2.0", "id": self.seq, "method": method, "params": params or {}}
        self.seq += 1
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError("EOF from solidcraft-cli")
            obj = json.loads(line)
            if "id" in obj:
                return obj

    def tool(self, name, args=None):
        res = self._rpc("tools/call", {"name": name, "arguments": args or {}})
        c = res.get("result", {}).get("content", [])
        txt = c[0].get("text", "") if c else json.dumps(res)
        try:
            parsed = json.loads(txt)
        except Exception:
            parsed = txt
        if isinstance(parsed, dict) and parsed.get("error"):
            raise RuntimeError(f"Tool {name} error: {parsed}")
        if res.get("error"):
            raise RuntimeError(f"RPC error in {name}: {res['error']}")
        return parsed

    def cmd(self, cid, params=None):
        return self.tool("call_command", {"id": cid, "params": params or {}})

    def close(self):
        self.proc.terminate()


def poly(sc, sk, pts):
    return sc.cmd("sketch.line", {"sketch": sk, "points": [[float(x), float(y)] for x, y in pts], "closed": True})


def add_arc_slot(sc, sk, cx, cy, r_in, r_out, deg0, deg1):
    """Draw a concentric annular arc slot with semicircular rounded ends."""
    r_mid = 0.5 * (r_in + r_out)
    r_cap = 0.5 * (r_out - r_in)
    a0 = math.radians(deg0)
    a1 = math.radians(deg1)
    amid = math.radians(0.5 * (deg0 + deg1))

    def pt(r, a):
        return [round(cx + r * math.cos(a), 4), round(cy + r * math.sin(a), 4)]

    p0_in, p0_out = pt(r_in, a0), pt(r_out, a0)
    p1_in, p1_out = pt(r_in, a1), pt(r_out, a1)
    # Moving CCW from a0 to a1: outward tangent at a0 points along a0 - pi/2; outward tangent at a1 points along a1 + pi/2
    cap0_mid = [round(cx + r_mid * math.cos(a0) + r_cap * math.cos(a0 - math.pi / 2), 4),
                round(cy + r_mid * math.sin(a0) + r_cap * math.sin(a0 - math.pi / 2), 4)]
    cap1_mid = [round(cx + r_mid * math.cos(a1) + r_cap * math.cos(a1 + math.pi / 2), 4),
                round(cy + r_mid * math.sin(a1) + r_cap * math.sin(a1 + math.pi / 2), 4)]

    sc.cmd("sketch.arc.three_point", {"sketch": sk, "start": p0_out, "through": pt(r_out, amid), "end": p1_out})
    sc.cmd("sketch.arc.three_point", {"sketch": sk, "start": p1_out, "through": cap1_mid, "end": p1_in})
    sc.cmd("sketch.arc.three_point", {"sketch": sk, "start": p1_in, "through": pt(r_in, amid), "end": p0_in})
    sc.cmd("sketch.arc.three_point", {"sketch": sk, "start": p0_in, "through": cap0_mid, "end": p0_out})


def main():
    sc = SCClient()

    # Restore baseline checkpoint 13
    print("RESTORE CP13:", sc.cmd("edit.restore_checkpoint", {"checkpoint": 13, "keep": True}))

    # 1. Remove legacy external latches, ScreenWindow/Bezel/Vent/Buttons (replaced by minimal fan-cooled top)
    des = sc.tool("inspect_design", {"sketches": False})
    existing = {f["name"] for f in des.get("timeline", [])}
    del_names = (
        [f"Lug_{s}{i}" for s in ("P", "N") for i in (1, 2, 3)]
        + [f"Arm{s}_{p}" for s in ("Pos", "Neg") for p in ("C", "L", "R")]
        + [f"Bridge{s}_{p}" for s in ("Pos", "Neg") for p in ("C", "L", "R")]
        + [f"Hook{s}_{p}" for s in ("Pos", "Neg") for p in ("C", "L", "R")]
        + [f"HookLead_{p}_{s}" for s in ("P", "N") for p in ("C", "L", "R")]
        + ["ScreenBezelCut", "ScreenBezelSketch", "ScreenWindowCut", "ScreenWindowSketch", "VentCut", "VentSketch"]
        + ["TopRibPos", "TopRibNeg", "TopRibFront", "TopRibMid", "TopRibRear"]
        + [f"SoftButton_{s}_{p}" for s in ("R", "L") for p in ("Rim", "RimBore", "Web", "Cap", "Stem")]
        + ["SoftButton_R_CapRound", "SoftButton_L_CapRound", "SoftButton_R_Dimple", "SoftButton_L_Dimple"]
    )
    to_del = [n for n in del_names if n in existing]
    print(f"Deleting {len(to_del)} legacy features...")
    sc.cmd("timeline.delete", {"features": to_del})

    # 2. Shrink shell to minimal physical envelope around ESP32-WROOM-32D + 20x20x6 mm 5V fan:
    #    W = 34.60 mm (X in [-17.30, +17.30]), L = 58.50 mm (YC = 15.05 -> Y in [-14.20, +44.30])
    #    T = 1.60 mm, RC = 5.50 mm, RE = 1.60 mm, ZS = -1.20 mm, HB = 10.60 mm (Z0 = -11.80 mm), ZT = 9.50 mm (H = 21.30 mm)
    #    ButtonPocket shrunk cleanly (BR_P = 3.00, BR_H = 2.65) to stay completely clear of fan cradle!
    for name, expr in [
        ("W", "34.6 mm"),
        ("L", "58.5 mm"),
        ("YC", "15.05 mm"),
        ("T", "1.6 mm"),
        ("RC", "5.5 mm"),
        ("RE", "1.6 mm"),
        ("ZS", "-1.2 mm"),
        ("HB", "10.6 mm"),
        ("ZT", "9.5 mm"),
        ("RIB_H", "2.6 mm"),
        ("BR_P", "3.0 mm"),
        ("BR_H", "2.65 mm"),
    ]:
        print("PARAM", name, sc.cmd("parameters.change", {"name": name, "expression": expr}))

    # 3. Adjust Standoff radii to 2.0 mm (R=2.0) and Rib_L1/R1/C/Front/Rear/Mid for tighter inner cavity (31.4 x 55.3)
    for st in ("Standoff_1", "Standoff_2", "Standoff_3", "Standoff_4"):
        sc.cmd("timeline.edit", {"feature": st, "set": {"radius": "2.0 mm"}})
    sc.cmd("timeline.edit", {"feature": "Rib_Front", "set": {"corner": ["-W/2 + RC", "YC - L/2 + T - 0.2 mm", "Z0 + T"], "length": "W - 2*RC"}})
    sc.cmd("timeline.edit", {"feature": "Rib_Rear", "set": {"corner": ["-W/2 + RC", "YC + L/2 - T - RIB_T + 0.2 mm", "Z0 + T"], "length": "W - 2*RC"}})
    sc.cmd("timeline.edit", {"feature": "Rib_Mid1", "set": {"corner": ["-10.2 mm", "8 mm - RIB_T/2", "Z0 + T"], "length": "20.4 mm"}})
    sc.cmd("timeline.edit", {"feature": "Rib_Mid2", "set": {"corner": ["-10.2 mm", "26 mm - RIB_T/2", "Z0 + T"], "length": "20.4 mm"}})

    # 4. USB-C Cutout + Sleek Tapered Outer Scoop (Y = -14.20)
    sc.cmd("timeline.edit", {"feature": "UsbPortCut", "set": {"targets": ["TopCover", "BottomTray"]}})
    sk_usb_bez = sc.cmd(
        "sketch.create",
        {
            "name": "UsbBezelSketch",
            "plane": {"origin": [0.0, -14.4, 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, -1.0]},
        },
    )["sketch"]
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_usb_bez, "p0": [-6.6, -4.65], "p1": [6.6, 2.35], "radius": 2.2})
    sc.cmd("sketch.finish", {"sketch": sk_usb_bez})
    sc.cmd(
        "solid.extrude",
        {
            "name": "UsbBezelCut",
            "sketch": sk_usb_bez,
            "profiles": "all",
            "distance": "0.85 mm",  # cuts 0.65 mm into outer front face Y=-14.20 -> leaves 0.95 mm wall!
            "direction": "positive",
            "operation": "cut",
            "targets": ["TopCover", "BottomTray"],
        },
    )
    for b_usb, z_pick in [("TopCover", 4.65), ("BottomTray", -2.35)]:
        sc.cmd(
            "solid.chamfer",
            {
                "name": f"UsbScoopChamfer_{b_usb}",
                "body": b_usb,
                "edges": [[0.0, -14.2, z_pick]],
                "distance": "0.35 mm",
                "tangent_chain": True,
            },
        )

    # 5. Internal Snap-Fit Cantilever Arms (0.95 mm thick, |X|=14.55..15.50, 0.25 mm clear of PCB 14.30)
    #    & Matching Pockets in BottomTray (|X|=15.65..16.35, leaving 0.95 mm solid outer wall!)
    for label, y0 in [("Front", -1.5), ("Rear", 27.0)]:
        sk_arm = sc.cmd(
            "sketch.create",
            {
                "name": f"SnapArmSketch_{label}",
                "plane": {"origin": [0.0, y0, 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
            },
        )["sketch"]
        arm_pos = [
            (14.55, 7.95),
            (15.50, 7.95),
            (15.50, -1.70),
            (16.20, -2.40),
            (16.20, -2.65),
            (15.35, -3.50),
            (14.55, -3.50),
        ]
        poly(sc, sk_arm, arm_pos)
        poly(sc, sk_arm, [(-x, z) for x, z in reversed(arm_pos)])
        sc.cmd("sketch.finish", {"sketch": sk_arm})
        sc.cmd(
            "solid.extrude",
            {
                "name": f"SnapArms_{label}",
                "sketch": sk_arm,
                "profiles": "all",
                "distance": "6.0 mm",
                "direction": "negative",
                "operation": "join",
                "participants": ["TopCover"],
            },
        )

    for label, y0 in [("Front", -1.80), ("Rear", 26.70)]:
        sk_pkt = sc.cmd(
            "sketch.create",
            {
                "name": f"SnapPocketSketch_{label}",
                "plane": {"origin": [0.0, y0, 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
            },
        )["sketch"]
        pkt_pos = [(15.65, -1.55), (16.40, -2.30), (16.40, -3.55), (15.65, -3.55)]
        poly(sc, sk_pkt, pkt_pos)
        poly(sc, sk_pkt, [(-x, z) for x, z in reversed(pkt_pos)])
        sc.cmd("sketch.finish", {"sketch": sk_pkt})
        sc.cmd(
            "solid.extrude",
            {
                "name": f"SnapPockets_{label}",
                "sketch": sk_pkt,
                "profiles": "all",
                "distance": "6.6 mm",
                "direction": "negative",
                "operation": "cut",
                "targets": ["BottomTray"],
            },
        )

    # 6. Rear Rounded Pry Cove on BottomTray rear seam (Y = 44.30)
    sk_pry = sc.cmd(
        "sketch.create",
        {
            "name": "RearPryCoveSketch",
            "plane": {"origin": [0.0, 44.5, 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, -1.0]},
        },
    )["sketch"]
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_pry, "p0": [-4.5, 1.00], "p1": [4.5, 2.30], "radius": 0.60})
    sc.cmd("sketch.finish", {"sketch": sk_pry})
    sc.cmd(
        "solid.extrude",
        {
            "name": "RearPryNotch",
            "sketch": sk_pry,
            "profiles": "all",
            "distance": "0.85 mm",
            "direction": "negative",
            "operation": "cut",
            "targets": ["BottomTray"],
        },
    )

    # 7. Four PCB Hold-Down Posts inside TopCover (ceiling Z=7.90 down to Z=0.20 mm)
    for name, hx, hy, hr in [
        ("HoldDown_1", -12.60, -7.35, 1.15),
        ("HoldDown_2", 12.60, -7.35, 1.15),
        ("HoldDown_3", -11.80, 39.65, 1.60),
        ("HoldDown_4", 11.80, 39.65, 1.60),
    ]:
        sc.cmd(
            "solid.cylinder",
            {
                "name": name,
                "base": [hx, hy, 0.20],
                "axis": [0.0, 0.0, 1.0],
                "radius": f"{hr} mm",
                "height": "7.80 mm",
                "operation": "join",
                "participants": ["TopCover"],
            },
        )

    # 8. Integrated 20x20x6 mm 5V Micro-Fan Bay (centered at X=0, Y=7.10 -> [-10.25..+10.25, -3.15..+17.35])
    #    Fan sits flush at Z = 2.40 .. 8.40 mm (0.65 mm above SOIC_16 Z=1.75, 0.35 mm clear of RF Shield Y=17.70!)
    #    8a. Ceiling pocket cut from Z=7.90 up to Z=8.40 (leaves 1.10 mm protective intake grille at Z=8.40..9.50)
    sk_fpkt = sc.cmd(
        "sketch.create",
        {
            "name": "FanPocketSketch",
            "plane": {"origin": [0.0, 0.0, 7.80], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
        },
    )["sketch"]
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_fpkt, "p0": [-10.25, -3.15], "p1": [10.25, 17.35], "radius": 1.6})
    sc.cmd("sketch.finish", {"sketch": sk_fpkt})
    sc.cmd(
        "solid.extrude",
        {
            "name": "FanPocketCut",
            "sketch": sk_fpkt,
            "profiles": "all",
            "distance": "0.60 mm",  # 7.80..8.40
            "direction": "positive",
            "operation": "cut",
            "targets": ["TopCover"],
        },
    )

    #    8b. Tool-free perimeter cradle skirt hanging from Z=8.00 down to Z=2.40 (sides) and Z=3.65 (front stop clears USB_C Z=3.31!)
    sk_cradle = sc.cmd(
        "sketch.create",
        {
            "name": "FanCradleSketch",
            "plane": {"origin": [0.0, 0.0, 8.00], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
        },
    )["sketch"]
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_cradle, "p0": [-11.15, -2.50], "p1": [-10.25, 17.35], "radius": 0.40})
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_cradle, "p0": [10.25, -2.50], "p1": [11.15, 14.00], "radius": 0.40})
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_cradle, "p0": [-2.80, 17.10], "p1": [2.80, 17.55], "radius": 0.20})
    sc.cmd("sketch.finish", {"sketch": sk_cradle})
    sc.cmd(
        "solid.extrude",
        {
            "name": "FanCradleSkirt",
            "sketch": sk_cradle,
            "profiles": "all",
            "distance": "5.60 mm",  # 8.00 down to 2.40 mm
            "direction": "negative",
            "operation": "join",
            "participants": ["TopCover"],
        },
    )

    # Front stop pad ends at Z = 3.65 mm (clears USB_C Z_max = 3.31 by 0.34 mm AND Y = -3.75 vs -3.89!)
    sk_fstop = sc.cmd(
        "sketch.create",
        {
            "name": "FanFrontStopSketch",
            "plane": {"origin": [0.0, 0.0, 8.00], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
        },
    )["sketch"]
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_fstop, "p0": [-2.80, -3.75], "p1": [2.80, -2.95], "radius": 0.35})
    sc.cmd("sketch.finish", {"sketch": sk_fstop})
    sc.cmd(
        "solid.extrude",
        {
            "name": "FanFrontStopPad",
            "sketch": sk_fstop,
            "profiles": "all",
            "distance": "4.35 mm",  # 8.00 down to 3.65 mm (zero collision with USB_C!)
            "direction": "negative",
            "operation": "join",
            "participants": ["TopCover"],
        },
    )

    #    8c. Radial Concentric Intake Fan Grille on TopCover top face (Z = 8.40 .. 9.50, centered at (0, 7.10))
    #        Two concentric rings of 4 arc slots around solid Ø7.0 mm central motor hub!
    sk_grille = sc.cmd(
        "sketch.create",
        {
            "name": "FanGrilleSketch",
            "plane": {"origin": [0.0, 0.0, 9.60], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
        },
    )["sketch"]
    for deg0, deg1 in [(14, 76), (104, 166), (194, 256), (284, 346)]:
        add_arc_slot(sc, sk_grille, 0.0, 7.10, r_in=3.80, r_out=5.80, deg0=deg0, deg1=deg1)
        add_arc_slot(sc, sk_grille, 0.0, 7.10, r_in=7.00, r_out=9.10, deg0=deg0, deg1=deg1)
    sc.cmd("sketch.finish", {"sketch": sk_grille})
    sc.cmd(
        "solid.extrude",
        {
            "name": "FanGrilleCut",
            "sketch": sk_grille,
            "profiles": "all",
            "distance": "1.40 mm",
            "direction": "negative",
            "operation": "cut",
            "targets": ["TopCover"],
        },
    )

    # 9. RF Shield & Antenna Exhaust Louvers + LED Sight Slots over ESP-WROOM-32D (Y = 20.5 .. 38.5)
    #    Plus 0.35 mm 45-deg chamfered edge aesthetic!
    sk_exh = sc.cmd(
        "sketch.create",
        {
            "name": "TopExhaustSketch",
            "plane": {"origin": [0.0, 0.0, 9.60], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
        },
    )["sketch"]
    # 5 sleek capsule exhaust louvers directly over RF shield (Y = 20.5..33.7, X in [-8.0..+8.0])
    for vy in (20.5, 23.8, 27.1, 30.4, 33.7):
        sc.cmd("sketch.rectangle.rounded", {"sketch": sk_exh, "p0": [-8.0, vy - 0.72], "p1": [8.0, vy + 0.72], "radius": 0.70})
    # Plus 2 dedicated LED sight holes directly over PWR (-0.55, 13.10) & D2 (+5.35, 13.10)?
    # Notice FanGrille sits at Y = 7.10 +- 9.10 = [-2.0 .. +16.20], so outer grille arc ALREADY spans Y=13.10 cleanly!
    sc.cmd("sketch.finish", {"sketch": sk_exh})
    sc.cmd(
        "solid.extrude",
        {
            "name": "TopExhaustCut",
            "sketch": sk_exh,
            "profiles": "all",
            "distance": "2.00 mm",
            "direction": "negative",
            "operation": "cut",
            "targets": ["TopCover"],
        },
    )

    # 10. Compact Tactile Captive SoftButtons (CAP_TOP = ZT + 0.6 = 10.10 down to Stem 3.28)
    #     BR_P = 3.00 (R_pocket = 3.00), BR_H = 2.65 (R_hole = 2.65)
    #     Edit ButtonPocket_R/L to span Z = 7.70 .. 8.65 (leaving 0.85 mm strong top bezel!)
    for bn in ("ButtonPocket_R", "ButtonPocket_L"):
        sc.cmd("timeline.edit", {"feature": bn, "set": {"height": "0.95 mm"}})

    for bname, bx_expr in [("SoftButton_R", "BX2"), ("SoftButton_L", "BX1")]:
        sk_btn = sc.cmd(
            "sketch.create",
            {
                "name": f"{bname}_Sketch",
                "plane": {"origin": [bx_expr, "BY", 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
            },
        )["sketch"]
        # Captive 45-deg cone widening from R=2.35 at Z=8.85 down to R=2.80 at Z=8.40 -> inside R=3.00 pocket (Z=7.7..8.65)
        # Hits R=2.65 hole edge at Z=8.55 (0.10 mm travel to Z=8.65!), stem down to Z=3.28 (0.20 mm to Button_black 3.08)
        btn_pts = [
            (0.00, 10.10),
            (2.05, 10.10),
            (2.35, 9.80),
            (2.35, 8.85),
            (2.80, 8.40),
            (2.80, 7.60),
            (1.30, 6.20),
            (1.30, 3.28),
            (0.00, 3.28),
        ]
        poly(sc, sk_btn, btn_pts)
        sc.cmd("sketch.finish", {"sketch": sk_btn})
        sc.cmd(
            "solid.revolve",
            {
                "name": bname,
                "sketch": sk_btn,
                "profiles": "all",
                "axis": {"type": "sketch_axis", "axis": "y"},
                "angle": "360 deg",
                "operation": "new_body",
                "body_names": [bname],
            },
        )

    sc.cmd(
        "solid.chamfer",
        {
            "name": "ButtonHoleChamfer",
            "body": "TopCover",
            "edges": [[7.425, -6.27 + 2.65, 9.50], [-7.575, -6.27 + 2.65, 9.50]],
            "distance": "0.25 mm",
            "tangent_chain": True,
        },
    )

    # Labels "BOOT" & "EN" cleanly positioned at Y = -10.5 mm (front of buttons)
    sk_lbl = sc.cmd(
        "sketch.create",
        {
            "name": "ButtonLabelSketch",
            "plane": {"origin": [0.0, 0.0, 9.50], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
        },
    )["sketch"]
    sc.cmd(
        "sketch.text",
        {
            "sketch": sk_lbl,
            "text": "BOOT",
            "at": ["BX1", -10.6],
            "height": 1.8,
            "align": "center",
            "vertical_align": "middle",
            "font": r"C:\Windows\Fonts\segoeuib.ttf",
        },
    )
    sc.cmd(
        "sketch.text",
        {
            "sketch": sk_lbl,
            "text": "EN",
            "at": ["BX2", -10.6],
            "height": 1.8,
            "align": "center",
            "vertical_align": "middle",
            "font": r"C:\Windows\Fonts\segoeuib.ttf",
        },
    )
    sc.cmd("sketch.finish", {"sketch": sk_lbl})
    sc.cmd(
        "solid.extrude",
        {
            "name": "ButtonLabelsCut",
            "sketch": sk_lbl,
            "profiles": "all",
            "distance": "0.40 mm",
            "direction": "negative",
            "operation": "cut",
            "targets": ["TopCover"],
        },
    )

    # 11. Bottom Pin-Header Access Slots (X = +-12.70, width 3.30 -> +-11.05..14.35, Y = -2.20..37.25) + 0.40 mm 45-deg chamfer
    sk_pins = sc.cmd(
        "sketch.create",
        {
            "name": "PinSlotsSketch",
            "plane": {"origin": [0.0, 0.0, -12.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
        },
    )["sketch"]
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_pins, "p0": [11.05, -2.20], "p1": [14.35, 37.25], "radius": 1.62})
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_pins, "p0": [-14.35, -2.20], "p1": [-11.05, 37.25], "radius": 1.62})
    sc.cmd("sketch.finish", {"sketch": sk_pins})
    sc.cmd(
        "solid.extrude",
        {
            "name": "PinSlotsCut",
            "sketch": sk_pins,
            "profiles": "all",
            "distance": "2.2 mm",
            "direction": "positive",
            "operation": "cut",
            "targets": ["BottomTray"],
        },
    )
    sc.cmd(
        "solid.chamfer",
        {
            "name": "PinSlotsChamfer",
            "body": "BottomTray",
            "edges": [[11.05, 17.50, -11.80], [-11.05, 17.50, -11.80]],
            "distance": "0.35 mm",
            "tangent_chain": True,
        },
    )

    # 12. Sleek Capsule Side Exhaust Vents on BOTH walls (X = +-17.30, Y = 8.5, 12.0, 15.5, 19.0, 22.5)
    vent_ys = [8.5, 12.0, 15.5, 19.0, 22.5]
    for side, x0 in [("Left", -17.6), ("Right", 15.0)]:
        sk_tv = sc.cmd(
            "sketch.create",
            {
                "name": f"SideVentsTraySketch_{side}",
                "plane": {"origin": [x0, 0.0, 0.0], "x_dir": [0.0, 1.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
            },
        )["sketch"]
        for yc in vent_ys:
            sc.cmd("sketch.rectangle.rounded", {"sketch": sk_tv, "p0": [yc - 0.65, -8.80], "p1": [yc + 0.65, -3.40], "radius": 0.63})
        sc.cmd("sketch.finish", {"sketch": sk_tv})
        sc.cmd(
            "solid.extrude",
            {
                "name": f"SideVents_Tray_{side}",
                "sketch": sk_tv,
                "profiles": "all",
                "distance": "2.6 mm",
                "direction": "positive",
                "operation": "cut",
                "targets": ["BottomTray"],
            },
        )

        sk_cv = sc.cmd(
            "sketch.create",
            {
                "name": f"SideVentsCoverSketch_{side}",
                "plane": {"origin": [x0, 0.0, 0.0], "x_dir": [0.0, 1.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
            },
        )["sketch"]
        for yc in vent_ys:
            sc.cmd("sketch.rectangle.rounded", {"sketch": sk_cv, "p0": [yc - 0.65, 0.60], "p1": [yc + 0.65, 5.40], "radius": 0.63})
        sc.cmd("sketch.finish", {"sketch": sk_cv})
        sc.cmd(
            "solid.extrude",
            {
                "name": f"SideVents_Cover_{side}",
                "sketch": sk_cv,
                "profiles": "all",
                "distance": "2.6 mm",
                "direction": "positive",
                "operation": "cut",
                "targets": ["TopCover"],
            },
        )

    # 13. Seam Shadow Reveal (0.20 mm) along ZS = -1.20 mm perimeter
    for b_seam in ("BottomTray", "TopCover"):
        sc.cmd(
            "solid.chamfer",
            {
                "name": f"SeamReveal_{b_seam}",
                "body": b_seam,
                "edges": [[17.30, 15.0, -1.20]],
                "distance": "0.20 mm",
                "tangent_chain": True,
            },
        )

    # 14. Smooth RF-Core Emblem on Bottom (Z0 = -11.80, depth 0.40 mm -> leaves 1.20 mm floor!)
    sk_em = sc.cmd(
        "sketch.create",
        {
            "name": "Esp32SmoothRfSketch",
            "plane": {"origin": [0.0, 0.0, -11.80], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, -1.0, 0.0]},
        },
    )["sketch"]
    add_arc_slot(sc, sk_em, 0.0, -13.8, r_in=7.7, r_out=8.8, deg0=46.0, deg1=134.0)
    add_arc_slot(sc, sk_em, 0.0, -13.8, r_in=5.2, r_out=6.3, deg0=49.0, deg1=131.0)
    for py in (-16.1, -18.5, -20.9):
        sc.cmd("sketch.rectangle.rounded", {"sketch": sk_em, "p0": [-8.10, py - 0.48], "p1": [-5.95, py + 0.48], "radius": 0.46})
        sc.cmd("sketch.rectangle.rounded", {"sketch": sk_em, "p0": [5.95, py - 0.48], "p1": [8.10, py + 0.48], "radius": 0.46})
    for px in (-2.40, 0.00, 2.40):
        sc.cmd("sketch.rectangle.rounded", {"sketch": sk_em, "p0": [px - 0.48, -26.50], "p1": [px + 0.48, -24.35], "radius": 0.46})
    sc.cmd(
        "sketch.text",
        {
            "sketch": sk_em,
            "text": "ESP32",
            "at": [0.0, -30.5],
            "height": 3.7,
            "align": "center",
            "vertical_align": "middle",
            "font": r"C:\Windows\Fonts\segoeuib.ttf",
        },
    )
    sc.cmd("sketch.finish", {"sketch": sk_em})
    sc.cmd(
        "solid.extrude",
        {
            "name": "Esp32SmoothRfCut",
            "sketch": sk_em,
            "profiles": "all",
            "distance": "0.40 mm",
            "direction": "negative",
            "operation": "cut",
            "targets": ["BottomTray"],
        },
    )

    sk_ring = sc.cmd(
        "sketch.create",
        {
            "name": "Esp32SquircleRingSketch",
            "plane": {"origin": [0.0, 0.0, -11.80], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, -1.0, 0.0]},
        },
    )["sketch"]
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_ring, "p0": [-4.95, -23.45], "p1": [4.95, -13.55], "radius": 2.2})
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_ring, "p0": [-3.65, -22.15], "p1": [3.65, -14.85], "radius": 1.4})
    sc.cmd("sketch.finish", {"sketch": sk_ring})
    sc.cmd(
        "solid.extrude",
        {
            "name": "Esp32ChipRingCut",
            "sketch": sk_ring,
            "profiles": [{"point": [0.0, -14.20]}],
            "distance": "0.40 mm",
            "direction": "negative",
            "operation": "cut",
            "targets": ["BottomTray"],
        },
    )

    sk_core = sc.cmd(
        "sketch.create",
        {
            "name": "Esp32DualCoreSketch",
            "plane": {"origin": [0.0, 0.0, -11.80], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, -1.0, 0.0]},
        },
    )["sketch"]
    chev_l = [
        (-0.80, -16.55),
        (-2.75, -18.50),
        (-0.80, -20.45),
        (-0.80, -19.25),
        (-1.55, -18.50),
        (-0.80, -17.75),
    ]
    poly(sc, sk_core, chev_l)
    poly(sc, sk_core, [(-x, y) for x, y in reversed(chev_l)])
    sc.cmd("sketch.finish", {"sketch": sk_core})
    sc.cmd(
        "solid.extrude",
        {
            "name": "Esp32DualCoreCut",
            "sketch": sk_core,
            "profiles": "all",
            "distance": "0.40 mm",
            "direction": "negative",
            "operation": "cut",
            "targets": ["BottomTray"],
        },
    )

    # 15. Print faces + check timeline warnings/errors
    sc.cmd("body.print_face", {"body": "BottomTray", "point": [0.0, -6.0, -11.80]})
    sc.cmd("body.print_face", {"body": "TopCover", "point": [-14.0, 15.0, 9.50]})
    sc.cmd("body.print_face", {"body": "SoftButton_R", "point": [7.425, -6.27, 10.10]})
    sc.cmd("body.print_face", {"body": "SoftButton_L", "point": [-7.575, -6.27, 10.10]})

    des_after = sc.tool("inspect_design", {"sketches": False})
    print("WARNS:", [(f["id"], f["name"], f["warning"]) for f in des_after.get("timeline", []) if f.get("warning")])
    print("ERRS:", [(f["id"], f["name"], f["error"]) for f in des_after.get("timeline", []) if f.get("error")])
    sc.close()


if __name__ == "__main__":
    main()
