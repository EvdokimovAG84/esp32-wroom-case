import json
import math
import os
import subprocess

CLI = r"C:\Program Files\SolidCraft\solidcraft-cli.exe"
ADDR = "127.0.0.1:27878"
REPO = r"C:\Users\Evdok\.gemini\antigravity\scratch\esp32-wroom-case"
DOC = os.path.join(REPO, "cad", "esp32_case_fan_v420.sc")
STEP_OUT = os.path.join(REPO, "cad", "esp32_case_v4_2_0_fan.step")
REL_DIR = os.path.join(REPO, "releases", "v4.2.0_fan_2026-12-18")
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
                "clientInfo": {"name": "esp32-fan-v420", "version": "1.0"},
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


def measure_text_bbox(sc, sk, link_id):
    insp = sc.cmd("sketch.inspect", {"sketch": sk})
    xs, ys = [], []
    for c in insp.get("curves", []):
        if c.get("link") == link_id:
            for k in ("start_at", "end_at", "through_at", "center_at"):
                if k in c:
                    xs.append(c[k][0])
                    ys.append(c[k][1])
    return (min(xs), max(xs), min(ys), max(ys)) if xs else None


def main():
    os.makedirs(REL_DIR, exist_ok=True)
    os.makedirs(REND_DIR, exist_ok=True)

    sc = SCClient()
    print("DOC_OPEN:", sc.cmd("doc.open", {"path": DOC, "new_tab": True}))

    des = sc.tool("inspect_design", {"sketches": False, "measure": False, "bodies": False, "joints": False, "timeline": "summary"})
    existing = {f["name"] for f in des.get("timeline", [])}
    old_lbl = [n for n in ("ButtonLabelsCut", "ButtonLabelSketch") if n in existing]
    if old_lbl:
        print("Deleting old block labels:", old_lbl)
        sc.cmd("timeline.delete", {"features": old_lbl})

    # Harmonious Calligraphic Script MT Bold labels gently curved under each circular button
    sk_lbl = sc.cmd(
        "sketch.create",
        {
            "name": "ButtonLabelSketch",
            "plane": {"origin": [0.0, 0.0, 9.50], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
        },
    )["sketch"]

    R_arc = 7.20
    yc = -11.24
    half_span = 4.20
    ang = math.asin(half_span / R_arc)
    links = []

    for bx, txt in [(-7.575, "Boot"), (7.425, "En")]:
        cy_arc = yc + R_arc
        p_start = [round(bx - R_arc * math.sin(ang), 4), round(cy_arc - R_arc * math.cos(ang), 4)]
        p_mid = [round(bx, 4), round(yc, 4)]
        p_end = [round(bx + R_arc * math.sin(ang), 4), round(cy_arc - R_arc * math.cos(ang), 4)]
        arc = sc.cmd("sketch.arc.three_point", {"sketch": sk_lbl, "start": p_start, "through": p_mid, "end": p_end})["created"]["curves"][0]
        res = sc.cmd(
            "sketch.text",
            {
                "sketch": sk_lbl,
                "text": txt,
                "at": [bx, yc],
                "height": 2.00,
                "align": "center",
                "vertical_align": "middle",
                "font": r"C:\Windows\Fonts\SCRIPTBL.TTF",
                "letter_spacing": 0.0,
                "path": arc,
            },
        )
        links.append(res["link"])
        bb = measure_text_bbox(sc, sk_lbl, res["link"])
        print(f"Label '{txt}' bbox:", [round(v, 3) for v in bb] if bb else None, "warn:", res.get("warnings"))

    sc.cmd("sketch.finish", {"sketch": sk_lbl})
    print(
        "ButtonLabelsCut:",
        sc.cmd(
            "solid.extrude",
            {
                "name": "ButtonLabelsCut",
                "sketch": sk_lbl,
                "profiles": {"type": "text_regions", "links": links},
                "distance": "0.35 mm",
                "direction": "negative",
                "operation": "cut",
                "targets": ["TopCover"],
            },
        ),
    )

    # Re-assert print faces on the 2 printable case bodies
    sc.cmd("body.print_face", {"body": "BottomTray", "point": [0.0, -6.0, -11.80]})
    sc.cmd("body.print_face", {"body": "TopCover", "point": [-14.0, 15.0, 9.50]})

    # Verification checks
    des_after = sc.tool("inspect_design", {"sketches": False, "bodies": False, "joints": False, "timeline": "summary"})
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
        print(f"CLEARANCE TopCover vs {sw}: near={clr.get('near')}, overlaps={clr.get('overlaps')}, unchecked={clr.get('unchecked')}")

    for bname, pdir in [("BottomTray", [0, 0, 1]), ("TopCover", [0, 0, -1])]:
        ov = sc.cmd("inspect.overhang.report", {"body": bname, "angle": 45.0, "direction": pdir})
        if isinstance(ov, dict):
            print(f"OVERHANG {bname}: complete={ov.get('complete')} count={len(ov.get('faces', []))} total_area={ov.get('total_area_mm2')}")
        else:
            print(f"OVERHANG {bname}:", ov)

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

    # Renders
    sc.tool("screenshot", {"source": "model", "view": "iso", "grid": False, "axes": False, "width": 1200, "height": 900, "path": os.path.join(REND_DIR, "v4.2.0_iso.png")})
    sc.tool("screenshot", {"source": "model", "view": "top", "grid": False, "axes": False, "width": 1200, "height": 900, "path": os.path.join(REND_DIR, "v4.2.0_top.png")})
    sc.tool("screenshot", {"source": "model", "grid": False, "axes": False, "width": 1200, "height": 750, "camera": {"target": [0.0, -7.8, 9.2], "yaw": 0.0, "pitch": 1.12, "distance": 28.0}, "path": os.path.join(REND_DIR, "v4.2.0_labels_closeup.png")})

    sc.close()


if __name__ == "__main__":
    main()
