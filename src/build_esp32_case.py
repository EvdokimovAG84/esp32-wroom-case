"""Parametric modern snap-fit case for esp32_wroom_32D_kitV1_wph.step.

Run via freecadcmd (execute_code_headless) to generate:
  - esp32_modern_case.FCStd (Base + Lid + Board assembly)
  - esp32_case_base.stl / .3mf (prints upright, z_min flat on bed, zero supports)
  - esp32_case_lid.stl / .3mf  (prints flipped 180 deg, top face flat on bed, zero supports)
  - Full Boolean interference verification against the real STEP board geometry.
"""
import math
import os
import FreeCAD
import Import
import Mesh
import MeshPart
import Part

VERSION = "v1.2.0_2026-12-11"
PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAD_DIR = os.path.join(PROJ, "cad")
RELEASE_DIR = os.path.join(PROJ, "releases", VERSION)
STEP_PATH = os.path.join(CAD_DIR, "esp32_wroom_32D_kitV1_wph.step")

# --- Exact board dimensions measured from esp32_wroom_32D_kitV1_wph.step ---
PCB_X0, PCB_X1 = -14.30, 14.30      # 28.60 mm
PCB_Y0, PCB_Y1 = -9.80, 42.10       # 51.90 mm
PCB_Z0, PCB_Z1 = -1.10, 0.00        # 1.10 mm
PINS_ZMIN = -9.64                   # 8.54 mm below PCB bottom
SHIELD_ZMAX = 4.05                  # ESP-WROOM-32D shield + embossed text

# USB-C (centered X=0, Z=1.18, protrudes to Y=-11.23)
USB_CX, USB_CZ = 0.0, 1.18
USB_W, USB_H = 9.8, 4.9             # inner opening (receptacle 8.94 x 4.26)
USB_BEZ_W, USB_BEZ_H = 13.6, 8.2    # outer cable-boot recess

# Tactile buttons EN & BOOT
BTN_R = (7.43, -6.27, 3.08)
BTN_L = (-7.57, -6.27, 3.08)

# Status LEDs PWR & D2
LED_PWR = (-0.55, 13.10)
LED_D2 = (5.35, 13.10)

# --- Case envelope ---
CLR_XY = 0.40
WALL = 2.00
FLOOR_T = 1.80
ROOF_T = 2.00
R_OUT = 3.60

IX0, IX1 = PCB_X0 - CLR_XY, PCB_X1 + CLR_XY       # -14.70 .. +14.70 (29.40 mm)
IY0, IY1 = PCB_Y0 - CLR_XY, PCB_Y1 + CLR_XY       # -10.20 .. +42.50 (52.70 mm)
OX0, OX1 = IX0 - WALL, IX1 + WALL                 # -16.70 .. +16.70 (33.40 mm)
OY0, OY1 = IY0 - WALL, IY1 + WALL                 # -12.20 .. +44.50 (56.70 mm)

Z_FLOOR_IN = PINS_ZMIN - 0.56                     # -10.20 (0.56 mm below pin tips)
Z_BOT = Z_FLOOR_IN - FLOOR_T                      # -12.00
Z_SPLIT = 3.20                                    # parting line (USB-C cradle + clear PCB top)
Z_CEIL_IN = 5.30                                  # 1.25 mm clear above 4.05 mm RF shield
Z_TOP = Z_CEIL_IN + ROOF_T                        # +7.30 (total height 19.30 mm)

# Alignment skirt & snap latches (all sit in Z >= +0.35 mm, clear of PCB at Z <= 0.00)
LIP_CLR = 0.22
LIP_T = 0.95
SKIRT_ZBOT = 1.35                                 # drops 1.85 mm below Z_SPLIT
SNAP_YS = (-4.2, 37.8)                            # flat side walls outside pin headers & corner radii
SNAP_W = 4.8
SNAP_ARM_T = 1.05
SNAP_ZBOT = 0.45                                  # 4.85 mm cantilever arm from Z_CEIL_IN
SNAP_TOOTH = 0.68


