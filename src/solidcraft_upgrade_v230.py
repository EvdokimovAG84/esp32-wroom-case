import json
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
                "clientInfo": {"name": "esp32-exclusive-v220", "version": "1.0"},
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


def rect_pts(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def chamfer_box(x0, y0, x1, y1, c):
    return [
        (x0 + c, y0),
        (x1 - c, y0),
        (x1, y0 + c),
        (x1, y1 - c),
        (x1 - c, y1),
        (x0 + c, y1),
        (x0, y1 - c),
        (x0, y0 + c),
    ]


def main():
    sc = SCClient()

    # Restore checkpoint 15 (before any bottom logo)
    print("RESTORE:", sc.cmd("edit.restore_checkpoint", {"checkpoint": 15, "keep": True}))

    # Bottom face oriented for natural bottom reading:
    # origin Z = -13.0, x_dir = [+1, 0, 0], y_dir = [0, -1, 0] (normal = [0,0,-1] outward)
    # Center between PinSlotsCut (world Y in -2.30..37.25) is sketch_y = -17.5
    sk = sc.cmd(
        "sketch.create",
        {
            "name": "Esp32RfCoreLogoSketch",
            "plane": {"origin": [0.0, 0.0, -13.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, -1.0, 0.0]},
        },
    )["sketch"]

    # 1. Concentric RF / Wi-Fi Beacon Waves (3 radiating stepped chevrons above the chip)
    # Wave 3 (outermost)
    w3 = [
        (-7.40, -7.20),
        (-3.10, -4.50),
        (3.10, -4.50),
        (7.40, -7.20),
        (6.55, -8.25),
        (2.75, -5.85),
        (-2.75, -5.85),
        (-6.55, -8.25),
    ]
    poly(sc, sk, w3)

    # Wave 2 (middle)
    w2 = [
        (-4.70, -9.05),
        (-1.90, -7.30),
        (1.90, -7.30),
        (4.70, -9.05),
        (3.85, -10.10),
        (1.55, -8.65),
        (-1.55, -8.65),
        (-3.85, -10.10),
    ]
    poly(sc, sk, w2)

    # Wave 1 (RF apex diamond / feedpoint)
    w1 = [
        (0.00, -9.85),
        (1.35, -11.00),
        (0.00, -12.15),
        (-1.35, -11.00),
    ]
    poly(sc, sk, w1)

    # 2. QFN Solder Lead Pads on Left, Right (3 each) and Bottom (3) — clean >= 0.95 mm spacing
    for py in (-15.70, -18.20, -20.70):
        poly(sc, sk, rect_pts(-8.15, py - 0.52, -5.95, py + 0.52))
        poly(sc, sk, rect_pts(5.95, py - 0.52, 8.15, py + 0.52))
    for px in (-2.50, 0.00, 2.50):
        poly(sc, sk, rect_pts(px - 0.52, -26.25, px + 0.52, -24.15))

    # 3. Bold "ESP32" typography cleanly anchored beneath the IC pins
    t_logo = sc.cmd(
        "sketch.text",
        {
            "sketch": sk,
            "text": "ESP32",
            "at": [0.0, -30.2],
            "height": 3.7,
            "align": "center",
            "vertical_align": "middle",
            "font": r"C:\Windows\Fonts\segoeuib.ttf",
        },
    )
    print("TEXT_ESP32:", t_logo)

    sc.cmd("sketch.finish", {"sketch": sk})

    # Extrude-cut outer RF waves, pins, and ESP32 text (0.45 mm deep)
    print(
        "Esp32RfCoreLogoCut:",
        sc.cmd(
            "solid.extrude",
            {
                "name": "Esp32RfCoreLogoCut",
                "sketch": sk,
                "profiles": "all",
                "distance": "0.45 mm",
                "direction": "negative",
                "operation": "cut",
                "targets": ["BottomTray"],
            },
        ),
    )

    # 4. Chamfered QFN Silicon Die Package Ring (hollow frame around raised silicon core island)
    sk_ring = sc.cmd(
        "sketch.create",
        {
            "name": "Esp32ChipRingSketch",
            "plane": {"origin": [0.0, 0.0, -13.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, -1.0, 0.0]},
        },
    )["sketch"]
    poly(sc, sk_ring, chamfer_box(-5.00, -23.20, 5.00, -13.20, 2.00))
    poly(sc, sk_ring, chamfer_box(-3.65, -21.85, 3.65, -14.55, 1.40))
    sc.cmd("sketch.finish", {"sketch": sk_ring})
    print(
        "Esp32ChipRingCut:",
        sc.cmd(
            "solid.extrude",
            {
                "name": "Esp32ChipRingCut",
                "sketch": sk_ring,
                "profiles": [{"point": [0.0, -13.85]}],  # Strictly the annular ring between outer and inner chamfers!
                "distance": "0.45 mm",
                "direction": "negative",
                "operation": "cut",
                "targets": ["BottomTray"],
            },
        ),
    )

    # 5. Dual-Core Processor Chevrons (< >) cut into the raised silicon core island
    sk_core = sc.cmd(
        "sketch.create",
        {
            "name": "Esp32DualCoreSketch",
            "plane": {"origin": [0.0, 0.0, -13.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, -1.0, 0.0]},
        },
    )["sketch"]
    chev_l = [
        (-0.80, -16.25),
        (-2.75, -18.20),
        (-0.80, -20.15),
        (-0.80, -18.95),
        (-1.55, -18.20),
        (-0.80, -17.45),
    ]
    chev_r = [(-x, y) for x, y in reversed(chev_l)]
    poly(sc, sk_core, chev_l)
    poly(sc, sk_core, chev_r)
    sc.cmd("sketch.finish", {"sketch": sk_core})
    print(
        "Esp32DualCoreCut:",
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
        ),
    )

    print("PF_Bottom:", sc.cmd("body.print_face", {"body": "BottomTray", "point": [0.0, -6.0, -13.0]}))

    des = sc.tool("inspect_design", {"sketches": False})
    print("WARNS:", [f["name"] for f in des.get("timeline", []) if f.get("warning")])
    print("ERRS:", [f["name"] for f in des.get("timeline", []) if f.get("error")])

    renders = os.path.join(REPO, "renders")
    sc.tool("screenshot", {"view": "bottom", "source": "model", "grid": False, "axes": False, "width": 1200, "height": 900, "path": os.path.join(renders, "v2.2.0_bottom.png")})
    sc.tool("screenshot", {"source": "model", "grid": False, "axes": False, "camera": {"target": [0.0, 17.5, -13.0], "yaw": 0.45, "pitch": -0.85, "distance": 75.0}, "width": 1200, "height": 900, "path": os.path.join(renders, "v2.2.0_bottom_iso.png")})
    sc.close()


if __name__ == "__main__":
    main()
