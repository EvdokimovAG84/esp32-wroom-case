import json
import os
import shutil
import struct
import subprocess
import xml.etree.ElementTree as ET
import zipfile

CLI = r"C:\Program Files\SolidCraft\solidcraft-cli.exe"
ADDR = "127.0.0.1:27878"
REPO = r"C:\Users\Evdok\.gemini\antigravity\scratch\esp32-wroom-case"
DOC = os.path.join(REPO, "cad", "esp32_case_fan_v450.sc")
STEP_OUT = os.path.join(REPO, "cad", "esp32_case_v4_5_0_fan.step")
REL_DIR = os.path.join(REPO, "releases", "v4.5.0_fan_2026-12-18")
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
                "clientInfo": {"name": "esp32-fan-v450", "version": "1.0"},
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


def read_stl_binary(path):
    with open(path, "rb") as f:
        hdr = f.read(80)
        count = struct.unpack("<I", f.read(4))[0]
        tris = []
        for _ in range(count):
            data = struct.unpack("<12fH", f.read(50))
            tris.append((data[0:3], data[3:6], data[6:9], data[9:12], data[12]))
    return hdr, tris


def write_stl_binary(path, tris, header_text="SolidCraft Two-Color Export"):
    hdr = header_text.encode("ascii", errors="ignore")[:80].ljust(80, b"\x00")
    with open(path, "wb") as f:
        f.write(hdr)
        f.write(struct.pack("<I", len(tris)))
        for n, v1, v2, v3, attr in tris:
            f.write(struct.pack("<12fH", *n, *v1, *v2, *v3, attr))


def translate_bottom_to_bed(tris, bot_z=-11.80, center_y=15.05):
    """Rigid translation so BottomTray & BottomLogo_White sit centered at (0,0) on Z=0 print bed."""
    out = []
    for n, v1, v2, v3, attr in tris:
        def xfb(v):
            return (v[0], v[1] - center_y, v[2] - bot_z)
        out.append((n, xfb(v1), xfb(v2), xfb(v3), attr))
    return out


def flip_top_to_bed(tris, top_z=9.50, center_y=15.05):
    out = []
    for n, v1, v2, v3, attr in tris:
        def xfc(v):
            return (v[0], center_y - v[1], top_z - v[2])
        nn = (n[0], -n[1], -n[2])
        out.append((nn, xfc(v1), xfc(v2), xfc(v3), attr))
    return out


def merge_tris_to_3mf_mesh(tris):
    vmap = {}
    verts = []
    faces = []
    for _, v1, v2, v3, _ in tris:
        idx = []
        for v in (v1, v2, v3):
            key = (round(v[0], 5), round(v[1], 5), round(v[2], 5))
            i = vmap.get(key)
            if i is None:
                i = len(verts)
                vmap[key] = i
                verts.append(key)
            idx.append(i)
        faces.append(tuple(idx))
    return verts, faces