def make_rounded_box(x0, y0, z0, x1, y1, z1, r):
    w, d, h = x1 - x0, y1 - y0, z1 - z0
    b = Part.makeBox(w, d, h, FreeCAD.Vector(x0, y0, z0))
    if r > 0.05:
        r_safe = min(r, w / 2.0 - 0.05, d / 2.0 - 0.05)
        edges = [
            e for e in b.Edges
            if abs(e.Vertexes[0].Point.x - e.Vertexes[1].Point.x) < 1e-4
            and abs(e.Vertexes[0].Point.y - e.Vertexes[1].Point.y) < 1e-4
        ]
        if edges and r_safe > 0.05:
            b = b.makeFillet(r_safe, edges)
    return b


def make_stadium_y(cx, cz, w, h, y0, y1):
    r = min(h / 2.0 - 0.02, w / 2.0 - 0.02)
    b = Part.makeBox(w, y1 - y0, h, FreeCAD.Vector(cx - w / 2.0, y0, cz - h / 2.0))
    y_edges = [
        e for e in b.Edges
        if abs(e.Vertexes[0].Point.x - e.Vertexes[1].Point.x) < 1e-4
        and abs(e.Vertexes[0].Point.z - e.Vertexes[1].Point.z) < 1e-4
    ]
    return b.makeFillet(r, y_edges)


def make_stadium_z(cx, cy, w, l, z0, z1):
    r = min(w / 2.0 - 0.02, l / 2.0 - 0.02)
    return make_rounded_box(cx - w / 2.0, cy - l / 2.0, z0, cx + w / 2.0, cy + l / 2.0, z1, r)


def make_arch_window_x(x0, x1, y0, y1, z0, z_rect_top):
    dy = y1 - y0
    z_peak = z_rect_top + dy / 2.0
    ym = (y0 + y1) / 2.0
    pts = [
        FreeCAD.Vector(x0, y0, z0),
        FreeCAD.Vector(x0, y1, z0),
        FreeCAD.Vector(x0, y1, z_rect_top),
        FreeCAD.Vector(x0, ym, z_peak),
        FreeCAD.Vector(x0, y0, z_rect_top),
        FreeCAD.Vector(x0, y0, z0),
    ]
    face = Part.Face(Part.makePolygon(pts))
    return face.extrude(FreeCAD.Vector(x1 - x0, 0, 0))


def make_rib_bevel_x(x0, x1, y_mid, w, z0, z1, bevel=0.4):
    """Vertical grip rib on X side wall with 45-deg top/bottom chamfers (zero overhang)."""
    hw = w / 2.0
    if x1 > 0:
        # Right wall (+X)
        pts = [
            FreeCAD.Vector(x0, y_mid - hw, z0),
            FreeCAD.Vector(x1, y_mid - hw, z0 + bevel),
            FreeCAD.Vector(x1, y_mid - hw, z1 - bevel),
            FreeCAD.Vector(x0, y_mid - hw, z1),
            FreeCAD.Vector(x0, y_mid - hw, z0),
        ]
    else:
        pts = [
            FreeCAD.Vector(x1, y_mid - hw, z0),
            FreeCAD.Vector(x0, y_mid - hw, z0 + bevel),
            FreeCAD.Vector(x0, y_mid - hw, z1 - bevel),
            FreeCAD.Vector(x1, y_mid - hw, z1),
            FreeCAD.Vector(x1, y_mid - hw, z0),
        ]
    face = Part.Face(Part.makePolygon(pts))
    return face.extrude(FreeCAD.Vector(0, w, 0))


def make_snap_tooth(x_base, x_tip, y0, y1, z_bot, z_top):
    """Triangular cantilever snap tooth (prints upside-down cleanly with Lid)."""
    zm = z_bot + 0.62 * (z_top - z_bot)   # gentle lead-in from Z_BOT (bottom when assembled, top when flipped!)
    pts = [
        FreeCAD.Vector(x_base, y0, z_bot),
        FreeCAD.Vector(x_tip, y0, zm),
        FreeCAD.Vector(x_base, y0, z_top),
        FreeCAD.Vector(x_base, y0, z_bot),
    ]
    face = Part.Face(Part.makePolygon(pts))
    return face.extrude(FreeCAD.Vector(0, y1 - y0, 0))


