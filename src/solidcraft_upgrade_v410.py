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
                "clientInfo": {"name": "esp32-fan-v410", "version": "1.0"},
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


def draw_inward_paddle_slot(sc, sk, bx, by, dir_sign, r_cap=2.40, arm_w=2.20, arm_len=6.00, r_blend=1.20, kw=0.85):
    """Draw closed G1-tangent U-slot around a round living-hinge paddle whose arm runs along X*dir_sign."""
    h = 0.5 * arm_w
    vf = h + r_blend
    uf = math.sqrt((r_cap + r_blend) ** 2 - vf ** 2)

    def w(u, v):
        return [round(bx + dir_sign * u, 4), round(by + v, 4)]

    def contour(off):
        rc = r_cap + off
        hs = h + off
        rf = r_blend - off
        tu = uf * rc / (rc + rf)
        tv = vf * rc / (rc + rf)
        return rc, hs, rf, tu, tv

    ri, hi, rfi, tui, tvi = contour(0.0)
    ro, ho, rfo, tuo, tvo = contour(kw)
    rtip = 0.5 * (ho - hi)

    sc.cmd("sketch.line", {"sketch": sk, "points": [w(arm_len, ho), w(uf, ho)]})
    a0, a1 = -math.pi / 2.0, math.atan2(tvo - vf, tuo - uf)
    am = 0.5 * (a0 + a1)
    sc.cmd("sketch.arc.three_point", {
        "sketch": sk,
        "start": w(uf, ho),
        "through": w(uf + rfo * math.cos(am), vf + rfo * math.sin(am)),
        "end": w(tuo, tvo),
    })
    sc.cmd("sketch.arc.three_point", {"sketch": sk, "start": w(tuo, tvo), "through": w(-ro, 0.0), "end": w(tuo, -tvo)})
    b0, b1 = math.atan2(-tvo + vf, tuo - uf), math.pi / 2.0
    bm = 0.5 * (b0 + b1)
    sc.cmd("sketch.arc.three_point", {
        "sketch": sk,
        "start": w(tuo, -tvo),
        "through": w(uf + rfo * math.cos(bm), -vf + rfo * math.sin(bm)),
        "end": w(uf, -ho),
    })
    sc.cmd("sketch.line", {"sketch": sk, "points": [w(uf, -ho), w(arm_len, -ho)]})
    sc.cmd("sketch.arc.three_point", {
        "sketch": sk,
        "start": w(arm_len, -ho),
        "through": w(arm_len + rtip, -0.5 * (ho + hi)),
        "end": w(arm_len, -hi),
    })
    sc.cmd("sketch.line", {"sketch": sk, "points": [w(arm_len, -hi), w(uf, -hi)]})
    ib0, ib1 = math.pi / 2.0, math.atan2(-tvi + vf, tui - uf)
    ibm = 0.5 * (ib0 + ib1)
    sc.cmd("sketch.arc.three_point", {
        "sketch": sk,
        "start": w(uf, -hi),
        "through": w(uf + rfi * math.cos(ibm), -vf + rfi * math.sin(ibm)),
        "end": w(tui, -tvi),
    })
    sc.cmd("sketch.arc.three_point", {"sketch": sk, "start": w(tui, -tvi), "through": w(-ri, 0.0), "end": w(tui, tvi)})
    it0, it1 = math.atan2(tvi - vf, tui - uf), -math.pi / 2.0
    itm = 0.5 * (it0 + it1)
    sc.cmd("sketch.arc.three_point", {
        "sketch": sk,
        "start": w(tui, tvi),
        "through": w(uf + rfi * math.cos(itm), vf + rfi * math.sin(itm)),
        "end": w(uf, hi),
    })
    sc.cmd("sketch.line", {"sketch": sk, "points": [w(uf, hi), w(arm_len, hi)]})
    sc.cmd("sketch.arc.three_point", {
        "sketch": sk,
        "start": w(arm_len, hi),
        "through": w(arm_len + rtip, 0.5 * (ho + hi)),
        "end": w(arm_len, ho),
    })