def write_twocolor_3mf(path, bottom_tris, bot_logo_tris, top_tris, label_tris, thumb_bytes=None):
    NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
    ET.register_namespace("", NS)

    model = ET.Element(f"{{{NS}}}model", {"unit": "millimeter", "xml:lang": "en-US"})
    md = ET.SubElement(model, f"{{{NS}}}metadata", {"name": "Application"})
    md.text = "SolidCraft"

    res = ET.SubElement(model, f"{{{NS}}}resources")
    bm = ET.SubElement(res, f"{{{NS}}}basematerials", {"id": "1"})
    ET.SubElement(bm, f"{{{NS}}}base", {"name": "Black PETG", "displaycolor": "#1B1D21FF"})
    ET.SubElement(bm, f"{{{NS}}}base", {"name": "White PETG", "displaycolor": "#F5F7FAFF"})

    def add_mesh_obj(oid, name, tris, pindex):
        obj = ET.SubElement(res, f"{{{NS}}}object", {"id": str(oid), "type": "model", "name": name, "pid": "1", "pindex": str(pindex)})
        mesh = ET.SubElement(obj, f"{{{NS}}}mesh")
        verts_el = ET.SubElement(mesh, f"{{{NS}}}vertices")
        tris_el = ET.SubElement(mesh, f"{{{NS}}}triangles")
        verts, faces = merge_tris_to_3mf_mesh(tris)
        for x, y, z in verts:
            ET.SubElement(verts_el, f"{{{NS}}}vertex", {"x": f"{x:.5f}", "y": f"{y:.5f}", "z": f"{z:.5f}"})
        for i1, i2, i3 in faces:
            ET.SubElement(tris_el, f"{{{NS}}}triangle", {"v1": str(i1), "v2": str(i2), "v3": str(i3), "pid": "1", "p1": str(pindex)})
        return obj

    add_mesh_obj(2, "BottomTray_Black", bottom_tris, 0)
    add_mesh_obj(3, "BottomLogo_White", bot_logo_tris, 1)
    asm_bot = ET.SubElement(res, f"{{{NS}}}object", {"id": "4", "type": "model", "name": "BottomTray_TwoColor"})
    comps_bot = ET.SubElement(asm_bot, f"{{{NS}}}components")
    ET.SubElement(comps_bot, f"{{{NS}}}component", {"objectid": "2"})
    ET.SubElement(comps_bot, f"{{{NS}}}component", {"objectid": "3"})

    add_mesh_obj(5, "TopCover_Black", top_tris, 0)
    add_mesh_obj(6, "TopLabels_White", label_tris, 1)
    asm_top = ET.SubElement(res, f"{{{NS}}}object", {"id": "7", "type": "model", "name": "TopCover_TwoColor"})
    comps_top = ET.SubElement(asm_top, f"{{{NS}}}components")
    ET.SubElement(comps_top, f"{{{NS}}}component", {"objectid": "5"})
    ET.SubElement(comps_top, f"{{{NS}}}component", {"objectid": "6"})

    build = ET.SubElement(model, f"{{{NS}}}build")
    ET.SubElement(build, f"{{{NS}}}item", {"objectid": "4", "transform": "1 0 0 0 1 0 0 0 1 -22 0 0"})
    ET.SubElement(build, f"{{{NS}}}item", {"objectid": "7", "transform": "1 0 0 0 1 0 0 0 1 22 0 0"})

    xml_bytes = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(model, encoding="utf-8")

    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        ' <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        ' <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
        ' <Default Extension="png" ContentType="image/png"/>\n'
        '</Types>\n'
    ).encode("utf-8")

    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        ' <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
        + (' <Relationship Target="/Metadata/thumbnail.png" Id="rel1" Type="http://schemas.microsoft.com/package/2006/relationships/metadata/thumbnail"/>\n' if thumb_bytes else '')
        + '</Relationships>\n'
    ).encode("utf-8")

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("3D/3dmodel.model", xml_bytes)
        if thumb_bytes:
            zf.writestr("Metadata/thumbnail.png", thumb_bytes)


