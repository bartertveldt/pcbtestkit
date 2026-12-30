"""Generates definitions/files/filling-line-01.step: a simplified CAD assembly of the example filling line.

Needs CadQuery (pip install cadquery). Only for regenerating the example; the platform itself does not use it.
Most parts are named after the machine's components, as they often are in a real CAD system, so the viewer matches them itself.
"""
import sys
from cadquery import Assembly, Color, Location, Vector, Workplane

STEEL, FRAME, DARK, BLUE, GREEN, ORANGE, WHITE, GLASS = (Color(*c) for c in (
    (.72, .75, .78), (.42, .46, .5), (.2, .22, .25), (.16, .36, .62), (.25, .5, .38), (.85, .5, .15), (.9, .91, .92), (.55, .75, .7)))
line = Assembly(name="Filling Line 1")


def box(x, y, z):
    return Workplane("XY").box(x, y, z, centered=(True, True, False)).edges("|Z").fillet(min(x, y) * .08)


def cylinder(r, h):
    return Workplane("XY").circle(r).extrude(h)


def add(name, parts, to=line):
    group = Assembly(name=name)
    for n, (shape, at, color) in enumerate(parts, 1):
        group.add(shape, name=f"{name} body {n}", loc=Location(Vector(*at)), color=color)
    to.add(group, name=name)


# Frame and conveyor: 3 m long, running along X.
frame = [(box(3000, 420, 60), (0, 0, 760), FRAME)]
frame += [(box(80, 80, 760), (x, y, 0), FRAME) for x in (-1400, -470, 470, 1400) for y in (-160, 160)]
frame += [(box(3000, 200, 30), (0, 0, 820), DARK), (box(3000, 12, 60), (0, 130, 850), STEEL), (box(3000, 12, 60), (0, -130, 850), STEEL)]
add("Frame and conveyor belt", frame)
bottle = cylinder(32, 150).faces(">Z").edges().fillet(20).faces(">Z").workplane().circle(12).extrude(45)
add("Bottles", [(bottle, (x, 0, 850), GLASS) for x in range(-1350, 1351, 150)])
add("Conveyor drive", [(cylinder(75, 230).rotate((0, 0, 0), (1, 0, 0), 90), (1400, -190, 800), BLUE), (box(130, 90, 130), (1400, -300, 875), BLUE)])
# Filler: rotor on a column, drive below, encoder on top.
add("Filler column", [(cylinder(90, 1250), (-300, 480, 0), FRAME), (cylinder(330, 40), (-300, 480, 1250), STEEL)])
add("Filler rotor drive", [(box(260, 220, 340), (-300, 720, 300), BLUE), (cylinder(60, 120), (-300, 720, 640), DARK)])
add("Rotor encoder", [(cylinder(48, 70), (-300, 480, 1290), DARK), (cylinder(14, 40), (-300, 480, 1360), STEEL)])
nozzles = [(cylinder(16, 170), (-450 + i * 100, 170, 1090), STEEL) for i in range(4)]
add("Filling valve block", [(box(440, 130, 110), (-300, 170, 1250), GREEN)] + nozzles)
add("Manifold pressure sensor", [(cylinder(26, 95), (-170, 170, 1360), ORANGE)])
add("Product temperature sensor", [(cylinder(22, 130), (-430, 170, 1360), ORANGE)])
# Capping station.
add("Capper column", [(box(140, 140, 1500), (700, 330, 0), FRAME), (box(120, 420, 90), (700, 150, 1500), FRAME)])
add("Capping actuator", [(cylinder(60, 330), (700, 0, 1170), GREEN), (cylinder(24, 90), (700, 0, 1080), STEEL)])
# Control cabinet with the electronics on its mounting plate.
add("Control cabinet", [(box(700, 30, 1500), (-1250, 900, 150), WHITE), (box(700, 300, 60), (-1250, 760, 90), WHITE), (box(700, 300, 40), (-1250, 760, 1650), WHITE)])
add("Main controller", [(box(220, 130, 260), (-1420, 810, 1250), DARK)])
add("Fieldbus gateway", [(box(90, 110, 200), (-1220, 820, 1250), BLUE)])
# The PLC and the safety relay carry names from the CAD library, so an engineer links them by hand.
add("LX1500_rackmount_asm", [(box(300, 120, 200), (-1380, 815, 850), STEEL)])
add("SR3_DIN_22.5mm", [(box(70, 110, 180), (-1080, 820, 850), ORANGE)])
line.export(sys.argv[1] if len(sys.argv) > 1 else "definitions/files/filling-line-01.step")