def main():
    sc = SCClient()

    # Open fresh copied v4.0.0 -> v4.1.0 file in a clean tab (avoids dirty already-open tab!)
    print("DOC_OPEN:", sc.cmd("doc.open", {"path": os.path.join(REPO, "cad", "esp32_case_fan_v410.sc")}))

    des = sc.tool("inspect_design", {"sketches": False})
    existing = {f["name"] for f in des.get("timeline", [])}
    old_btns = [
        "ButtonHoleChamfer", "SoftButton_R", "SoftButton_L",
        "SoftButton_R_Sketch", "SoftButton_L_Sketch",
        "ButtonHole_R", "ButtonHole_L", "ButtonPocket_R", "ButtonPocket_L",
        "ButtonLabelsCut", "ButtonLabelSketch",
    ]
    to_del = [n for n in old_btns if n in existing]
    print("Deleting old separate button features:", to_del)
    sc.cmd("timeline.delete", {"features": to_del})

    # Monolithic Zero-Rattle Living-Hinge Paddle Buttons integrated into TopCover
    sk_pad = sc.cmd(
        "sketch.create",
        {
            "name": "PaddleSlotSketch",
            "plane": {"origin": [0.0, 0.0, 9.60], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
        },
    )["sketch"]
    draw_inward_paddle_slot(sc, sk_pad, -7.575, -6.27, +1.0, r_cap=2.40, arm_w=2.20, arm_len=6.00, r_blend=1.20, kw=0.85)
    draw_inward_paddle_slot(sc, sk_pad, 7.425, -6.27, -1.0, r_cap=2.40, arm_w=2.20, arm_len=6.00, r_blend=1.20, kw=0.85)
    sc.cmd("sketch.finish", {"sketch": sk_pad})
    print(
        "PaddleSlotCut:",
        sc.cmd(
            "solid.extrude",
            {
                "name": "PaddleSlotCut",
                "sketch": sk_pad,
                "profiles": "all",
                "distance": "2.00 mm",
                "direction": "negative",
                "operation": "cut",
                "targets": ["TopCover"],
            },
        ),
    )

    print(
        "PaddleChamfer:",
        sc.cmd(
            "solid.chamfer",
            {
                "name": "PaddleChamfer",
                "body": "TopCover",
                "edges": [
                    [-7.575 - 2.40, -6.27, 9.50],
                    [-7.575 - 3.25, -6.27, 9.50],
                    [7.425 + 2.40, -6.27, 9.50],
                    [7.425 + 3.25, -6.27, 9.50],
                ],
                "distance": "0.35 mm",
                "tangent_chain": True,
            },
        ),
    )

    sk_thin = sc.cmd(
        "sketch.create",
        {
            "name": "PaddleThinSketch",
            "plane": {"origin": [0.0, 0.0, 7.80], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
        },
    )["sketch"]
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_thin, "p0": [-5.60, -7.47], "p1": [-1.40, -5.07], "radius": 0.60})
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_thin, "p0": [1.25, -7.47], "p1": [5.45, -5.07], "radius": 0.60})
    sc.cmd("sketch.finish", {"sketch": sk_thin})
    print(
        "PaddleThinCut:",
        sc.cmd(
            "solid.extrude",
            {
                "name": "PaddleThinCut",
                "sketch": sk_thin,
                "profiles": "all",
                "distance": "1.05 mm",
                "direction": "positive",
                "operation": "cut",
                "targets": ["TopCover"],
            },
        ),
    )

    for pname, px, py in [("Plunger_L", -7.575, -6.27), ("Plunger_R", 7.425, -6.27)]:
        print(
            pname,
            sc.cmd(
                "solid.cylinder",
                {
                    "name": pname,
                    "base": [px, py, 3.20],
                    "axis": [0.0, 0.0, 1.0],
                    "radius": "1.25 mm",
                    "height": "4.80 mm",
                    "operation": "join",
                    "participants": ["TopCover"],
                },
            ),
        )

    sk_lbl = sc.cmd(
        "sketch.create",
        {
            "name": "ButtonLabelSketch",
            "plane": {"origin": [0.0, 0.0, 9.50], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
        },
    )["sketch"]
    sc.cmd("sketch.text", {"sketch": sk_lbl, "text": "BOOT", "at": [-7.575, -10.8], "height": 1.8, "align": "center", "vertical_align": "middle", "font": r"C:\Windows\Fonts\segoeuib.ttf"})
    sc.cmd("sketch.text", {"sketch": sk_lbl, "text": "EN", "at": [7.425, -10.8], "height": 1.8, "align": "center", "vertical_align": "middle", "font": r"C:\Windows\Fonts\segoeuib.ttf"})
    sc.cmd("sketch.finish", {"sketch": sk_lbl})
    sc.cmd("solid.extrude", {"name": "ButtonLabelsCut", "sketch": sk_lbl, "profiles": "all", "distance": "0.40 mm", "direction": "negative", "operation": "cut", "targets": ["TopCover"]})

    # Re-assert print faces on the 2 remaining bodies
    sc.cmd("body.print_face", {"body": "BottomTray", "point": [0.0, -6.0, -11.80]})
    sc.cmd("body.print_face", {"body": "TopCover", "point": [-14.0, 15.0, 9.50]})

    des_after = sc.tool("inspect_design", {"sketches": False})
    print("WARNS:", [(f["id"], f["name"], f["warning"]) for f in des_after.get("timeline", []) if f.get("warning")])
    print("ERRS:", [(f["id"], f["name"], f["error"]) for f in des_after.get("timeline", []) if f.get("error")])
    sc.close()


if __name__ == "__main__":
    main()
