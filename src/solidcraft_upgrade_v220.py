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
                "clientInfo": {"name": "esp32-v220", "version": "1.0"},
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


def mirror_x(pts):
    return [(-x, y) for x, y in reversed(pts)]


def main():
    sc = SCClient()

    # Restore checkpoint 15 so logo placement is clean & idempotent
    print("RESTORE:", sc.cmd("edit.restore_checkpoint", {"checkpoint": 15, "keep": True}))

    # Bottom face sketch oriented for natural bottom view:
    # origin Z = -13.0, x_dir = [+1, 0, 0], y_dir = [0, -1, 0]
    # Normal = (1,0,0) x (0,-1,0) = (0,0,-1) outward.
    # World Y = -sketch_y, so sketch_y = -4.5 is near USB-C (top of bottom view),
    # sketch_y = -29.2 is near Antenna end (bottom of bottom view), X = +right / -left.
    sk = sc.cmd(
        "sketch.create",
        {
            "name": "Esp32PiLogoSketch",
            "plane": {"origin": [0.0, 0.0, -13.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, -1.0, 0.0]},
        },
    )["sketch"]

    # Shift Y so full emblem + text sits dead-centered between PinSlots (world Y in -2.30..37.25, center ~17.5)
    dy = -36.5  # maps original +32.10 -> -4.40 (world Y=+4.40), original +11.40 -> -25.10 (world Y=+25.10)

    def sp(pts):
        return [(x, y + dy) for x, y in pts]

    # --- ESP32 Raspberry-Pi-style faceted crest ---
    # 1. Twin calyx leaves at top
    leaf_r = [
        (0.90, 27.60),
        (3.40, 27.00),
        (6.40, 29.00),
        (5.50, 31.30),
        (2.30, 30.80),
    ]
    poly(sc, sk, sp(leaf_r))
    poly(sc, sk, sp(mirror_x(leaf_r)))

    # 2. Central RF beacon diamond between leaves
    crown = [
        (0.00, 32.10),
        (1.30, 30.20),
        (0.00, 28.40),
        (-1.30, 30.20),
    ]
    poly(sc, sk, sp(crown))

    # 3. Upper-center pentagonal facet
    top_cell = [
        (0.00, 26.80),
        (2.30, 25.40),
        (1.75, 22.90),
        (-1.75, 22.90),
        (-2.30, 25.40),
    ]
    poly(sc, sk, sp(top_cell))

    # 4. Upper-side berry lobes
    upper_r = [
        (3.35, 25.40),
        (6.45, 24.40),
        (7.10, 20.80),
        (4.60, 19.60),
        (2.90, 22.40),
    ]
    poly(sc, sk, sp(upper_r))
    poly(sc, sk, sp(mirror_x(upper_r)))

    # 5. Central Microchip QFN Drupelet (recessed ring frame around raised silicon core pad)
    qfn_out = [
        (1.35, 21.75),
        (2.45, 20.65),
        (2.45, 18.35),
        (1.35, 17.25),
        (-1.35, 17.25),
        (-2.45, 18.35),
        (-2.45, 20.65),
        (-1.35, 21.75),
    ]
    qfn_in = [
        (0.95, 20.45),
        (0.95, 18.55),
        (-0.95, 18.55),
        (-0.95, 20.45),
    ]
    poly(sc, sk, sp(qfn_out))
    poly(sc, sk, sp(qfn_in))

    # 6. Lower-side berry lobes
    lower_r = [
        (4.25, 18.45),
        (6.65, 19.35),
        (5.55, 15.20),
        (2.85, 13.85),
        (2.45, 16.50),
    ]
    poly(sc, sk, sp(lower_r))
    poly(sc, sk, sp(mirror_x(lower_r)))

    # 7. Bottom apex drupelet
    bot_cell = [
        (1.50, 16.10),
        (1.90, 13.45),
        (0.00, 11.40),
        (-1.90, 13.45),
        (-1.50, 16.10),
    ]
    poly(sc, sk, sp(bot_cell))

    # 8. Bold "ESP32" typography cleanly centered underneath the crest (sketch_y = -29.2 -> world Y = +29.2)
    t_logo = sc.cmd(
        "sketch.text",
        {
            "sketch": sk,
            "text": "ESP32",
            "at": [0.0, -29.2],
            "height": 3.8,
            "align": "center",
            "vertical_align": "middle",
            "font": r"C:\Windows\Fonts\segoeuib.ttf",
        },
    )
    print("TEXT_ESP32:", t_logo)

    sc.cmd("sketch.finish", {"sketch": sk})

    # Extrude-cut 0.45 mm inward (+Z -> direction: negative since normal is -Z)
    print(
        "Esp32PiLogoCut:",
        sc.cmd(
            "solid.extrude",
            {
                "name": "Esp32PiLogoCut",
                "sketch": sk,
                "profiles": "all",
                "distance": "0.45 mm",
                "direction": "negative",
                "operation": "cut",
                "targets": ["BottomTray"],
            },
        ),
    )

    # Ensure print face picks clean un-engraved flat bottom land
    print("PF_Bottom:", sc.cmd("body.print_face", {"body": "BottomTray", "point": [0.0, -6.0, -13.0]}))

    des = sc.tool("inspect_design", {"sketches": False})
    print("WARNS:", [f["name"] for f in des.get("timeline", []) if f.get("warning")])
    print("ERRS:", [f["name"] for f in des.get("timeline", []) if f.get("error")])

    # Render bottom view + underside iso view so 3D depth of engraving is clearly visible
    renders = os.path.join(REPO, "renders")
    sc.tool("screenshot", {"view": "bottom", "source": "model", "grid": False, "axes": False, "width": 1200, "height": 900, "path": os.path.join(renders, "v2.2.0_bottom.png")})
    sc.tool("screenshot", {"source": "model", "grid": False, "axes": False, "camera": {"target": [0.0, 17.5, -13.0], "yaw": 0.45, "pitch": -0.85, "distance": 75.0}, "width": 1200, "height": 900, "path": os.path.join(renders, "v2.2.0_bottom_iso.png")})
    sc.close()


if __name__ == "__main__":
    main()
