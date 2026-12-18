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
                "clientInfo": {"name": "esp32-v300", "version": "1.0"},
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


def add_wifi_arc_capsule(sc, sk, cx, cy, r_mid, thick, half_deg):
    """Draw a smooth concentric Wi-Fi wave band with rounded pill end-caps."""
    r_out = r_mid + 0.5 * thick
    r_in = r_mid - 0.5 * thick
    r_cap = 0.5 * thick
    a0 = math.radians(90.0 - half_deg)  # right end angle (measured from +X toward +Y)
    a1 = math.radians(90.0 + half_deg)  # left end angle
    amid = math.radians(90.0)

    def pt(r, a):
        return [round(cx + r * math.cos(a), 4), round(cy + r * math.sin(a), 4)]

    # Right end cap midpoint (points outward along angle a0 - pi/2? Tangent to circle: a0)
    cap_r_mid = [
        round(cx + r_mid * math.cos(a0) + r_cap * math.cos(a0 - math.pi / 2), 4),
        round(cy + r_mid * math.sin(a0) + r_cap * math.sin(a0 - math.pi / 2), 4),
    ]
    cap_l_mid = [
        round(cx + r_mid * math.cos(a1) + r_cap * math.cos(a1 + math.pi / 2), 4),
        round(cy + r_mid * math.sin(a1) + r_cap * math.sin(a1 + math.pi / 2), 4),
    ]

    p_r_in = pt(r_in, a0)
    p_r_out = pt(r_out, a0)
    p_l_out = pt(r_out, a1)
    p_l_in = pt(r_in, a1)

    # Outer arc (left -> mid -> right)
    sc.cmd("sketch.arc.three_point", {"sketch": sk, "start": p_l_out, "through": pt(r_out, amid), "end": p_r_out})
    # Right rounded cap (r_out -> cap_r -> r_in)
    sc.cmd("sketch.arc.three_point", {"sketch": sk, "start": p_r_out, "through": cap_r_mid, "end": p_r_in})
    # Inner arc (right -> mid -> left)
    sc.cmd("sketch.arc.three_point", {"sketch": sk, "start": p_r_in, "through": pt(r_in, amid), "end": p_l_in})
    # Left rounded cap (r_in -> cap_l -> r_out)
    sc.cmd("sketch.arc.three_point", {"sketch": sk, "start": p_l_in, "through": cap_l_mid, "end": p_l_out})