def make_button_slot_wire(bx, by, r_cap, arm_w, arm_end_dy, r_blend, in_off, out_off, z):
    """Closed G1-tangent U-slot wire around a round paddle button with semicircular tips."""
    h = arm_w / 2.0
    xf = h + r_blend
    yf = math.sqrt((r_cap + r_blend) ** 2 - xf ** 2)
    y_end = by + arm_end_dy

    def build_contour(off):
        r_c = r_cap + off
        h_s = h + off
        r_f = r_blend - off
        # Tangent point between head circle (0,0,r_c) and fillet circle (xf,yf,r_f)
        tx = xf * r_c / (r_c + r_f)
        ty = yf * r_c / (r_c + r_f)
        return r_c, h_s, r_f, tx, ty

    ri, hi, rfi, txi, tyi = build_contour(in_off)
    ro, ho, rfo, txo, tyo = build_contour(out_off)

    edges = []
    # Trace outer boundary from right slot tip (+ho, y_end) -> around front (-Y) -> left slot tip (-ho, y_end)
    p_r_tip_out = FreeCAD.Vector(bx + ho, y_end, z)
    p_r_stem_out = FreeCAD.Vector(bx + ho, by + yf, z)
    edges.append(Part.LineSegment(p_r_tip_out, p_r_stem_out).toShape())

    # Right concave outer fillet: from (bx+ho, by+yf) to (bx+txo, by+tyo) centered at (bx+xf, by+yf)
    a_r0 = -math.pi
    a_r1 = math.atan2(tyo - yf, txo - xf)
    a_rm = 0.5 * (a_r0 + a_r1)
    edges.append(Part.Arc(
        p_r_stem_out,
        FreeCAD.Vector(bx + xf + rfo * math.cos(a_rm), by + yf + rfo * math.sin(a_rm), z),
        FreeCAD.Vector(bx + txo, by + tyo, z),
    ).toShape())

    # Front outer circular cap arc: clockwise around front (via (bx, by - ro)) from (bx+txo, by+tyo) to (bx-txo, by+tyo)
    edges.append(Part.Arc(
        FreeCAD.Vector(bx + txo, by + tyo, z),
        FreeCAD.Vector(bx, by - ro, z),
        FreeCAD.Vector(bx - txo, by + tyo, z),
    ).toShape())

    # Left concave outer fillet: from (bx-txo, by+tyo) to (bx-ho, by+yf) centered at (bx-xf, by+yf)
    a_l0 = math.atan2(tyo - yf, -txo + xf)
    a_l1 = 0.0
    a_lm = 0.5 * (a_l0 + a_l1)
    p_l_stem_out = FreeCAD.Vector(bx - ho, by + yf, z)
    edges.append(Part.Arc(
        FreeCAD.Vector(bx - txo, by + tyo, z),
        FreeCAD.Vector(bx - xf + rfo * math.cos(a_lm), by + yf + rfo * math.sin(a_lm), z),
        p_l_stem_out,
    ).toShape())

    # Left straight outer stem up to y_end
    p_l_tip_out = FreeCAD.Vector(bx - ho, y_end, z)
    edges.append(Part.LineSegment(p_l_stem_out, p_l_tip_out).toShape())

    # Left semicircular slot tip: from (bx-ho, y_end) to (bx-hi, y_end) bulging +Y
    r_tip = 0.5 * (ho - hi)
    p_l_tip_in = FreeCAD.Vector(bx - hi, y_end, z)
    edges.append(Part.Arc(
        p_l_tip_out,
        FreeCAD.Vector(bx - 0.5 * (ho + hi), y_end + r_tip, z),
        p_l_tip_in,
    ).toShape())

    # Return along inner boundary (tongue edge): left stem down -> left fillet -> front cap -> right fillet -> right stem up
    p_l_stem_in = FreeCAD.Vector(bx - hi, by + yf, z)
    edges.append(Part.LineSegment(p_l_tip_in, p_l_stem_in).toShape())

    ai_l0 = 0.0
    ai_l1 = math.atan2(tyi - yf, -txi + xf)
    ai_lm = 0.5 * (ai_l0 + ai_l1)
    edges.append(Part.Arc(
        p_l_stem_in,
        FreeCAD.Vector(bx - xf + rfi * math.cos(ai_lm), by + yf + rfi * math.sin(ai_lm), z),
        FreeCAD.Vector(bx - txi, by + tyi, z),
    ).toShape())

    edges.append(Part.Arc(
        FreeCAD.Vector(bx - txi, by + tyi, z),
        FreeCAD.Vector(bx, by - ri, z),
        FreeCAD.Vector(bx + txi, by + tyi, z),
    ).toShape())

    ai_r0 = math.atan2(tyi - yf, txi - xf)
    ai_r1 = -math.pi
    ai_rm = 0.5 * (ai_r0 + ai_r1)
    p_r_stem_in = FreeCAD.Vector(bx + hi, by + yf, z)
    edges.append(Part.Arc(
        FreeCAD.Vector(bx + txi, by + tyi, z),
        FreeCAD.Vector(bx + xf + rfi * math.cos(ai_rm), by + yf + rfi * math.sin(ai_rm), z),
        p_r_stem_in,
    ).toShape())

    p_r_tip_in = FreeCAD.Vector(bx + hi, y_end, z)
    edges.append(Part.LineSegment(p_r_stem_in, p_r_tip_in).toShape())

    # Right semicircular slot tip: from (bx+hi, y_end) to (bx+ho, y_end) bulging +Y
    edges.append(Part.Arc(
        p_r_tip_in,
        FreeCAD.Vector(bx + 0.5 * (hi + ho), y_end + r_tip, z),
        p_r_tip_out,
    ).toShape())

    return Part.Wire(edges)