def main():
    os.makedirs(REL_DIR, exist_ok=True)
    os.makedirs(REND_DIR, exist_ok=True)

    sc = SCClient()
    print("DOC_OPEN:", sc.cmd("doc.open", {"path": DOC, "new_tab": True}))

    des = sc.tool("inspect_design", {"sketches": False, "measure": False, "bodies": False, "joints": False, "timeline": "summary"})
    existing = {f["name"] for f in des.get("timeline", [])}

    # Remove old v4.3.0 / prior v4.5.0 snaps, rabbet, bottom logo cuts & labels cleanly
    to_del_names = [
        "BottomLogoCombineCut", "BottomLogo_Core", "BottomLogo_Ring", "BottomLogo_Rf",
        "Esp32DualCoreCut", "Esp32ChipRingCut", "Esp32SmoothRfCut",
        "LabelsCombineCut", "Labels_White", "ButtonLabelsCut", "ButtonLabelSketch",
        "SnapWindows_FrontEnd_R", "SnapWindowSketch_FrontEnd_R", "SnapArms_FrontEnd_R", "SnapArmSketch_FrontEnd_R",
        "SnapWindows_FrontEnd_L", "SnapWindowSketch_FrontEnd_L", "SnapArms_FrontEnd_L", "SnapArmSketch_FrontEnd_L",
        "SnapWindows_Rear", "SnapWindowSketch_Rear", "SnapArms_Rear", "SnapArmSketch_Rear",
        "SnapWindows_Front", "SnapWindowSketch_Front", "SnapArms_Front", "SnapArmSketch_Front",
        "TopCover_RabbetRelief", "TopRabbetReliefSketch", "TopCover_RabbetTongue", "TopRabbetTongueSketch",
        "BottomTray_SnapBridges", "SnapBridgeSketch", "BottomTray_RabbetCut", "BottomRabbetSketch",
        "SnapPockets_FrontEnd_R", "SnapPocketSketch_FrontEnd_R",
        "SnapPockets_FrontEnd_L", "SnapPocketSketch_FrontEnd_L",
        "SnapPockets_Rear", "SnapPocketSketch_Rear",
        "SnapPockets_Front", "SnapPocketSketch_Front",
    ]
    to_del = [n for n in to_del_names if n in existing]
    if to_del:
        print("Deleting old snap/rabbet/label features:", to_del)
        sc.cmd("timeline.delete", {"features": to_del})

    # Tighten RearPryNotch to 0.45 mm depth so BottomTray 0.90 mm rabbet rim retains full thickness behind it
    if "RearPryNotch" in existing:
        try:
            sc.cmd("timeline.edit", {"feature": "RearPryNotch", "set": {"distance": "0.45 mm"}})
        except Exception as e:
            print("RearPryNotch edit note:", e)

    # =========================================================================
    # A. 360-DEG STEPPED TONGUE-AND-GROOVE (RABBET) INTERLOCKING SEAM
    #    - Outer rim (BottomTray): 0.90 mm thick (2 x 0.45 mm lines) around perimeter, Z = -1.20 -> -2.60
    #    - Inner tongue (TopCover): 0.90 mm thick (2 x 0.45 mm lines), Z = -1.20 -> -2.55, 0.05 mm radial & Z clearance
    #    - Skips USB-C opening & the 6 independent SnapArm flex zones
    # =========================================================================
    sk_rab_b = sc.cmd("sketch.create", {
        "name": "BottomRabbetSketch",
        "plane": {"origin": [0.0, 0.0, -1.15], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
    })["sketch"]
    # Cut ONLY the wall-step ring (leaves interior PCB standoffs completely untouched!)
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_rab_b, "p0": [-16.40, -13.30], "p1": [16.40, 43.40], "radius": 4.60})
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_rab_b, "p0": [-15.50, -12.40], "p1": [15.50, 42.50], "radius": 3.70})
    sc.cmd("sketch.finish", {})
    insp_rb = sc.cmd("sketch.inspect", {"sketch": sk_rab_b})
    ring_profs_b = [p["index"] for p in insp_rb.get("profiles", []) if p.get("holes")]
    if not ring_profs_b:
        ring_profs_b = [min(insp_rb["profiles"], key=lambda p: p["area_mm2"])["index"]]
    print("BottomTray_RabbetCut:", sc.cmd("solid.extrude", {
        "name": "BottomTray_RabbetCut",
        "sketch": sk_rab_b,
        "profiles": ring_profs_b,
        "distance": "1.45 mm",  # -1.15 -> -2.60
        "direction": "negative",
        "operation": "cut",
        "targets": ["BottomTray"],
    }))

    # Restore full 1.60 mm bridge thickness above the 6 SnapWindows (-1.20 -> -2.65)
    sk_br = sc.cmd("sketch.create", {
        "name": "SnapBridgeSketch",
        "plane": {"origin": [0.0, 0.0, -1.20], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
    })["sketch"]
    for y0, y1 in [(-8.05, 0.45), (26.75, 37.75)]:
        sc.cmd("sketch.rectangle.two_point", {"sketch": sk_br, "p0": [-16.42, y0], "p1": [-15.70, y1]})
        sc.cmd("sketch.rectangle.two_point", {"sketch": sk_br, "p0": [15.70, y0], "p1": [16.42, y1]})
    sc.cmd("sketch.rectangle.two_point", {"sketch": sk_br, "p0": [-11.50, -13.32], "p1": [-7.00, -12.60]})
    sc.cmd("sketch.rectangle.two_point", {"sketch": sk_br, "p0": [7.00, -13.32], "p1": [11.50, -12.60]})
    sc.cmd("sketch.finish", {})
    print("BottomTray_SnapBridges:", sc.cmd("solid.extrude", {
        "name": "BottomTray_SnapBridges",
        "sketch": sk_br,
        "profiles": "all",
        "distance": "1.45 mm",  # -1.20 -> -2.65
        "direction": "negative",
        "operation": "join",
        "participants": ["BottomTray"],
    }))

    # TopCover matching 0.90 mm stepped interlocking tongue (-1.15 -> -2.55)
    sk_rab_t = sc.cmd("sketch.create", {
        "name": "TopRabbetTongueSketch",
        "plane": {"origin": [0.0, 0.0, -1.15], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
    })["sketch"]
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_rab_t, "p0": [-16.35, -13.25], "p1": [16.35, 43.35], "radius": 4.55})
    sc.cmd("sketch.rectangle.rounded", {"sketch": sk_rab_t, "p0": [-15.45, -12.35], "p1": [15.45, 42.45], "radius": 3.65})
    sc.cmd("sketch.finish", {})
    insp_rt = sc.cmd("sketch.inspect", {"sketch": sk_rab_t})
    ring_profs = [p["index"] for p in insp_rt.get("profiles", []) if p.get("holes")]
    if not ring_profs:
        ring_profs = [min(insp_rt["profiles"], key=lambda p: p["area_mm2"])["index"]]
    print("TopCover_RabbetTongue:", sc.cmd("solid.extrude", {
        "name": "TopCover_RabbetTongue",
        "sketch": sk_rab_t,
        "profiles": ring_profs,
        "distance": "1.40 mm",  # -1.15 -> -2.55 (0.05 mm Z clearance to -2.60 step)
        "direction": "negative",
        "operation": "join",
        "participants": ["TopCover"],
    }))

    # Cut clean relief slots in TopCover's rabbet tongue at USB-C & all 6 SnapArm flex zones
    sk_rel = sc.cmd("sketch.create", {
        "name": "TopRabbetReliefSketch",
        "plane": {"origin": [0.0, 0.0, -1.20], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
    })["sketch"]
    sc.cmd("sketch.rectangle.two_point", {"sketch": sk_rel, "p0": [-11.75, -13.45], "p1": [11.75, -12.00]})
    for y0, y1 in [(-8.35, 0.75), (26.45, 38.05)]:
        sc.cmd("sketch.rectangle.two_point", {"sketch": sk_rel, "p0": [-16.60, y0], "p1": [-15.20, y1]})
        sc.cmd("sketch.rectangle.two_point", {"sketch": sk_rel, "p0": [15.20, y0], "p1": [16.60, y1]})
    sc.cmd("sketch.finish", {})
    print("TopCover_RabbetRelief:", sc.cmd("solid.extrude", {
        "name": "TopCover_RabbetRelief",
        "sketch": sk_rel,
        "profiles": "all",
        "distance": "1.45 mm",
        "direction": "negative",
        "operation": "cut",
        "targets": ["TopCover"],
    }))

    # =========================================================================
    # B. 6 HEAVY-DUTY 90-DEG SHOULDERED THROUGH-WINDOW SNAP-FIT LATCHES
    #    - Side snaps: neck 0.90 mm (2 x 0.45 mm lines), root 1.10 mm, 1.00 mm tooth into through-window!
    #    - FrontEnd snaps: neck 1.10 mm, root 1.25 mm, 1.15 mm tooth into through-window!
    #    - Window roof Z = -2.65, Tooth flat 90-deg lock shoulder Z = -2.65 (zero cam-out, zero play!)
    # =========================================================================
    arm_side_pos = [
        (14.55, 7.95),
        (15.65, 7.95),
        (15.65, -2.20),
        (16.10, -2.65),   # 0.45 mm 45-deg support-free transition
        (16.70, -2.65),   # 0.60 mm FLAT 90-deg lock shelf (1.00 mm past 15.70 inner wall!)
        (16.70, -3.10),   # 0.45 mm nose land
        (15.50, -4.30),   # 1.20 mm 45-deg snap-in ramp
        (14.75, -4.30),   # inner edge: 0.90 mm neck (15.65 - 14.75 = exact 2 x 0.45 mm!), tapers to 1.10 mm at root
    ]
    win_side_pos = [
        (15.65, -2.20),
        (16.10, -2.65),
        (17.40, -2.65),
        (17.40, -4.50),
        (15.65, -4.50),
    ]

    for label, arm_y0, arm_len, win_y0, win_len in [
        ("Front", -7.80, 8.00, -8.05, 8.50),
        ("Rear", 27.00, 10.50, 26.75, 11.00),
    ]:
        sk_arm = sc.cmd("sketch.create", {
            "name": f"SnapArmSketch_{label}",
            "plane": {"origin": [0.0, arm_y0, 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
        })["sketch"]
        poly(sc, sk_arm, arm_side_pos)
        poly(sc, sk_arm, [(-x, z) for x, z in reversed(arm_side_pos)])
        sc.cmd("sketch.finish", {})
        print(f"SnapArms_{label}:", sc.cmd("solid.extrude", {
            "name": f"SnapArms_{label}",
            "sketch": sk_arm,
            "profiles": "all",
            "distance": f"{arm_len:.2f} mm",
            "direction": "negative",
            "operation": "join",
            "participants": ["TopCover"],
        }))

        sk_win = sc.cmd("sketch.create", {
            "name": f"SnapWindowSketch_{label}",
            "plane": {"origin": [0.0, win_y0, 0.0], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
        })["sketch"]
        poly(sc, sk_win, win_side_pos)
        poly(sc, sk_win, [(-x, z) for x, z in reversed(win_side_pos)])
        sc.cmd("sketch.finish", {})
        print(f"SnapWindows_{label}:", sc.cmd("solid.extrude", {
            "name": f"SnapWindows_{label}",
            "sketch": sk_win,
            "profiles": "all",
            "distance": f"{win_len:.2f} mm",
            "direction": "negative",
            "operation": "cut",
            "targets": ["BottomTray"],
        }))

    # Front-End Dual Heavy Snaps flanking USB-C (|X| = 7.20..11.30, Y = -11.30..-13.75)
    arm_fe_yz = [
        (-11.30, 7.95),
        (-12.55, 7.95),
        (-12.55, -2.20),
        (-13.00, -2.65),
        (-13.75, -2.65),  # 0.75 mm FLAT 90-deg lock shelf (1.15 mm past -12.60 inner wall!)
        (-13.75, -3.10),
        (-12.45, -4.40),
        (-11.45, -4.40),  # 1.10 mm neck -> 1.25 mm root
    ]
    win_fe_yz = [
        (-12.55, -2.20),
        (-13.00, -2.65),
        (-14.30, -2.65),
        (-14.30, -4.60),
        (-12.55, -4.60),
    ]
    for side_tag, ax0, ax_len, wx0, wx_len in [
        ("L", -11.30, 4.10, -11.50, 4.50),
        ("R", 7.20, 4.10, 7.00, 4.50),
    ]:
        sk_fe_a = sc.cmd("sketch.create", {
            "name": f"SnapArmSketch_FrontEnd_{side_tag}",
            "plane": {"origin": [ax0, 0.0, 0.0], "x_dir": [0.0, 1.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
        })["sketch"]
        poly(sc, sk_fe_a, arm_fe_yz)
        sc.cmd("sketch.finish", {})
        print(f"SnapArms_FrontEnd_{side_tag}:", sc.cmd("solid.extrude", {
            "name": f"SnapArms_FrontEnd_{side_tag}",
            "sketch": sk_fe_a,
            "profiles": "all",
            "distance": f"{ax_len:.2f} mm",
            "direction": "positive",
            "operation": "join",
            "participants": ["TopCover"],
        }))

        sk_fe_w = sc.cmd("sketch.create", {
            "name": f"SnapWindowSketch_FrontEnd_{side_tag}",
            "plane": {"origin": [wx0, 0.0, 0.0], "x_dir": [0.0, 1.0, 0.0], "y_dir": [0.0, 0.0, 1.0]},
        })["sketch"]
        poly(sc, sk_fe_w, win_fe_yz)
        sc.cmd("sketch.finish", {})
        print(f"SnapWindows_FrontEnd_{side_tag}:", sc.cmd("solid.extrude", {
            "name": f"SnapWindows_FrontEnd_{side_tag}",
            "sketch": sk_fe_w,
            "profiles": "all",
            "distance": f"{wx_len:.2f} mm",
            "direction": "positive",
            "operation": "cut",
            "targets": ["BottomTray"],
        }))

    # =========================================================================
    # C. BOLDED WHITE SCRIPT LABELS (0.50/0.45 mm LINE-WIDTH READY) + BLACK CASE
    # =========================================================================
    svg_path = os.path.join(REPO, "src", "bold_labels.svg")
    sk_lbl = sc.cmd("sketch.create", {
        "name": "ButtonLabelSketch",
        "plane": {"origin": [0.0, 0.0, 9.50], "x_dir": [1.0, 0.0, 0.0], "y_dir": [0.0, 1.0, 0.0]},
    })["sketch"]
    sc.cmd("sketch.insert_svg", {
        "path": svg_path,
        "at": [-11.5, -9.55],
        "size_from": "viewbox",
        "width": 21.5,
        "align": "origin",
        "fixed": True,
    })
    sc.cmd("sketch.finish", {})

    res_lbl = sc.cmd("solid.extrude", {
        "name": "Labels_White",
        "sketch": sk_lbl,
        "profiles": "all",
        "distance": "0.45 mm",
        "direction": "negative",
        "operation": "new_body",
    })
    label_bodies = res_lbl.get("created_bodies", [])
    print("Created White Label bodies:", label_bodies)

    print("COMBINE_CUT:", sc.cmd("solid.combine", {
        "name": "LabelsCombineCut",
        "target": "TopCover",
        "tools": label_bodies,
        "operation": "cut",
        "keep_tools": True,
    }))

    # Bottom RF-Core ESP32 Emblem White Inlays (0.45 mm deep from Z=-11.80 -> -11.35)
    bottom_logo_bodies = []
    for fname, sk_name, profs in [
        ("BottomLogo_Rf", "Esp32SmoothRfSketch", "all"),
        ("BottomLogo_Ring", "Esp32SquircleRingSketch", [{"point": [0.0, -14.20]}]),
        ("BottomLogo_Core", "Esp32DualCoreSketch", "all"),
    ]:
        rb = sc.cmd("solid.extrude", {
            "name": fname,
            "sketch": sk_name,
            "profiles": profs,
            "distance": "0.45 mm",
            "direction": "negative",
            "operation": "new_body",
        })
        created_b = rb.get("created_bodies", [])
        print(f"Created {fname}:", created_b)
        bottom_logo_bodies.extend(created_b)

    print("BOTTOM_COMBINE_CUT:", sc.cmd("solid.combine", {
        "name": "BottomLogoCombineCut",
        "target": "BottomTray",
        "tools": bottom_logo_bodies,
        "operation": "cut",
        "keep_tools": True,
    }))

    all_white_bodies = label_bodies + bottom_logo_bodies
    print("BLACK_CASE:", sc.cmd("appearance.assign", {
        "bodies": ["BottomTray", "TopCover"],
        "color": "#1B1D21",
        "name": "Black PETG",
        "pbr": {"metallic": 0.0, "roughness": 0.55, "dielectric_ior": 1.50},
    }))
    print("WHITE_LABELS_AND_LOGO:", sc.cmd("appearance.assign", {
        "bodies": all_white_bodies,
        "color": "#F5F7FA",
        "name": "White PETG",
        "pbr": {"metallic": 0.0, "roughness": 0.42, "dielectric_ior": 1.50},
    }))

    # Re-assert print faces
    sc.cmd("body.print_face", {"body": "BottomTray", "point": [0.0, -6.0, -11.80]})
    sc.cmd("body.print_face", {"body": "TopCover", "point": [-14.0, 15.0, 9.50]})

    # =========================================================================
    # D. FULL ENGINEERING VERIFICATION
    # =========================================================================
    des_after = sc.tool("inspect_design", {"sketches": False, "measure": False, "bodies": False, "joints": False, "timeline": "summary"})
    warns = [(f["id"], f["name"], f["warning"]) for f in des_after.get("timeline", []) if f.get("warning")]
    errs = [(f["id"], f["name"], f["error"]) for f in des_after.get("timeline", []) if f.get("error")]
    print("WARNS:", warns)
    print("ERRS:", errs)

    all_case_bodies = ["BottomTray", "TopCover"] + all_white_bodies
    interf_all = sc.cmd("inspect.interference", {"bodies": all_case_bodies, "against": "*"})
    print("INTERF_ALL_VS_REST:", interf_all.get("count"), "unchecked:", interf_all.get("unchecked"))
    interf_self = sc.cmd("inspect.interference", {"bodies": all_case_bodies})
    print("INTERF_SELF:", interf_self.get("count"), "unchecked:", interf_self.get("unchecked"))

    for sw in ("Button_black_001", "Button_black_002", "PCB"):
        clr = sc.cmd("inspect.clearance", {"bodies": ["TopCover"], "against": [sw], "clearance": 1.0})
        print(f"CLEARANCE TopCover vs {sw}: near={clr.get('near')}, overlaps={clr.get('overlaps')}")

    for bname, pdir in [("BottomTray", [0, 0, 1]), ("TopCover", [0, 0, -1])]:
        ov = sc.cmd("inspect.overhang.report", {"body": bname, "angle": 45.0, "direction": pdir})
        print(f"OVERHANG {bname}: complete={ov.get('complete')} count={len(ov.get('faces', []))} total_area={ov.get('total_area_mm2')}")

    total_vol = 0.0
    lbl_vol = 0.0
    bot_lbl_vol = 0.0
    for bname in all_case_bodies:
        m = sc.tool("measure", {"body": bname, "summary": True})
        b0 = m["bodies"][0]
        total_vol += b0["volume_mm3"]
        if bname in label_bodies:
            lbl_vol += b0["volume_mm3"]
        elif bname in bottom_logo_bodies:
            bot_lbl_vol += b0["volume_mm3"]
        else:
            g = round(b0["volume_mm3"] * 1.29 / 1000.0, 2)
            print(f"MEASURE {bname}: faces={b0['faces']} closed={b0['closed']} vol={b0['volume_mm3']:.2f} mm3 (~{g} g PETG) bbox={b0['bbox']}")
    print(f"MEASURE Top White Labels ({len(label_bodies)} bodies): total_vol={lbl_vol:.2f} mm3 (~{lbl_vol*1.29/1000:.3f} g PETG)")
    print(f"MEASURE Bottom White Logo ({len(bottom_logo_bodies)} bodies): total_vol={bot_lbl_vol:.2f} mm3 (~{bot_lbl_vol*1.29/1000:.3f} g PETG)")
    print(f"TOTAL_CASE_WEIGHT: ~{total_vol*1.29/1000:.2f} g PETG")

    print("PRINT_FACES:", sc.cmd("body.print_faces", {"bodies": ["BottomTray", "TopCover"]}))

    # =========================================================================
    # E. SAVE, STEP, ALIGNED BLACK/WHITE STL & 2-COLOR 3MF, AND RENDERS
    # =========================================================================
    print("SAVE:", sc.cmd("file.save", {"path": DOC, "overwrite": True}))
    print("STEP:", sc.cmd("file.export_step", {"path": STEP_OUT, "bodies": all_case_bodies}))

    bot_stl = os.path.join(REL_DIR, "esp32_case_bottom_tray_black.stl")
    bot_logo_stl = os.path.join(REL_DIR, "esp32_case_bottom_logo_white.stl")
    top_stl = os.path.join(REL_DIR, "esp32_case_top_cover_black.stl")
    lbl_stl = os.path.join(REL_DIR, "esp32_case_top_labels_white.stl")
    plate_3mf = os.path.join(REL_DIR, "esp32_case_plate.3mf")

    td = os.path.join(REPO, ".tmp_export")
    os.makedirs(td, exist_ok=True)
    try:
        raw_bot = os.path.join(td, "raw_bot.stl")
        raw_bot_logo = os.path.join(td, "raw_bot_logo.stl")
        raw_top = os.path.join(td, "raw_top.stl")
        raw_lbl = os.path.join(td, "raw_lbl.stl")
        raw_3mf_thumb = os.path.join(td, "thumb.3mf")
        sc.cmd("file.export", {"path": raw_bot, "bodies": ["BottomTray"], "format": "stl", "quality": "fine", "lay_on_print_faces": False})
        sc.cmd("file.export", {"path": raw_bot_logo, "bodies": bottom_logo_bodies, "format": "stl", "quality": "fine", "lay_on_print_faces": False})
        sc.cmd("file.export", {"path": raw_top, "bodies": ["TopCover"], "format": "stl", "quality": "fine", "lay_on_print_faces": False})
        sc.cmd("file.export", {"path": raw_lbl, "bodies": label_bodies, "format": "stl", "quality": "fine", "lay_on_print_faces": False})
        sc.cmd("file.export_3mf", {"path": raw_3mf_thumb, "bodies": ["BottomTray", "TopCover"], "quality": "standard", "lay_on_print_faces": True})

        _, raw_bot_tris = read_stl_binary(raw_bot)
        _, raw_bot_logo_tris = read_stl_binary(raw_bot_logo)
        _, raw_top_tris = read_stl_binary(raw_top)
        _, raw_lbl_tris = read_stl_binary(raw_lbl)

        bot_bed_tris = translate_bottom_to_bed(raw_bot_tris, bot_z=-11.80, center_y=15.05)
        bot_logo_bed_tris = translate_bottom_to_bed(raw_bot_logo_tris, bot_z=-11.80, center_y=15.05)
        top_bed_tris = flip_top_to_bed(raw_top_tris, top_z=9.50, center_y=15.05)
        lbl_bed_tris = flip_top_to_bed(raw_lbl_tris, top_z=9.50, center_y=15.05)

        write_stl_binary(bot_stl, bot_bed_tris, "BottomTray Black PETG")
        write_stl_binary(bot_logo_stl, bot_logo_bed_tris, "Bottom Logo White PETG")
        write_stl_binary(top_stl, top_bed_tris, "TopCover Black PETG")
        write_stl_binary(lbl_stl, lbl_bed_tris, "Button Labels White PETG")

        thumb_bytes = None
        try:
            with zipfile.ZipFile(raw_3mf_thumb, "r") as zt:
                if "Metadata/thumbnail.png" in zt.namelist():
                    thumb_bytes = zt.read("Metadata/thumbnail.png")
        except Exception:
            pass

        write_twocolor_3mf(plate_3mf, bot_bed_tris, bot_logo_bed_tris, top_bed_tris, lbl_bed_tris, thumb_bytes=thumb_bytes)
        print("3MF_TWOCOLOR_SIZE:", os.path.getsize(plate_3mf), "BOT_STL:", os.path.getsize(bot_stl), "BOT_LOGO_STL:", os.path.getsize(bot_logo_stl), "TOP_STL:", os.path.getsize(top_stl), "LBL_STL:", os.path.getsize(lbl_stl))
    finally:
        shutil.rmtree(td, ignore_errors=True)

    sc.tool("screenshot", {"source": "model", "view": "iso", "grid": False, "axes": False, "width": 1200, "height": 900, "path": os.path.join(REND_DIR, "v4.5.0_iso.png")})
    sc.tool("screenshot", {"source": "model", "view": "top", "grid": False, "axes": False, "width": 1200, "height": 900, "path": os.path.join(REND_DIR, "v4.5.0_top.png")})
    sc.tool("screenshot", {"source": "model", "view": "bottom", "grid": False, "axes": False, "width": 1200, "height": 900, "path": os.path.join(REND_DIR, "v4.5.0_bottom.png")})
    sc.tool("screenshot", {"source": "model", "grid": False, "axes": False, "width": 1200, "height": 750, "camera": {"target": [0.0, -7.8, 9.2], "yaw": 0.0, "pitch": 1.12, "distance": 28.0}, "path": os.path.join(REND_DIR, "v4.5.0_labels_closeup.png")})
    sc.tool("screenshot", {"source": "model", "grid": False, "axes": False, "width": 1200, "height": 800, "camera": {"target": [16.5, 14.0, -2.5], "yaw": 1.35, "pitch": 0.35, "distance": 55.0}, "path": os.path.join(REND_DIR, "v4.5.0_side_windows.png")})

    sc.close()


if __name__ == "__main__":
    main()