def main():
    sc = SCClient()

    # Start cleanly from checkpoint 13 (original baseline design before v2 edits)
    print("RESTORE CP13:", sc.cmd("edit.restore_checkpoint", {"checkpoint": 13, "keep": True}))

    # 1. Delete legacy external latches, boxy ScreenBezelCut, and broken multi-cylinder buttons
    des = sc.tool("inspect_design", {"sketches": False})
    existing = {f["name"] for f in des.get("timeline", [])}
    del_names = (
        [f"Lug_{s}{i}" for s in ("P", "N") for i in (1, 2, 3)]
        + [f"Arm{s}_{p}" for s in ("Pos", "Neg") for p in ("C", "L", "R")]
        + [f"Bridge{s}_{p}" for s in ("Pos", "Neg") for p in ("C", "L", "R")]
        + [f"Hook{s}_{p}" for s in ("Pos", "Neg") for p in ("C", "L", "R")]
        + [f"HookLead_{p}_{s}" for s in ("P", "N") for p in ("C", "L", "R")]
        + ["ScreenBezelCut", "ScreenBezelSketch"]
        + [f"SoftButton_{s}_{p}" for s in ("R", "L") for p in ("Rim", "RimBore", "Web", "Cap", "Stem")]
        + ["SoftButton_R_CapRound", "SoftButton_L_CapRound", "SoftButton_R_Dimple", "SoftButton_L_Dimple"]
    )
    to_del = [n for n in del_names if n in existing]
    print(f"Deleting {len(to_del)} legacy features...")
    sc.cmd("timeline.delete", {"features": to_del})

    # 2. Streamlined Pebble Shell Parameters:
    #    RC = 6.5 mm corners, RE = 1.9 mm pillow top/bottom, SC_R = 2.0 mm window corners,
    #    ZS = -1.2 mm seam (HB = 11.8 mm -> Z0 = -13, ZT = 7), BR_P = 4.2 mm.
    for name, expr in [
        ("RC", "6.5 mm"),
        ("RE", "1.9 mm"),
        ("SC_R", "2.0 mm"),
        ("ZS", "-1.2 mm"),
        ("HB", "11.8 mm"),
        ("BR_P", "4.2 mm"),
    ]:
        print("PARAM", name, sc.cmd("parameters.change", {"name": name, "expression": expr}))

    # Make TopCoverTopEdge & BottomTrayBottomEdge G2 curvature-continuous if supported, else smooth rolling_ball
    # (Also note RC=6.5 & RE=1.9 already flow nicely!)

    # 3. Edit UsbPortCut, ButtonPockets, and trim Rib_Front/Rib_Rear inside larger RC=6.5 corners
    sc.cmd("timeline.edit", {"feature": "UsbPortCut", "set": {"targets": ["TopCover", "BottomTray"]}})
    sc.cmd("timeline.edit", {"feature": "Rib_Front", "set": {"corner": ["-W/2 + RC", "YC - L/2 + T - 0.2 mm", "Z0 + T"], "length": "W - 2*RC"}})
    sc.cmd("timeline.edit", {"feature": "Rib_Rear", "set": {"corner": ["-W/2 + RC", "YC + L/2 - T - RIB_T + 0.2 mm", "Z0 + T"], "length": "W - 2*RC"}})
    for bn in ("ButtonPocket_R", "ButtonPocket_L"):
        sc.cmd("timeline.edit", {"feature": bn, "set": {"height": "1.15 mm"}})

    # 4. Sculpted 45-deg tapered ScreenWindow bezel chamfer (zero 90-deg overhang shelf!)
    print(
        "ScreenWindowChamfer:",
        sc.cmd(
            "solid.chamfer",
            {
                "name": "ScreenWindowChamfer",
                "body": "TopCover",
                "edges": [[0.0, 17.3, 7.0]],
                "distance": "0.85 mm",
                "tangent_chain": True,
            },
        ),
    )

    # 5. Outer USB-C Cable-Boot Scoop + 0.45 mm 45-deg tapered outer chamfer
    sk_usb_bez = sc.cmd(
        "sketch.create",
        {
            "name": "UsbBezelSketch",
            "plane": {"origin": [0.0, -16.2, 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, -1.0]},
        },
    )["sketch"]
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_usb_bez, "p0": [-6.9, -4.95], "p1": [6.9, 2.65], "radius": 2.4})
    sc.cmd("sketch.finish", {"sketch": sk_usb_bez})
    print(
        "UsbBezelCut:",
        sc.cmd(
            "solid.extrude",
            {
                "name": "UsbBezelCut",
                "sketch": sk_usb_bez,
                "profiles": "all",
                "distance": "1.05 mm",
                "direction": "positive",
                "operation": "cut",
                "targets": ["TopCover", "BottomTray"],
            },
        ),
    )
    # Tapered 45-deg USB scoop chamfer on outer Y=-16.0 edges (TopCover + BottomTray)
    for b_usb, z_pick in [("TopCover", 4.95), ("BottomTray", -2.65)]:
        print(
            f"UsbScoopChamfer_{b_usb}:",
            sc.cmd(
                "solid.chamfer",
                {
                    "name": f"UsbScoopChamfer_{b_usb}",
                    "body": b_usb,
                    "edges": [[0.0, -16.0, z_pick]],
                    "distance": "0.40 mm",
                    "tangent_chain": True,
                },
            ),
        )

    # 6. Internal 45-deg Cantilever Snap Arms (TopCover) + Catch Pockets (BottomTray)
    for label, y0 in [("Front", -2.0), ("Rear", 27.0)]:
        sk_arm = sc.cmd(
            "sketch.create",
            {
                "name": f"SnapArmSketch_{label}",
                "plane": {"origin": [0.0, y0, 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
            },
        )["sketch"]
        arm_pos = [
            (14.70, 5.05),
            (15.80, 5.05),
            (15.80, -1.75),
            (16.65, -2.60),
            (16.65, -2.80),
            (15.70, -3.75),
            (14.70, -3.75),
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
                "distance": "7.0 mm",
                "direction": "negative",
                "operation": "join",
                "participants": ["TopCover"],
            },
        )

    for label, y0 in [("Front", -2.30), ("Rear", 26.70)]:
        sk_pkt = sc.cmd(
            "sketch.create",
            {
                "name": f"SnapPocketSketch_{label}",
                "plane": {"origin": [0.0, y0, 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
            },
        )["sketch"]
        pkt_pos = [(15.95, -1.60), (16.85, -2.50), (16.85, -3.80), (15.95, -3.80)]
        poly(sc, sk_pkt, pkt_pos)
        poly(sc, sk_pkt, [(-x, z) for x, z in reversed(pkt_pos)])
        sc.cmd("sketch.finish", {"sketch": sk_pkt})
        sc.cmd(
            "solid.extrude",
            {
                "name": f"SnapPockets_{label}",
                "sketch": sk_pkt,
                "profiles": "all",
                "distance": "7.6 mm",
                "direction": "negative",
                "operation": "cut",
                "targets": ["BottomTray"],
            },
        )

    # 7. Rear Y-Alignment Tab + Sleek Rounded Rear Pry Cove (10 x 1.3 mm capsule)
    sc.cmd(
        "solid.box",
        {
            "name": "RearAlignTab",
            "corner": ["-5.0 mm", "42.65 mm", "-2.20 mm"],
            "length": "10.0 mm",
            "width": "1.10 mm",
            "height": "7.25 mm",
            "operation": "join",
            "participants": ["TopCover"],
        },
    )
    sk_pry = sc.cmd(
        "sketch.create",
        {
            "name": "RearPryCoveSketch",
            "plane": {"origin": [0.0, 46.2, 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, -1.0]},
        },
    )["sketch"]
    # sketch y = -Z, so Z in [-2.40..-1.00] -> sketch_y in [1.00..2.40]
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_pry, "p0": [-5.0, 1.00], "p1": [5.0, 2.40], "radius": 0.65})
    sc.cmd("sketch.finish", {"sketch": sk_pry})
    sc.cmd(
        "solid.extrude",
        {
            "name": "RearPryNotch",
            "sketch": sk_pry,
            "profiles": "all",
            "distance": "0.95 mm",
            "direction": "negative",  # (1,0,0)x(0,0,-1) = (0,+1,0), negative -> -Y into rear wall Y=46.2..45.25
            "operation": "cut",
            "targets": ["BottomTray"],
        },
    )

    # 8. Four PCB Hold-Down Posts inside TopCover (0.20 mm clearance over PCB top)
    for name, hx, hy, hr in [
        ("HoldDown_1", -13.30, -7.35, 1.20),
        ("HoldDown_2", 13.30, -7.35, 1.20),
        ("HoldDown_3", -11.80, 39.65, 1.80),
        ("HoldDown_4", 11.80, 39.65, 1.80),
    ]:
        sc.cmd(
            "solid.cylinder",
            {
                "name": name,
                "base": [hx, hy, 0.20],
                "axis": [0.0, 0.0, 1.0],
                "radius": f"{hr} mm",
                "height": "4.90 mm",
                "operation": "join",
                "participants": ["TopCover"],
            },
        )

    # 9. Tactile Captive SoftButtons (0 overhangs > 45 deg, subtle sculpted 0.35 mm cap edge chamfer)
    #    Plus 0.30 mm 45-deg bezel countersink around ButtonHole_R/L on TopCover!
    for bname, bx_expr in [("SoftButton_R", "BX2"), ("SoftButton_L", "BX1")]:
        sk_btn = sc.cmd(
            "sketch.create",
            {
                "name": f"{bname}_Sketch",
                "plane": {"origin": [bx_expr, "BY", 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
            },
        )["sketch"]
        btn_pts = [
            (0.00, 7.60),
            (2.45, 7.60),
            (2.80, 7.25),
            (2.80, 6.10),
            (3.90, 5.00),
            (3.90, 4.65),
            (1.40, 3.85),
            (1.40, 3.28),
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

    print(
        "ButtonHoleChamfer:",
        sc.cmd(
            "solid.chamfer",
            {
                "name": "ButtonHoleChamfer",
                "body": "TopCover",
                "edges": [[7.425, -6.27 + 3.10, 7.0], [-7.575, -6.27 + 3.10, 7.0]],
                "distance": "0.30 mm",
                "tangent_chain": True,
            },
        ),
    )

    # 10. Crisp Sleek "BOOT" & "EN" Markings (height = 2.0 mm, Y = -1.7 mm)
    sk_lbl = sc.cmd(
        "sketch.create",
        {
            "name": "ButtonLabelSketch",
            "plane": {"origin": [0.0, 0.0, 7.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
        },
    )["sketch"]
    sc.cmd(
        "sketch.text",
        {
            "sketch": sk_lbl,
            "text": "BOOT",
            "at": ["BX1", -1.6],
            "height": 2.0,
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
            "at": ["BX2", -1.6],
            "height": 2.0,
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

    # 11. Bottom Pin-Header Access Slots (under 1x15 headers) + 0.45 mm 45-deg entry chamfer
    sk_pins = sc.cmd(
        "sketch.create",
        {
            "name": "PinSlotsSketch",
            "plane": {"origin": [0.0, 0.0, -13.2], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
        },
    )["sketch"]
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_pins, "p0": [11.00, -2.30], "p1": [14.40, 37.25], "radius": 1.65})
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_pins, "p0": [-14.40, -2.30], "p1": [-11.00, 37.25], "radius": 1.65})
    sc.cmd("sketch.finish", {"sketch": sk_pins})
    sc.cmd(
        "solid.extrude",
        {
            "name": "PinSlotsCut",
            "sketch": sk_pins,
            "profiles": "all",
            "distance": "2.6 mm",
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
            "edges": [[11.00, 17.50, -13.00], [-11.00, 17.50, -13.00]],
            "distance": "0.45 mm",
            "tangent_chain": True,
        },
    )

    # 12. Sleek Rounded Capsule Side Cooling Vents (matching top VentCut stadium aesthetic!)
    vent_ys = [9.0, 12.5, 16.0, 19.5, 23.0]
    for side, x0 in [("Left", -18.5), ("Right", 15.5)]:
        sk_tv = sc.cmd(
            "sketch.create",
            {
                "name": f"SideVentsTraySketch_{side}",
                "plane": {"origin": [x0, 0.0, 0.0], "x_dir": [0.0, 1.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
            },
        )["sketch"]
        for yc in vent_ys:
            sc.cmd("sketch.rectangle.rounded", {"sketch": sk_tv, "p0": [yc - 0.70, -9.20], "p1": [yc + 0.70, -3.50], "radius": 0.68})
        sc.cmd("sketch.finish", {"sketch": sk_tv})
        sc.cmd(
            "solid.extrude",
            {
                "name": f"SideVents_Tray_{side}",
                "sketch": sk_tv,
                "profiles": "all",
                "distance": "3.0 mm",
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
            sc.cmd("sketch.rectangle.rounded", {"sketch": sk_cv, "p0": [yc - 0.70, 0.65], "p1": [yc + 0.70, 3.65], "radius": 0.68})
        sc.cmd("sketch.finish", {"sketch": sk_cv})
        sc.cmd(
            "solid.extrude",
            {
                "name": f"SideVents_Cover_{side}",
                "sketch": sk_cv,
                "profiles": "all",
                "distance": "3.0 mm",
                "direction": "positive",
                "operation": "cut",
                "targets": ["TopCover"],
            },
        )

    # 13. Subtle 0.25 mm Seam Shadow-Reveal Micro-Bevel along ZS = -1.20 mm perimeter (modern industrial joint!)
    for b_seam in ("BottomTray", "TopCover"):
        print(
            f"SeamReveal_{b_seam}:",
            sc.cmd(
                "solid.chamfer",
                {
                    "name": f"SeamReveal_{b_seam}",
                    "body": b_seam,
                    "edges": [[18.0, 15.0, -1.20]],
                    "distance": "0.25 mm",
                    "tangent_chain": True,
                },
            ),
        )

    # 14. Smooth Curved "RF-Core" Exclusive ESP32 Bottom Emblem (all arcs + rounded squircles + pill pins!)
    sk_em = sc.cmd(
        "sketch.create",
        {
            "name": "Esp32SmoothRfSketch",
            "plane": {"origin": [0.0, 0.0, -13.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, -1.0, 0.0]},
        },
    )["sketch"]
    # True curved Wi-Fi arcs with rounded pill caps centered at (0, -14.2)
    add_wifi_arc_capsule(sc, sk_em, 0.0, -13.8, r_mid=8.3, thick=1.10, half_deg=44.0)
    add_wifi_arc_capsule(sc, sk_em, 0.0, -13.8, r_mid=5.8, thick=1.10, half_deg=41.0)
    # Circular central RF feedpoint dot
    sc.cmd("sketch.circle", {"sketch": sk_em, "center": [0.0, -10.8], "radius": 0.95})

    # Rounded capsule solder pads (9 pads around squircle chip)
    for py in (-16.1, -18.5, -20.9):
        sc.cmd("sketch.rectangle.rounded", {"sketch": sk_em, "p0": [-8.15, py - 0.50], "p1": [-5.95, py + 0.50], "radius": 0.48})
        sc.cmd("sketch.rectangle.rounded", {"sketch": sk_em, "p0": [5.95, py - 0.50], "p1": [8.15, py + 0.50], "radius": 0.48})
    for px in (-2.40, 0.00, 2.40):
        sc.cmd("sketch.rectangle.rounded", {"sketch": sk_em, "p0": [px - 0.50, -26.55], "p1": [px + 0.50, -24.35], "radius": 0.48})

    # Sleek ESP32 text below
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
            "distance": "0.45 mm",
            "direction": "negative",
            "operation": "cut",
            "targets": ["BottomTray"],
        },
    )

    # Squircle QFN Chip Ring (rounded outer + inner around raised silicon core island)
    sk_ring = sc.cmd(
        "sketch.create",
        {
            "name": "Esp32SquircleRingSketch",
            "plane": {"origin": [0.0, 0.0, -13.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, -1.0, 0.0]},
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
            "distance": "0.45 mm",
            "direction": "negative",
            "operation": "cut",
            "targets": ["BottomTray"],
        },
    )

    # Dual-Core Chevrons (< >) cut into raised silicon core
    sk_core = sc.cmd(
        "sketch.create",
        {
            "name": "Esp32DualCoreSketch",
            "plane": {"origin": [0.0, 0.0, -13.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, -1.0, 0.0]},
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
            "distance": "0.45 mm",
            "direction": "negative",
            "operation": "cut",
            "targets": ["BottomTray"],
        },
    )

    # 15. Print faces + verify zero warnings/errors
    sc.cmd("body.print_face", {"body": "BottomTray", "point": [0.0, -6.0, -13.0]})
    sc.cmd("body.print_face", {"body": "TopCover", "point": [-14.5, 15.0, 7.0]})
    sc.cmd("body.print_face", {"body": "SoftButton_R", "point": [7.425, -6.27, 7.6]})
    sc.cmd("body.print_face", {"body": "SoftButton_L", "point": [-7.575, -6.27, 7.6]})

    des_after = sc.tool("inspect_design", {"sketches": False})
    print("WARNS:", [(f["id"], f["name"], f["warning"]) for f in des_after.get("timeline", []) if f.get("warning")])
    print("ERRS:", [(f["id"], f["name"], f["error"]) for f in des_after.get("timeline", []) if f.get("error")])
    sc.close()


if __name__ == "__main__":
    main()