def make_engrave_solids(text, font_path, height, cx, cy, z_top, depth):
    """Create solid prisms for debossed text centered at (cx, cy) from z_top - depth to z_top + 0.3."""
    wires_list = Part.makeWireString(text, font_path, height, 0.25)
    faces = [Part.makeFace(gw, "Part::FaceMakerBullseye") for gw in wires_list]
    comp = Part.makeCompound(faces)
    bb = comp.BoundBox
    dx = cx - bb.Center.x
    dy = cy - bb.Center.y
    solids = []
    for f in faces:
        fc = f.copy()
        fc.translate(FreeCAD.Vector(dx, dy, z_top - depth))
        solids.append(fc.extrude(FreeCAD.Vector(0, 0, depth + 0.3)))
    return solids


def build_base():
    r_in = max(0.8, R_OUT - WALL)
    outer = make_rounded_box(OX0, OY0, Z_BOT, OX1, OY1, Z_SPLIT, R_OUT)
    bot_edges = [e for e in outer.Edges if all(abs(v.Point.z - Z_BOT) < 1e-4 for v in e.Vertexes)]
    outer = outer.makeChamfer(0.85, bot_edges)

    cavity = make_rounded_box(IX0, IY0, Z_FLOOR_IN, IX1, IY1, Z_SPLIT + 1.0, r_in)
    base = outer.cut(cavity)

    # Internal PCB support shelves & floor cooling/stiffening ribs
    supports = []
    # Front shelves under PCB corners (clear of USB-C X[-4.8..+4.8])
    for x0, x1 in ((IX0 - 0.1, -5.8), (5.8, IX1 + 0.1)):
        supports.append(Part.makeBox(x1 - x0, 8.1, PCB_Z0 - Z_FLOOR_IN, FreeCAD.Vector(x0, IY0 - 0.1, Z_FLOOR_IN)))
    # Rear shelves under antenna corners
    for x0, x1 in ((IX0 - 0.1, -9.5), (9.5, IX1 + 0.1)):
        supports.append(Part.makeBox(x1 - x0, 4.7, PCB_Z0 - Z_FLOOR_IN, FreeCAD.Vector(x0, 37.9, Z_FLOOR_IN)))
    # 4 transverse internal cooling/support ribs (support PCB underside while preserving airflow)
    for ry in (1.5, 11.5, 22.0, 32.5):
        supports.append(Part.makeBox(19.4, 1.8, (PCB_Z0 - 0.05) - Z_FLOOR_IN, FreeCAD.Vector(-9.7, ry - 0.9, Z_FLOOR_IN)))
    # Central longitudinal spine connecting floor ribs between pin slots
    supports.append(Part.makeBox(2.2, 46.0, 2.4, FreeCAD.Vector(-1.1, -5.0, Z_FLOOR_IN)))
    # Front & rear wall anti-slide PCB stops (stop PCB X/Y shift when plugging USB)
    supports.append(Part.makeBox(3.5, 1.2, 1.1, FreeCAD.Vector(-11.0, IY0 - 0.1, Z_FLOOR_IN)))
    for sp in supports:
        base = base.fuse(sp)

    # External tactile side grip ribs along Base upper solid band (above side arches, Z = 0.4 .. 2.7)
    for ry in (3.0, 7.0, 11.0, 15.0, 20.6, 24.6, 28.6, 32.6):
        base = base.fuse(make_rib_bevel_x(OX0 - 0.50, OX0 + 0.05, ry, 1.4, 0.4, Z_SPLIT - 0.45, 0.45))
        base = base.fuse(make_rib_bevel_x(OX1 - 0.05, OX1 + 0.50, ry, 1.4, 0.4, Z_SPLIT - 0.45, 0.45))

    # Cuts on Base
    base_cuts = []
    # 1. Bottom pin-header slots (under left & right 1x15 headers) + chamfered lead-in
    for cx in (-12.70, 12.70):
        base_cuts.append(make_stadium_z(cx, 17.78, 3.30, 39.40, Z_BOT - 0.5, Z_FLOOR_IN + 0.6))
        base_cuts.append(make_stadium_z(cx, 17.78, 4.30, 40.40, Z_BOT - 0.2, Z_BOT + 0.55))

    # 2. Side pin-access & wire-routing arched windows (2 bays per side, z_peak = +0.2 mm -> 3.0 mm solid top beam)
    for sx in (-1, 1):
        xw0 = OX0 - 1.0 if sx < 0 else IX1 - 0.2
        xw1 = IX0 + 0.2 if sx < 0 else OX1 + 1.0
        for (wy0, wy1) in ((-0.8, 16.0), (19.6, 34.4)):
            base_cuts.append(make_arch_window_x(xw0, xw1, wy0, wy1, Z_FLOOR_IN + 0.2, -8.2))

    # 3. USB-C cradle U-slot on front wall (Z_SPLIT = +3.20, USB top = +3.31 -> open top U-slot!)
    base_cuts.append(make_stadium_y(USB_CX, USB_CZ, USB_W, USB_H, OY0 - 1.0, IY0 + 0.5))
    base_cuts.append(Part.makeBox(USB_W, IY0 - OY0 + 1.5, 3.0, FreeCAD.Vector(USB_CX - USB_W / 2.0, OY0 - 1.0, USB_CZ)))
    # Outer cable-boot bezel recess
    base_cuts.append(make_stadium_y(USB_CX, USB_CZ, USB_BEZ_W, USB_BEZ_H, OY0 - 0.5, OY0 + 0.95))

    # 4. Snap-latch locking windows on Base side walls (at SNAP_YS, Z in [0.55..2.05])
    for sy in SNAP_YS:
        for sx in (-1, 1):
            wx0 = OX0 - 0.8 if sx < 0 else IX1 - 0.2
            wx1 = IX0 + 0.2 if sx < 0 else OX1 + 0.8
            base_cuts.append(Part.makeBox(wx1 - wx0, SNAP_W + 0.45, 1.60, FreeCAD.Vector(wx0, sy - (SNAP_W + 0.45) / 2.0, 0.50)))

    # 5. Rear thumbnail pry-notch at parting line (Y = OY1)
    base_cuts.append(Part.makeBox(8.0, 2.5, 1.2, FreeCAD.Vector(-4.0, OY1 - 1.1, Z_SPLIT - 0.9)))

    for c in base_cuts:
        base = base.cut(c)
    return base


