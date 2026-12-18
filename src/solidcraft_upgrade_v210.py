import json
import subprocess

CLI = r"C:\Program Files\SolidCraft\solidcraft-cli.exe"
ADDR = "127.0.0.1:27878"


class SCClient:
    def __init__(self):
        self.proc = subprocess.Popen(
            [CLI, "mcp", "--connect", ADDR, "--allow-path", r"C:\Users\Evdok\.gemini\antigravity\scratch\esp32-wroom-case"],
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
                "clientInfo": {"name": "esp32-v210", "version": "1.0"},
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


def draw_closed_poly(sc, sketch_id, pts):
    return sc.cmd(
        "sketch.line",
        {"sketch": sketch_id, "points": [[p[0], p[1]] for p in pts], "closed": True},
    )


def main():
    sc = SCClient()

    # Restore checkpoint 14 so edits are clean and idempotent
    print("RESTORE:", sc.cmd("edit.restore_checkpoint", {"checkpoint": 14, "keep": True}))

    # 1. Remove previous shallow GripGroove_* features and their orphan GripSketch_* sketches
    des = sc.tool("inspect_design", {"sketches": False})
    old_grips = [f["name"] for f in des.get("timeline", []) if f["name"].startswith("GripGroove_") or f["name"].startswith("GripSketch_")]
    if old_grips:
        print("DEL_GRIPS:", sc.cmd("timeline.delete", {"features": old_grips}))

    # 2. Bottom pin-header access slots (under left & right 1x15 headers: X in +-11.00..14.40, Y in -2.30..37.25)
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
    print(
        "PinSlotsCut:",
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
        ),
    )
    print(
        "PinSlotsChamfer:",
        sc.cmd(
            "solid.chamfer",
            {
                "name": "PinSlotsChamfer",
                "body": "BottomTray",
                "edges": [[11.00, 17.50, -13.00], [-11.00, 17.50, -13.00]],
                "distance": "0.45 mm",
                "tangent_chain": True,
            },
        ),
    )

    # 3. Aligned 45-deg self-supporting Side Cooling Vents (wall-only cuts so internal ribs stay intact!)
    vent_ys = [9.0, 12.5, 16.0, 19.5, 23.0]
    hw = 0.75

    # 3a. BottomTray side cooling vents on Left (X=-18.5..-15.5) & Right (X=15.5..18.5)
    for side, x0 in [("Left", -18.5), ("Right", 15.5)]:
        sk_tray_vents = sc.cmd(
            "sketch.create",
            {
                "name": f"SideVentsTraySketch_{side}",
                "plane": {"origin": [x0, 0.0, 0.0], "x_dir": [0.0, 1.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
            },
        )["sketch"]
        for yc in vent_ys:
            draw_closed_poly(
                sc,
                sk_tray_vents,
                [
                    (yc, -9.50),
                    (yc + hw, -9.50 + hw),
                    (yc + hw, -3.30 - hw),
                    (yc, -3.30),
                    (yc - hw, -3.30 - hw),
                    (yc - hw, -9.50 + hw),
                ],
            )
        sc.cmd("sketch.finish", {"sketch": sk_tray_vents})
        print(
            f"SideVents_Tray_{side}:",
            sc.cmd(
                "solid.extrude",
                {
                    "name": f"SideVents_Tray_{side}",
                    "sketch": sk_tray_vents,
                    "profiles": "all",
                    "distance": "3.0 mm",
                    "direction": "positive",
                    "operation": "cut",
                    "targets": ["BottomTray"],
                },
            ),
        )

    # 3b. TopCover side cooling vents on Left (X=-18.5..-15.5) & Right (X=15.5..18.5)
    for side, x0 in [("Left", -18.5), ("Right", 15.5)]:
        sk_cover_vents = sc.cmd(
            "sketch.create",
            {
                "name": f"SideVentsCoverSketch_{side}",
                "plane": {"origin": [x0, 0.0, 0.0], "x_dir": [0.0, 1.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
            },
        )["sketch"]
        for yc in vent_ys:
            draw_closed_poly(
                sc,
                sk_cover_vents,
                [
                    (yc, 0.50),
                    (yc + hw, 0.50 + hw),
                    (yc + hw, 3.80 - hw),
                    (yc, 3.80),
                    (yc - hw, 3.80 - hw),
                    (yc - hw, 0.50 + hw),
                ],
            )
        sc.cmd("sketch.finish", {"sketch": sk_cover_vents})
        print(
            f"SideVents_Cover_{side}:",
            sc.cmd(
                "solid.extrude",
                {
                    "name": f"SideVents_Cover_{side}",
                    "sketch": sk_cover_vents,
                    "profiles": "all",
                    "distance": "3.0 mm",
                    "direction": "positive",
                    "operation": "cut",
                    "targets": ["TopCover"],
                },
            ),
        )

    des_after = sc.tool("inspect_design", {"sketches": False})
    warns = [(f["id"], f["name"], f["warning"]) for f in des_after.get("timeline", []) if f.get("warning")]
    errs = [(f["id"], f["name"], f["error"]) for f in des_after.get("timeline", []) if f.get("error")]
    print("WARNINGS:", warns)
    print("ERRORS:", errs)
    sc.close()


if __name__ == "__main__":
    main()
