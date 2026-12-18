import json
import subprocess
import sys

CLI = r"C:\Program Files\SolidCraft\solidcraft-cli.exe"
ADDR = "127.0.0.1:27878"


class SCClient:
    def __init__(self):
        self.proc = subprocess.Popen(
            [CLI, "mcp", "--connect", ADDR],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.seq = 1
        init = self._rpc(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "esp32-upgrade", "version": "1.0"},
            },
        )
        self.proc.stdin.write(
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"
        )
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


def draw_closed_poly(sc, sketch_id, pts):
    return sc.cmd(
        "sketch.line",
        {"sketch": sketch_id, "points": [[p[0], p[1]] for p in pts], "closed": True},
    )


def main():
    sc = SCClient()
    mode = sys.argv[1] if len(sys.argv) > 1 else "apply"

    if mode == "restore":
        cp = int(sys.argv[2]) if len(sys.argv) > 2 else 13
        print("Restoring checkpoint", cp, sc.cmd("edit.restore_checkpoint", {"checkpoint": cp, "keep": True}))
        sc.close()
        return

    # Always restore checkpoint 13 first if requested so runs are idempotent during iteration
    if "--from-cp13" in sys.argv:
        print("Restoring checkpoint 13:", sc.cmd("edit.restore_checkpoint", {"checkpoint": 13, "keep": True}))

    # 1. Inspect current timeline to verify IDs we want to delete
    des = sc.tool("inspect_design", {"sketches": False})
    feats = des.get("timeline", [])
    del_names = (
        [f"Lug_{s}{i}" for s in ("P", "N") for i in (1, 2, 3)]
        + [f"Arm{s}_{p}" for s in ("Pos", "Neg") for p in ("C", "L", "R")]
        + [f"Bridge{s}_{p}" for s in ("Pos", "Neg") for p in ("C", "L", "R")]
        + [f"Hook{s}_{p}" for s in ("Pos", "Neg") for p in ("C", "L", "R")]
        + [f"HookLead_{p}_{s}" for s in ("P", "N") for p in ("C", "L", "R")]
        + [f"SoftButton_{s}_{p}" for s in ("R", "L") for p in ("Rim", "RimBore", "Web", "Cap", "Stem")]
        + ["SoftButton_R_CapRound", "SoftButton_L_CapRound", "SoftButton_R_Dimple", "SoftButton_L_Dimple"]
    )
    existing_names = {f["name"] for f in feats}
    to_delete = [n for n in del_names if n in existing_names]
    print(f"Deleting {len(to_delete)} legacy features...")
    if to_delete:
        print("DELETE:", sc.cmd("timeline.delete", {"features": to_delete}))

    # 2. Update key parameters (ZS seam raised above USB-C bottom strip, BR_P sized cleanly)
    param_updates = [
        {"name": "ZS", "expression": "-1.2 mm"},
        {"name": "HB", "expression": "11.8 mm"},
        {"name": "BR_P", "expression": "4.2 mm"},
    ]
    for p in param_updates:
        print("PARAM:", p["name"], sc.cmd("parameters.change", p))

    # 3. Edit UsbPortCut to span TopCover + BottomTray cleanly, and tune ButtonPocket depth to 1.15 mm
    print("EDIT UsbPortCut:", sc.cmd("timeline.edit", {"feature": "UsbPortCut", "set": {"targets": ["TopCover", "BottomTray"]}}))
    for bn in ("ButtonPocket_R", "ButtonPocket_L"):
        print(f"EDIT {bn}:", sc.cmd("timeline.edit", {"feature": bn, "set": {"height": "1.15 mm"}}))

    # 4. Outer USB cable-boot recess on UsbPortSketch plane (Y = -16.2, positive Y into outer wall)
    sk_usb_bez = sc.cmd(
        "sketch.create",
        {
            "name": "UsbBezelSketch",
            "plane": {"origin": [0.0, -16.2, 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, -1.0]},
        },
    )["sketch"]
    # USB_ZC = 1.15 -> sketch y = -1.15; height 7.6 -> [-4.95, +2.65]; width 13.8 -> [-6.9, +6.9]
    sc.cmd(
        "sketch.rectangle.rounded",
        {"sketch": sk_usb_bez, "p0": [-6.9, -4.95], "p1": [6.9, 2.65], "radius": 1.6},
    )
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

    # 5. Internal Snap-Fit Cantilever Arms on TopCover (Front pair Y=[-2.0..+5.0], Rear pair Y=[27.0..34.0])
    for label, y0 in [("Front", -2.0), ("Rear", 27.0)]:
        sk_arm = sc.cmd(
            "sketch.create",
            {
                "name": f"SnapArmSketch_{label}",
                "plane": {"origin": [0.0, y0, 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
            },
        )["sketch"]
        # +X arm and -X arm (exact mirror across X=0)
        arm_pos = [
            (14.70, 5.05),
            (15.80, 5.05),
            (15.80, -1.75),
            (16.65, -2.60),
            (16.65, -2.80),
            (15.70, -3.75),
            (14.70, -3.75),
        ]
        arm_neg = [(-x, z) for (x, z) in reversed(arm_pos)]
        draw_closed_poly(sc, sk_arm, arm_pos)
        draw_closed_poly(sc, sk_arm, arm_neg)
        sc.cmd("sketch.finish", {"sketch": sk_arm})
        print(
            f"SnapArms_{label}:",
            sc.cmd(
                "solid.extrude",
                {
                    "name": f"SnapArms_{label}",
                    "sketch": sk_arm,
                    "profiles": "all",
                    "distance": "7.0 mm",
                    "direction": "negative",  # (1,0,0)x(0,0,1) = (0,-1,0), so negative -> +Y
                    "operation": "join",
                    "participants": ["TopCover"],
                },
            ),
        )

    # 6. Matching Internal Snap Catch Pockets inside BottomTray walls (0.20..0.30 mm clearance everywhere!)
    for label, y0 in [("Front", -2.30), ("Rear", 26.70)]:
        sk_pkt = sc.cmd(
            "sketch.create",
            {
                "name": f"SnapPocketSketch_{label}",
                "plane": {"origin": [0.0, y0, 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
            },
        )["sketch"]
        pkt_pos = [
            (15.95, -1.60),
            (16.85, -2.50),
            (16.85, -3.80),
            (15.95, -3.80),
        ]
        pkt_neg = [(-x, z) for (x, z) in reversed(pkt_pos)]
        draw_closed_poly(sc, sk_pkt, pkt_pos)
        draw_closed_poly(sc, sk_pkt, pkt_neg)
        sc.cmd("sketch.finish", {"sketch": sk_pkt})
        print(
            f"SnapPockets_{label}:",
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
            ),
        )

    # 7. Internal Y-alignment tab (rear) on TopCover + Rear Pry-Notch on BottomTray
    print(
        "RearAlignTab:",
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
        ),
    )
    # Pry-notch on BottomTray outer rear (Y=46): 10 mm wide, 0.8 mm deep, 45 deg bottom slope (-2.85 to -2.05)
    sk_pry = sc.cmd(
        "sketch.create",
        {
            "name": "PryNotchSketch",
            "plane": {"origin": [-5.0, 0.0, 0.0], "x_dir": [0.0, 1.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
        },
    )["sketch"]
    draw_closed_poly(
        sc,
        sk_pry,
        [
            (46.20, -1.15),
            (46.20, -3.05),
            (45.20, -2.05),
            (45.20, -1.15),
        ],
    )
    sc.cmd("sketch.finish", {"sketch": sk_pry})
    print(
        "RearPryNotch:",
        sc.cmd(
            "solid.extrude",
            {
                "name": "RearPryNotch",
                "sketch": sk_pry,
                "profiles": "all",
                "distance": "10.0 mm",
                "direction": "positive",
                "operation": "cut",
                "targets": ["BottomTray"],
            },
        ),
    )

    # 8. Four PCB Hold-Down Posts inside TopCover ceiling (coaxial/over Standoff_1..4, Z=0.20..5.10)
    holddowns = [
        ("HoldDown_1", -13.30, -7.35, 1.20),
        ("HoldDown_2", 13.30, -7.35, 1.20),
        ("HoldDown_3", -11.80, 39.65, 1.80),
        ("HoldDown_4", 11.80, 39.65, 1.80),
    ]
    for name, hx, hy, hr in holddowns:
        print(
            name,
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
            ),
        )

    # 9. (Vent slot 5 at Y=13.5 already cleanly exposes LED_PWR at -0.55,13.10 and LED_D2 at 5.35,13.10)

    # 10. Clean Zero-Overhang Captive Revolved Buttons (SoftButton_R at BX2, SoftButton_L at BX1)
    for bname, bx_expr in [("SoftButton_R", "BX2"), ("SoftButton_L", "BX1")]:
        sk_btn = sc.cmd(
            "sketch.create",
            {
                "name": f"{bname}_Sketch",
                "plane": {"origin": [bx_expr, "BY", 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
            },
        )["sketch"]
        # Half-profile in (R, Z): axis R=0 (world Z through (bx_expr, BY, 0))
        btn_pts = [
            (0.00, 7.60),
            (2.55, 7.60),
            (2.80, 7.35),
            (2.80, 6.10),
            (3.90, 5.00),
            (3.90, 4.65),
            (1.40, 3.85),
            (1.40, 3.28),
            (0.00, 3.28),
        ]
        draw_closed_poly(sc, sk_btn, btn_pts)
        sc.cmd("sketch.finish", {"sketch": sk_btn})
        print(
            bname,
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
            ),
        )

    # 11. Subtle Side Grip Grooves on BottomTray (X = +-18, Y = 9.5, 13.0, 16.5, 20.0; Z = -9.5..-3.0)
    for side, sgn in [("Pos", 1.0), ("Neg", -1.0)]:
        for idx, gy in enumerate((9.5, 13.0, 16.5, 20.0), start=1):
            sk_g = sc.cmd(
                "sketch.create",
                {
                    "name": f"GripSketch_{side}_{idx}",
                    "plane": {"origin": [0.0, gy - 0.60, 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
                },
            )["sketch"]
            g_pts = [
                (sgn * 18.05, -2.80),
                (sgn * 17.65, -3.20),
                (sgn * 17.65, -9.10),
                (sgn * 18.05, -9.50),
            ]
            if sgn < 0:
                g_pts = list(reversed(g_pts))
            draw_closed_poly(sc, sk_g, g_pts)
            sc.cmd("sketch.finish", {"sketch": sk_g})
            sc.cmd(
                "solid.extrude",
                {
                    "name": f"GripGroove_{side}_{idx}",
                    "sketch": sk_g,
                    "profiles": "all",
                    "distance": "1.20 mm",
                    "direction": "negative",
                    "operation": "cut",
                    "targets": ["BottomTray"],
                },
            )

    # 12. Debossed "BOOT" (left, BX1) & "EN" (right, BX2) markings on TopCover top face
    sk_lbl = sc.cmd(
        "sketch.create",
        {
            "name": "ButtonLabelSketch",
            "plane": {"origin": [0.0, 0.0, 7.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
        },
    )["sketch"]
    t_boot = sc.cmd(
        "sketch.text",
        {
            "sketch": sk_lbl,
            "text": "BOOT",
            "at": ["BX1", -1.4],
            "height": 2.3,
            "align": "center",
            "vertical_align": "middle",
            "font": r"C:\Windows\Fonts\segoeuib.ttf",
        },
    )
    t_en = sc.cmd(
        "sketch.text",
        {
            "sketch": sk_lbl,
            "text": "EN",
            "at": ["BX2", -1.4],
            "height": 2.3,
            "align": "center",
            "vertical_align": "middle",
            "font": r"C:\Windows\Fonts\segoeuib.ttf",
        },
    )
    sc.cmd("sketch.finish", {"sketch": sk_lbl})
    print("TEXT_BOOT:", t_boot)
    print("TEXT_EN:", t_en)
    print(
        "LabelEngrave:",
        sc.cmd(
            "solid.extrude",
            {
                "name": "ButtonLabelsCut",
                "sketch": sk_lbl,
                "profiles": "all",
                "distance": "0.45 mm",
                "direction": "negative",
                "operation": "cut",
                "targets": ["TopCover"],
            },
        ),
    )

    # 13. Final status check & print faces assignment
    # Set print faces:
    # BottomTray sits upright on Z=-13 -> point [0, 15, -13]
    # TopCover sits flipped upside-down on Z=+7 -> point [0, 12, +7] (away from holes/vents!)
    # SoftButton_R/L sit upside-down on cap top Z=+7.6 -> [7.425, -6.27, 7.6] & [-7.575, -6.27, 7.6]
    print("PF_Bottom:", sc.cmd("body.print_face", {"body": "BottomTray", "point": [0.0, 15.0, -13.0]}))
    print("PF_Top:", sc.cmd("body.print_face", {"body": "TopCover", "point": [-14.5, 15.0, 7.0]}))
    print("PF_BtnR:", sc.cmd("body.print_face", {"body": "SoftButton_R", "point": [7.425, -6.27, 7.6]}))
    print("PF_BtnL:", sc.cmd("body.print_face", {"body": "SoftButton_L", "point": [-7.575, -6.27, 7.6]}))

    des_after = sc.tool("inspect_design", {"sketches": False})
    warns = [(f["id"], f["name"], f["warning"]) for f in des_after.get("timeline", []) if f.get("warning")]
    errs = [(f["id"], f["name"], f["error"]) for f in des_after.get("timeline", []) if f.get("error")]
    print("WARNINGS:", warns)
    print("ERRORS:", errs)
    sc.close()


if __name__ == "__main__":
    main()