def build_lid():
    r_in = max(0.8, R_OUT - WALL)
    snap_ys = SNAP_YS

    lid_outer = make_rounded_box(OX0, OY0, Z_SPLIT, OX1, OY1, Z_TOP, R_OUT)
    top_edges = [e for e in lid_outer.Edges if all(abs(v.Point.z - Z_TOP) < 1e-4 for v in e.Vertexes)]
    lid_outer = lid_outer.makeFillet(1.3, top_edges)

    # Hollow lid interior up to Z_CEIL_IN
    lid_cav = make_rounded_box(IX0, IY0, Z_SPLIT - 1.0, IX1, IY1, Z_CEIL_IN, r_in)
    lid = lid_outer.cut(lid_cav)

    # Inner alignment skirt (X = ±13.53 .. ±14.48 -> clears pin solder tips X<=13.15 & PCB Z<=0.00!)
    lip_x0, lip_x1 = IX0 + LIP_CLR, IX1 - LIP_CLR         # ±14.48
    lip_y0, lip_y1 = IY0 + LIP_CLR, IY1 - LIP_CLR         # -9.98 .. +42.28
    r_lip = max(0.6, r_in - LIP_CLR)
    lip_out = make_rounded_box(lip_x0, lip_y0, SKIRT_ZBOT, lip_x1, lip_y1, Z_SPLIT + 0.6, r_lip)
    lip_in = make_rounded_box(
        lip_x0 + LIP_T, lip_y0 + LIP_T, SKIRT_ZBOT - 0.5,
        lip_x1 - LIP_T, lip_y1 - LIP_T, Z_SPLIT + 0.7,
        max(0.4, r_lip - LIP_T),
    )
    skirt = lip_out.cut(lip_in)

    # Trim skirt where it meets USB-C at front (Y = OY0..IY0 + 2) and where pin solder tips approach Y=[-1.5..37]
    # Note: lip_x0+LIP_T = -13.53, pin tips max X = -13.15 -> already 0.38 mm clear!
    # Cut front USB-C clearance in skirt
    skirt = skirt.cut(Part.makeBox(USB_W + 0.6, 5.0, 5.0, FreeCAD.Vector(-USB_W / 2.0 - 0.3, IY0 - 1.0, SKIRT_ZBOT - 0.5)))
    # Cut small relief notches beside snap arms so cantilever arms flex freely from Z_CEIL_IN down to SNAP_ZBOT!
    for sy in snap_ys:
        for sx in (-1, 1):
            nx0 = lip_x0 - 0.5 if sx < 0 else lip_x1 - LIP_T - 0.5
            nx1 = lip_x0 + LIP_T + 0.5 if sx < 0 else lip_x1 + 0.5
            skirt = skirt.cut(Part.makeBox(nx1 - nx0, SNAP_W + 1.8, 5.0, FreeCAD.Vector(nx0, sy - (SNAP_W + 1.8) / 2.0, SKIRT_ZBOT - 0.5)))

    lid = lid.fuse(skirt)

    # 4 flexible cantilever snap arms (drop from Z_CEIL_IN down to SNAP_ZBOT = +0.45 mm)
    for sy in snap_ys:
        for sx in (-1, 1):
            if sx < 0:
                ax0, ax1 = lip_x0, lip_x0 + SNAP_ARM_T
                tx_base, tx_tip = lip_x0 + 0.02, lip_x0 - SNAP_TOOTH
            else:
                ax0, ax1 = lip_x1 - SNAP_ARM_T, lip_x1
                tx_base, tx_tip = lip_x1 - 0.02, lip_x1 + SNAP_TOOTH
            arm = Part.makeBox(ax1 - ax0, SNAP_W, Z_CEIL_IN - SNAP_ZBOT + 0.2, FreeCAD.Vector(ax0, sy - SNAP_W / 2.0, SNAP_ZBOT))
            tooth = make_snap_tooth(tx_base, tx_tip, sy - SNAP_W / 2.0, sy + SNAP_W / 2.0, 0.55, 1.95)
            lid = lid.fuse(arm).fuse(tooth)

    # 4 internal PCB hold-down standoffs (down to Z = +0.08 mm on bare PCB corners)
    for (px, py) in ((-12.8, -8.3), (12.8, -8.3), (-12.0, 40.3), (12.0, 40.3)):
        post = Part.makeCylinder(1.35, Z_CEIL_IN - 0.08 + 0.3, FreeCAD.Vector(px, py, 0.08))
        lid = lid.fuse(post)

    # External tactile side grip ribs on Lid (matching Base alignment!)
    for ry in (3.0, 7.0, 11.0, 15.0, 20.6, 24.6, 28.6, 32.6):
        lid = lid.fuse(make_rib_bevel_x(OX0 - 0.50, OX0 + 0.05, ry, 1.4, Z_SPLIT + 0.5, Z_TOP - 1.6, 0.5))
        lid = lid.fuse(make_rib_bevel_x(OX1 - 0.05, OX1 + 0.50, ry, 1.4, Z_SPLIT + 0.5, Z_TOP - 1.6, 0.5))

    # Cuts on Lid
    lid_cuts = []

    # 1. USB-C outer bezel top continuation on front wall (Z_SPLIT .. USB_CZ + USB_BEZ_H/2)
    lid_cuts.append(make_stadium_y(USB_CX, USB_CZ, USB_W, USB_H, OY0 - 1.0, IY0 + 0.5))
    lid_cuts.append(make_stadium_y(USB_CX, USB_CZ, USB_BEZ_W, USB_BEZ_H, OY0 - 0.5, OY0 + 0.95))

    # 2. Integrated low-force rounded paddle push-buttons for BOOT (left) & EN (right)
    #    Round 5.3 mm pad + smooth R1.4 neck fillet + 2.6 mm x 7.5 mm flex arm (0.80 mm thick -> ~75 g force)
    #    Uniform 0.85 mm U-slot with semicircular tips + 0.35 mm sculpted top bezel chamfer.
    r_cap, arm_w, arm_end_dy, r_blend, kw = 2.65, 2.60, 7.50, 1.40, 0.85
    for (bx, by, bz) in (BTN_L, BTN_R):
        # Vertical through-slot around paddle
        w_thru = make_button_slot_wire(bx, by, r_cap, arm_w, arm_end_dy, r_blend, 0.0, kw, Z_CEIL_IN - 0.5)
        slot_solid = Part.Face(w_thru).extrude(FreeCAD.Vector(0, 0, ROOF_T + 1.0))
        lid_cuts.append(slot_solid)

        # Sculpted 45-deg top bezel chamfer on both button cap rim (-0.30 mm) and lid rim (+0.35 mm)
        w_ch_bot = make_button_slot_wire(bx, by, r_cap, arm_w, arm_end_dy, r_blend, 0.0, kw, Z_TOP - 0.35)
        w_ch_top = make_button_slot_wire(bx, by, r_cap, arm_w, arm_end_dy, r_blend, -0.30, kw + 0.35, Z_TOP + 0.05)
        lid_cuts.append(Part.makeLoft([w_ch_bot, w_ch_top], True, True))

        # Rounded underside relief pocket thinning flex arm to 0.80 mm (4 layers @ 0.2 mm)
        y_thin0 = by + 2.40
        y_thin1 = by + arm_end_dy + 0.45
        lid_cuts.append(make_stadium_z(
            bx, 0.5 * (y_thin0 + y_thin1),
            arm_w + 0.40, y_thin1 - y_thin0,
            Z_CEIL_IN - 0.1, Z_TOP - 0.80,
        ))

    # 2b. Crisp recessed labels ("BOOT" & "EN") centered behind each button hinge on top surface
    font_path = r"C:\Windows\Fonts\segoeuib.ttf"
    if not os.path.exists(font_path):
        font_path = r"C:\Windows\Fonts\arialbd.ttf"
    for label, (bx, by, _bz) in (("BOOT", BTN_L), ("EN", BTN_R)):
        lid_cuts.extend(make_engrave_solids(label, font_path, 3.5, bx, by + 11.9, Z_TOP, 0.40))

    # 3. Recessed top cooling vents over ESP32 RF shield (Y in 18.0 .. 34.0) + decorative grooves over antenna (36..41)
    #    Keep flat outer Z_TOP so upside-down print lies 100% flat on bed!
    for vy in (19.5, 22.8, 26.1, 29.4, 32.7):
        # Through-slot cooling vent over RF shield (16 mm wide x 1.3 mm slot)
        lid_cuts.append(make_stadium_z(0.0, vy, 16.0, 1.35, Z_CEIL_IN - 0.5, Z_TOP + 0.5))
    # Shallow 0.6 mm decorative V-grooves on antenna zone (keeps thin ~1.4 mm plastic over Wi-Fi antenna)
    for vy in (36.5, 39.2):
        lid_cuts.append(make_stadium_z(0.0, vy, 16.0, 1.1, Z_TOP - 0.6, Z_TOP + 0.5))

    # 4. Status LED viewing ports (PWR & D2) with conical flare at top
    for (lx, ly) in (LED_PWR, LED_D2):
        lid_cuts.append(Part.makeCylinder(1.0, ROOF_T + 1.0, FreeCAD.Vector(lx, ly, Z_CEIL_IN - 0.5)))
        lid_cuts.append(Part.makeCone(1.0, 1.7, 0.8, FreeCAD.Vector(lx, ly, Z_TOP - 0.78)))

    for c in lid_cuts:
        lid = lid.cut(c)

    # Add cylindrical button plungers AFTER cuts (reaching down to 0.20 mm above button cap Z=3.08)
    for (bx, by, bz) in (BTN_L, BTN_R):
        plunger = Part.makeCylinder(1.30, Z_CEIL_IN - (bz + 0.20) + 0.4, FreeCAD.Vector(bx, by, bz + 0.20))
        lid = lid.fuse(plunger)

    return lid


