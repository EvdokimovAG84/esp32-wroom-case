import json
import os
import subprocess

CLI = r"C:\Program Files\SolidCraft\solidcraft-cli.exe"
ADDR = "127.0.0.1:27878"
REPO = r"C:\Users\Evdok\.gemini\antigravity\scratch\esp32-wroom-case"
DOC = os.path.join(REPO, "cad", "esp32_case_fan_v430.sc")
STEP_OUT = os.path.join(REPO, "cad", "esp32_case_v4_3_0_fan.step")
REL_DIR = os.path.join(REPO, "releases", "v4.3.0_fan_2026-12-18")
REND_DIR = os.path.join(REPO, "renders")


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
                "clientInfo": {"name": "esp32-fan-v430", "version": "1.0"},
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
    for i in range(len(pts)):
        p0 = [round(pts[i][0], 4), round(pts[i][1], 4)]
        p1 = [round(pts[(i + 1) % len(pts)][0], 4), round(pts[(i + 1) % len(pts)][1], 4)]
        sc.cmd("sketch.line", {"sketch": sk, "points": [p0, p1]})


def main():
    os.makedirs(REL_DIR, exist_ok=True)
    os.makedirs(REND_DIR, exist_ok=True)

    sc = SCClient()
    print("DOC_OPEN:", sc.cmd("doc.open", {"path": DOC, "new_tab": True}))

    des = sc.tool("inspect_design", {"sketches": False, "measure": False, "bodies": False, "joints": False, "timeline": "summary"})
    existing = {f["name"] for f in des.get("timeline", [])}
    old_snaps = [
        "SnapPockets_Rear", "SnapPocketSketch_Rear",
        "SnapPockets_Front", "SnapPocketSketch_Front",
        "SnapArms_Rear", "SnapArmSketch_Rear",
        "SnapArms_Front", "SnapArmSketch_Front",
        "SnapPockets_FrontEnd_L", "SnapPocketSketch_FrontEnd_L",
        "SnapPockets_FrontEnd_R", "SnapPocketSketch_FrontEnd_R",
        "SnapArms_FrontEnd_L", "SnapArmSketch_FrontEnd_L",
        "SnapArms_FrontEnd_R", "SnapArmSketch_FrontEnd_R",
    ]
    to_del = [n for n in old_snaps if n in existing]
    if to_del:
        print("Deleting old snap features:", to_del)
        sc.cmd("timeline.delete", {"features": to_del})

    # 1. Upgraded 4 Side Heavy-Duty Tapered Zero-Slop Snap-Fits
    #    - Root t = 1.15 mm (|X| 14.50..15.65) -> Neck t = 0.90 mm (|X| 14.65..15.55), clears PCB (14.30) even under assembly flex
    #    - Undercut hook extends to |X| = 16.35 mm (0.65 mm radial bite past BottomTray inner wall 15.70 vs 0.50 mm before)
    #    - Pocket spans |X| = 15.65..16.45 (leaves 0.85 mm solid outer wall = 2+ x 0.4 mm nozzle perimeters!)
    #    - Upper 45-deg wedge face (Z = 14.10 - |X|) is coplanar at 0.000 mm with pocket roof -> zero vertical play, tight pull-down!
    arm_side_pos = [
        (14.50, 7.95),
        (15.65, 7.95),
        (15.55, -1.45),
        (16.35, -2.25),
        (16.35, -2.55),
        (15.30, -3.60),
        (14.65, -3.60),
    ]
    pkt_side_pos = [
        (15.65, -1.55),
        (16.45, -2.35),
        (16.45, -3.70),
        (15.65, -3.70),
    ]

    # Note: sketch plane x_dir=[1,0,0], y_dir=[0,0,1] has normal +X x +Z = -Y,
    # so direction="negative" extrudes along +Y!
    for label, arm_y0, arm_len, pkt_y0, pkt_len in [
        ("Front", -7.80, 8.00, -8.05, 8.50),    # Y in [-7.80 .. +0.20], clear of SideVents (>= 7.85)
        ("Rear", 27.00, 10.50, 26.75, 11.00),   # Y in [27.00 .. 37.50], well behind last SideVent (<= 23.15)!
    ]:
        sk_arm = sc.cmd("sketch.create", {
            "name": f"SnapArmSketch_{label}",
            "plane": {"origin": [0.0, arm_y0, 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
        })["sketch"]
        poly(sc, sk_arm, arm_side_pos)
        poly(sc, sk_arm, [(-x, z) for x, z in reversed(arm_side_pos)])
        sc.cmd("sketch.finish", {"sketch": sk_arm})
        print(f"SnapArms_{label}:", sc.cmd("solid.extrude", {
            "name": f"SnapArms_{label}",
            "sketch": sk_arm,
            "profiles": "all",
            "distance": f"{arm_len:.2f} mm",
            "direction": "negative",
            "operation": "join",
            "participants": ["TopCover"],
        }))

        sk_pkt = sc.cmd("sketch.create", {
            "name": f"SnapPocketSketch_{label}",
            "plane": {"origin": [0.0, pkt_y0, 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
        })["sketch"]
        poly(sc, sk_pkt, pkt_side_pos)
        poly(sc, sk_pkt, [(-x, z) for x, z in reversed(pkt_side_pos)])
        sc.cmd("sketch.finish", {"sketch": sk_pkt})
        print(f"SnapPockets_{label}:", sc.cmd("solid.extrude", {
            "name": f"SnapPockets_{label}",
            "sketch": sk_pkt,
            "profiles": "all",
            "distance": f"{pkt_len:.2f} mm",
            "direction": "negative",
            "operation": "cut",
            "targets": ["BottomTray"],
        }))

    # 2. NEW Front-End Dual Preloaded Snap-Fits flanking USB-C (|X| = 7.20..11.30, Y = -11.40..-13.25)
    #    - Clears USB-C (|X| <= 4.47) & UsbBezel (|X| <= 6.60), inside front corner fillet (|X| < 11.80)
    #    - Clears PCB front edge (Y = -9.80) by 1.60 mm!
    #    - Coplanar 45-deg wedge Z = Y + 11.00 leaves 0.85 mm solid front wall (-14.20 to -13.35)
    arm_fe_yz = [
        (-11.40, 7.95),
        (-12.55, 7.95),
        (-12.45, -1.45),
        (-13.25, -2.25),
        (-13.25, -2.55),
        (-12.20, -3.60),
        (-11.55, -3.60),
    ]
    pkt_fe_yz = [
        (-12.55, -1.55),
        (-13.35, -2.35),
        (-13.35, -3.70),
        (-12.55, -3.70),
    ]

    for side_tag, ax0, adir, ax_len, px0, px_len in [
        ("L", -11.30, "positive", 4.10, -11.50, 4.50),
        ("R", 7.20, "positive", 4.10, 7.00, 4.50),
    ]:
        sk_fe_a = sc.cmd("sketch.create", {
            "name": f"SnapArmSketch_FrontEnd_{side_tag}",
            "plane": {"origin": [ax0, 0.0, 0.0], "x_dir": [0.0, 1.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
        })["sketch"]
        poly(sc, sk_fe_a, arm_fe_yz)
        sc.cmd("sketch.finish", {"sketch": sk_fe_a})
        print(f"SnapArms_FrontEnd_{side_tag}:", sc.cmd("solid.extrude", {
            "name": f"SnapArms_FrontEnd_{side_tag}",
            "sketch": sk_fe_a,
            "profiles": "all",
            "distance": f"{ax_len:.2f} mm",
            "direction": adir,
            "operation": "join",
            "participants": ["TopCover"],
        }))

        sk_fe_p = sc.cmd("sketch.create", {
            "name": f"SnapPocketSketch_FrontEnd_{side_tag}",
            "plane": {"origin": [px0, 0.0, 0.0], "x_dir": [0.0, 1.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
        })["sketch"]
        poly(sc, sk_fe_p, pkt_fe_yz)
        sc.cmd("sketch.finish", {"sketch": sk_fe_p})
        print(f"SnapPockets_FrontEnd_{side_tag}:", sc.cmd("solid.extrude", {
            "name": f"SnapPockets_FrontEnd_{side_tag}",
            "sketch": sk_fe_p,
            "profiles": "all",
            "distance": f"{px_len:.2f} mm",
            "direction": adir,
            "operation": "cut",
            "targets": ["BottomTray"],
        }))

    # Re-assert print faces on the 2 printable case bodies
    sc.cmd("body.print_face", {"body": "BottomTray", "point": [0.0, -6.0, -11.80]})
    sc.cmd("body.print_face", {"body": "TopCover", "point": [-14.0, 15.0, 9.50]})

    # Full Engineering Verification
    des_after = sc.tool("inspect_design", {"sketches": False, "measure": False, "bodies": False, "joints": False, "timeline": "summary"})
    warns = [(f["id"], f["name"], f["warning"]) for f in des_after.get("timeline", []) if f.get("warning")]
    errs = [(f["id"], f["name"], f["error"]) for f in des_after.get("timeline", []) if f.get("error")]
    print("WARNS:", warns)
    print("ERRS:", errs)

    interf_all = sc.cmd("inspect.interference", {"bodies": ["BottomTray", "TopCover"], "against": "*"})
    print("INTERF_CASE_VS_ALL:", interf_all.get("count"), "unchecked:", interf_all.get("unchecked"))
    interf_self = sc.cmd("inspect.interference", {"bodies": ["BottomTray", "TopCover"]})
    print("INTERF_CASE_SELF:", interf_self.get("count"), "unchecked:", interf_self.get("unchecked"))

    for sw in ("Button_black_001", "Button_black_002", "PCB"):
        clr = sc.cmd("inspect.clearance", {"bodies": ["TopCover"], "against": [sw], "clearance": 1.0})
        print(f"CLEARANCE TopCover vs {sw}: near={clr.get('near')}, overlaps={clr.get('overlaps')}")

    clr_halves = sc.cmd("inspect.clearance", {"bodies": ["TopCover"], "against": ["BottomTray"], "clearance": 0.3})
    print("CLEARANCE TopCover vs BottomTray overlaps:", clr_halves.get("overlaps"), "near count:", len(clr_halves.get("near", [])))

    for bname, pdir in [("BottomTray", [0, 0, 1]), ("TopCover", [0, 0, -1])]:
        ov = sc.cmd("inspect.overhang.report", {"body": bname, "angle": 45.0, "direction": pdir})
        print(f"OVERHANG {bname}: complete={ov.get('complete')} count={len(ov.get('faces', []))} total_area={ov.get('total_area_mm2')}")

    for bname in ("BottomTray", "TopCover"):
        m = sc.tool("measure", {"body": bname, "summary": True})
        b0 = m["bodies"][0]
        g = round(b0["volume_mm3"] * 1.29 / 1000.0, 2)
        print(f"MEASURE {bname}: faces={b0['faces']} closed={b0['closed']} vol={b0['volume_mm3']:.2f} mm3 (~{g} g PETG) bbox={b0['bbox']}")

    print("PRINT_FACES:", sc.cmd("body.print_faces", {"bodies": ["BottomTray", "TopCover"]}))

    # Save CAD + STEP + Print-Ready STL / 3MF
    print("SAVE:", sc.cmd("file.save", {"path": DOC, "overwrite": True}))
    print("STEP:", sc.cmd("file.export_step", {"path": STEP_OUT, "bodies": ["BottomTray", "TopCover"]}))
    print("STL_BOT:", sc.cmd("file.export", {"path": os.path.join(REL_DIR, "esp32_case_bottom_tray.stl"), "bodies": ["BottomTray"], "format": "stl", "quality": "fine", "lay_on_print_faces": True}))
    print("STL_TOP:", sc.cmd("file.export", {"path": os.path.join(REL_DIR, "esp32_case_top_cover.stl"), "bodies": ["TopCover"], "format": "stl", "quality": "fine", "lay_on_print_faces": True}))
    print("3MF_PLATE:", sc.cmd("file.export_3mf", {"path": os.path.join(REL_DIR, "esp32_case_plate.3mf"), "bodies": ["BottomTray", "TopCover"], "quality": "fine", "lay_on_print_faces": True}))

    # Renders: iso + inside BottomTray (hide TopCover & PCB) + inside TopCover (hide BottomTray & PCB) + section view of snaps!
    sc.tool("screenshot", {"source": "model", "view": "iso", "grid": False, "axes": False, "width": 1200, "height": 900, "path": os.path.join(REND_DIR, "v4.3.0_iso.png")})

    des_vis = sc.tool("inspect_design", {"sketches": False, "measure": False, "bodies": "names", "joints": False, "timeline": False})
    all_bodies = [b["name"] if isinstance(b, dict) else b for b in des_vis.get("bodies", [])]
    for bname in all_bodies:
        if bname != "TopCover":
            sc.cmd("browser.visibility", {"body": bname, "visible": False})
    sc.tool("screenshot", {"source": "model", "grid": False, "axes": False, "width": 1200, "height": 900, "camera": {"target": [0.0, 15.0, 2.0], "yaw": 0.65, "pitch": -0.75, "distance": 72.0}, "path": os.path.join(REND_DIR, "v4.3.0_cover_snaps.png")})

    sc.cmd("browser.visibility", {"body": "TopCover", "visible": False})
    sc.cmd("browser.visibility", {"body": "BottomTray", "visible": True})
    sc.tool("screenshot", {"source": "model", "grid": False, "axes": False, "width": 1200, "height": 900, "camera": {"target": [0.0, 15.0, -5.0], "yaw": 0.65, "pitch": 0.78, "distance": 72.0}, "path": os.path.join(REND_DIR, "v4.3.0_tray_pockets.png")})

    # Restore all visibility cleanly
    for bname in all_bodies:
        sc.cmd("browser.visibility", {"body": bname, "visible": True})

    sc.close()


if __name__ == "__main__":
    main()