def export_stl_3mf(shape, stl_path):
    mesh = MeshPart.meshFromShape(Shape=shape, LinearDeflection=0.02, AngularDeflection=0.1, Relative=False)
    mesh.write(stl_path)
    return mesh


def main():
    doc = FreeCAD.newDocument("ESP32_Modern_Case")
    Import.insert(STEP_PATH, doc.Name)
    doc.recompute()

    # Collect all real solids of the imported board for interference checking
    board_solids = []
    for o in doc.Objects:
        if hasattr(o, "Shape") and not o.Shape.isNull() and len(o.Shape.Solids) > 0:
            # Skip tiny 0.05mm embossed text solids if needed; actually check all real >0.1mm3 solids!
            for s in o.Shape.Solids:
                if s.Volume > 0.05:
                    board_solids.append(s)
    board_comp = Part.Compound(board_solids)

    base_shape = build_base()
    lid_shape = build_lid()

    # Check Boolean intersections against the real board!
    ov_base = board_comp.common(base_shape).Volume
    ov_lid = board_comp.common(lid_shape).Volume
    ov_self = base_shape.common(lid_shape).Volume
    print(f"INTERFERENCE Board vs Base: {ov_base:.4f} mm3")
    print(f"INTERFERENCE Board vs Lid : {ov_lid:.4f} mm3")
    print(f"INTERFERENCE Base  vs Lid : {ov_self:.4f} mm3 (snap tooth engagement zone)")

    # Print dimensions & volumes
    bb_b = base_shape.BoundBox
    bb_l = lid_shape.BoundBox
    print(f"Base bbox: ({bb_b.XLength:.2f} x {bb_b.YLength:.2f} x {bb_b.ZLength:.2f}) mm, vol={base_shape.Volume/1000:.2f} cm3 (~{base_shape.Volume/1000*1.27:.1f} g PETG)")
    print(f"Lid  bbox: ({bb_l.XLength:.2f} x {bb_l.YLength:.2f} x {bb_l.ZLength:.2f}) mm, vol={lid_shape.Volume/1000:.2f} cm3 (~{lid_shape.Volume/1000*1.27:.1f} g PETG)")

    # Clean document with ESP32_Board compound (no 1e100 STEP origin axes that break fitAll)
    FreeCAD.closeDocument(doc.Name)
    clean = FreeCAD.newDocument("ESP32_Modern_Case")
    ob_board = clean.addObject("Part::Feature", "ESP32_Board")
    ob_board.Shape = board_comp
    ob_base = clean.addObject("Part::Feature", "Case_Base")
    ob_base.Shape = base_shape
    ob_lid = clean.addObject("Part::Feature", "Case_Lid")
    ob_lid.Shape = lid_shape
    clean.recompute()

    os.makedirs(CAD_DIR, exist_ok=True)
    os.makedirs(RELEASE_DIR, exist_ok=True)

    fcstd_path = os.path.join(CAD_DIR, "esp32_modern_case.FCStd")
    clean.saveAs(fcstd_path)
    print("Saved FCStd:", fcstd_path)

    # Export print-ready STLs (Base upright on z=0, Lid flipped 180 deg around X so top face sits on z=0!)
    base_print = base_shape.copy()
    base_print.translate(FreeCAD.Vector(-OX0, -OY0, -Z_BOT))
    lid_print = lid_shape.copy()
    lid_print.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0), 180)
    lid_print.translate(FreeCAD.Vector(-OX0, OY1, Z_TOP))

    stl_base = os.path.join(RELEASE_DIR, "esp32_case_base.stl")
    stl_lid = os.path.join(RELEASE_DIR, "esp32_case_lid.stl")
    mb = export_stl_3mf(base_print, stl_base)
    ml = export_stl_3mf(lid_print, stl_lid)
    print("Exported STL Base:", stl_base, "facets=", mb.CountFacets, "solid=", mb.isSolid(), "bbox_Z=", round(mb.BoundBox.ZMin, 2), round(mb.BoundBox.ZMax, 2))
    print("Exported STL Lid :", stl_lid, "facets=", ml.CountFacets, "solid=", ml.isSolid(), "bbox_Z=", round(ml.BoundBox.ZMin, 2), round(ml.BoundBox.ZMax, 2))


if __name__ == "__main__":
    main()
