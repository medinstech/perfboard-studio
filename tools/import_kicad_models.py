"""Turn KiCad's STEP models of through-hole packages into meshes this application draws.

WHY THIS EXISTS. PLAN.md D6 chose parametric generation for the 3D bodies, and the reasons
were good ones: zero assets, a body that cannot disagree with its own footprint, and no
share-alike licence inherited into an Apache-2.0 project. Two of the three still hold. The
third did not survive contact with the result: a potentiometer generated from a diameter
and a height is a disc with a peg on it, and no amount of shading makes that a
potentiometer. KiCad's library has the real ones, drawn by people who had the part in
front of them.

WHAT IS AND IS NOT TAKEN. Only the part of the model ABOVE the board, and only its shape:

  * **Leads are cut off at the board surface** and this application draws its own below it,
    because it already knows the board's thickness, where the copper is and how far past it
    a trimmed lead stands (``_through_hole_pieces``). A model's leads are drawn for a 1.6 mm
    board with untrimmed legs and would hang nine millimetres out of the solder side.
  * **Materials are not taken.** A KiCad model carries a colour per face; this keeps the
    colour and assigns one of ``view3d``'s own materials, because "what is this made of" is
    a question this application answers in one table for the 2D view, the 3D view and the
    guide's step images together.
  * **Position is not taken, because it is already right.** A KiCad through-hole model's
    origin is pin 1 and its axes run the way this application's world does -- x with the
    column, y against the row. That is not luck: both follow the footprint, and this
    project's own convention is written down as "the anchor is pin 1, at grid offset
    (0, 0)".

RUN IT WITH KiCad INSTALLED. It needs ``cadquery-ocp`` for the STEP reader -- 7.9.x:
8.0 dropped ``TDF_LabelSequence`` from the bindings, and the colour walk below needs it --
and a KiCad installation to read from; neither is a dependency of the application, and neither is
needed to run it -- the meshes are written into the source tree and shipped. A footprint
with no entry in ``MODELS`` below keeps the generated body, which is still the fallback for
every part and the whole answer for a generated id -- but for a resistor or a diode stood on
end, which is ONLY a generated id: the ids that are exactly one of KiCad's ``_Vertical``
packages have its model (``STANDING_MODELS``).

    python tools/import_kicad_models.py            # find KiCad, write src/.../ui/models/
    python tools/import_kicad_models.py --kicad "C:/Program Files/KiCad/9.0"

THE LICENCE. KiCad's libraries are CC-BY-SA 4.0 with an exception for designs made with
them. The meshes written here are derived from that library, so they carry their own
LICENSE and NOTICE beside them and are the only part of this repository that is not
Apache-2.0. Nothing else in the tree is affected: they are data, read at run time.
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "src" / "perfboard_studio" / "ui" / "models"
# This tree's engine, not whichever one is installed: the standing parts' ids are the
# importer's (``_standing``), and a checkout's converter must ask its own importer.
sys.path.insert(0, str(ROOT / "src"))

#: How finely a curve is broken into flat pieces, in millimetres, and how far a facet may
#: turn. A 5 mm LED dome at 0.04 mm is smooth at every zoom this view reaches, and the
#: whole library comes to about a megabyte -- the models are small because the parts are.
DEFLECTION = 0.04
ANGULAR = 0.3

#: Everything below this is cut away and drawn by the application instead. Slightly under
#: the board surface rather than exactly on it, so a lead and the body it belongs to
#: overlap rather than meeting at a seam the renderer has to decide about.
CUT_Z = -0.05


@dataclass(frozen=True)
class Model:
    """One of our footprints, and the KiCad model that is the same physical package."""

    footprint: str
    library: str
    step: str
    #: Turn about z, in degrees, applied before anything else. KiCad draws a few packages
    #: along the other axis from the way our footprint numbers its pins.
    rotate: float = 0.0
    #: Move, in millimetres, after the turn. For a package whose model origin is its centre
    #: rather than its first pin.
    offset: tuple[float, float] = (0.0, 0.0)
    #: Colours whose material this package disagrees with. KiCad paints an LED's lens and a
    #: film capacitor's case the same dark red, and they are not the same stuff.
    materials: tuple[tuple[str, str], ...] = ()
    #: Keep only ``x0 <= x < x1`` of the model, in its own frame and before ``offset`` moves
    #: it -- one WAY of a terminal block rather than the whole block. See ``clip_x``.
    clip: tuple[float, float] | None = None
    #: Bend the model's bare leads onto our holes, as whoever fits the part bends its legs
    #: to the grid. For a package made on a pitch the grid does not have. See ``splay_leads``.
    splay: bool = False
    #: How far a facet may turn, in radians, where it is not ``ANGULAR``. See
    #: ``STANDING_ANGULAR``.
    angular: float | None = None
    #: The colour of the piece that IS the body, for a model whose biggest non-metal piece is
    #: something else: a 7-segment display's segments are more triangles than its case.
    body: str | None = None
    #: KiCad's straight pin header (``Connector_PinHeader_2.54mm``, e.g.
    #: ``PinHeader_1x16_P2.54mm_Vertical``) for a module whose model leaves out the header it
    #: stands on, merged in with its pin 1 on ours and its pins along our columns. Winstar's
    #: WC1602A is the display alone, 4.4 mm up, and a character LCD is soldered in on one.
    header: str | None = None
    #: Colours swapped after the materials are read, for a part whose model was painted in
    #: another variant than the one this application names: ``(KiCad's, ours)``.
    colours: tuple[tuple[str, str], ...] = ()
    #: The height the package stands, where it is another part in the same case at another
    #: height than KiCad modelled: everything above the board scaled in z until its top is
    #: this. The 8.5 mm passive buzzer is the 9.5 mm active one's 12 mm can, shorter.
    height: float | None = None
    #: The size a part's CASE is drawn at, where KiCad has no model of it and does have one of
    #: its smaller sibling: everything but the metal scaled about the body's own centre until
    #: the body is ``(along x, along y, up z)``, then moved ``case_shift`` -- the leads left in
    #: their holes. The DHT22 is the DHT11's grilled case at Aosong's 15.1 x 7.7 x 25.1 mm.
    case_size: tuple[float, float, float] | None = None
    case_shift: tuple[float, float] = (0.0, 0.0)
    #: Whether the model's own bare legs are kept. A part whose legs are hidden under its
    #: body -- a relay standing on its base, an LED seated on the board -- and land beside our
    #: holes (the relay's blades are off the grid, the RGB LED's legs 1.27 mm apart) is drawn
    #: without them: what shows is the body, and the leads through the board are ours, at the
    #: pads the footprint has always had.
    leads: bool = True
    #: How far the model is lowered onto the board, for a package KiCad stands up on its legs
    #: where our footprint seats it: KiCad's RGB LED is 3 mm up, our footprint's 8.6 mm is the
    #: LED sitting down.
    sink: float = 0.0
    #: Where the case begins, for a model whose case and legs are one uncoloured piece: what
    #: is above is the case, in moulding compound's black, and what is below stays metal.
    case_from: float | None = None


@dataclass(frozen=True)
class Turned:
    """A footprint drawn as another one's model turned in its own frame: the same files,
    written into the index as ``like`` with the turn and the shift, never copied.
    ``partmodels`` places the meshes; see ``STANDING_TURNED``."""

    footprint: str
    like: str
    rotate: float
    offset: tuple[float, float]


#: The angular limit for the standing axial parts, chosen by size and by looking: see
#: ``STANDING_MODELS``.
STANDING_ANGULAR = 0.5


def _standing(library: str, step: str) -> Model:
    """A KiCad ``_Vertical`` axial package, under the id the IMPORTER gives it: the mesh
    index and ``parsers.kicad_parts`` cannot disagree about which part a model is, because
    the one is read off the other (``tests/test_axial_upright_meshes.py`` holds them)."""
    from perfboard_studio.parsers.kicad_parts import kicad_footprint_ids

    ids, note = kicad_footprint_ids(f"{library}:{step}")
    if not ids:
        raise SystemExit(f"{step}: the importer maps it to nothing ({note})")
    return Model(ids[0], library, step, angular=STANDING_ANGULAR)


#: WHICH KiCad PACKAGE IS THE SAME PART. Chosen by PITCH first and outline second: a model
#: whose leads are 5 mm apart dropped onto a footprint whose holes are 2.54 mm apart is a
#: part standing on nothing, and it is the mistake that looks like a rendering bug.
#:
#: It was made anyway, four times, because nothing measured it: the TO-92 was KiCad's
#: 1.27 mm ``TO-92_Inline`` on a footprint whose legs are 2.54 mm apart (its middle leg
#: stood between two holes), the 3-hole disc capacitor stood 1.3 mm beside both its holes,
#: the tactile switch's legs missed by up to 2 mm and the relay's model had another pinout
#: altogether. ``tests/test_model_leads.py`` now measures every lead against the hole it
#: goes in. Where KiCad has the part with its legs already bent to the grid, that model is
#: used (``TO-92_Inline_Wide``); where it has only the part as made, the legs are bent here
#: (``splay``); and a part whose model has another pinout has no model. The relay is that
#: last case: ``relay-spdt`` is an on-grid approximation (coil pins in one column, NO/COM/NC
#: in another) that neither KiCad's Songle/Sanyou SRD nor its CUI SR5 is, so it keeps the
#: generated box, which is its own footprint's size.
MODELS: tuple[Model, ...] = (
    # -- ICs ---------------------------------------------------------------
    Model("dip-4", "Package_DIP", "DIP-4_W7.62mm"),
    Model("dip-8", "Package_DIP", "DIP-8_W7.62mm"),
    Model("dip-14", "Package_DIP", "DIP-14_W7.62mm"),
    Model("dip-16", "Package_DIP", "DIP-16_W7.62mm"),
    Model("dip-18", "Package_DIP", "DIP-18_W7.62mm"),
    Model("dip-20", "Package_DIP", "DIP-20_W7.62mm"),
    Model("dip-24", "Package_DIP", "DIP-24_W7.62mm"),
    Model("dip-28", "Package_DIP", "DIP-28_W7.62mm"),
    Model("dip-40-wide", "Package_DIP", "DIP-40_W15.24mm"),
    # -- discretes ---------------------------------------------------------
    Model("r-axial-3", "Resistor_THT", "R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal"),
    Model("r-axial-4", "Resistor_THT", "R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal"),
    # KiCad has no 6.3 mm body at 12.70 mm, and r-axial-5 IS a 6.3 mm body (a 0207, as r-axial-3
    # and -4 are). It used to take the 9 mm DIN0309 at its own pitch -- "the pitch comes first"
    # -- and so drew a part 2.7 mm longer than the body DRC measures, which is the one thing a
    # model may not do (a model is named only when it IS the package). So it takes the 0207
    # made for 10.16 mm, centred, and its legs bent out to our holes as a builder bends them,
    # exactly as the radial cans below are. r-axial-6 IS a 9 mm body, and was given the 6.3 mm
    # one while the 9 mm model at its own pitch sat in the library: the two looked swapped.
    Model("r-axial-5", "Resistor_THT", "R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal",
          offset=(1.27, 0.0), splay=True),
    Model("r-axial-6", "Resistor_THT", "R_Axial_DIN0309_L9.0mm_D3.2mm_P15.24mm_Horizontal"),
    Model("d-do35", "Diode_THT", "D_DO-35_SOD27_P7.62mm_Horizontal"),
    Model("d-do41", "Diode_THT", "D_DO-41_SOD81_P10.16mm_Horizontal"),
    # The 3 A rectifiers, twice as thick as the 1 A ones.
    Model("axial-5h-9.5x5.3-pol", "Diode_THT", "D_DO-201AD_P12.70mm_Horizontal", height=5.3),
    # -- capacitors --------------------------------------------------------
    # A radial can is made with its leads 2.5 or 5 mm apart and goes in holes two or three
    # apart, so the legs are bent out under it -- as they are on the board.
    Model("c-elec-d5-p2", "Capacitor_THT", "CP_Radial_D5.0mm_P2.50mm", offset=(1.29, 0.0),
          splay=True),
    Model("c-elec-d6.3-p2", "Capacitor_THT", "CP_Radial_D6.3mm_P2.50mm", offset=(1.29, 0.0),
          splay=True),
    Model("c-elec-d8-p3", "Capacitor_THT", "CP_Radial_D8.0mm_P5.00mm", offset=(1.31, 0.0),
          splay=True),
    Model("c-elec-d10-p3", "Capacitor_THT", "CP_Radial_D10.0mm_P5.00mm", offset=(1.31, 0.0),
          splay=True),
    Model("c-disc-p2", "Capacitor_THT", "C_Disc_D5.0mm_W2.5mm_P5.00mm"),
    # KiCad's 7.5 mm disc on a 7.5 mm pitch is the 5 mm thick one; ours is 2.5 mm thick.
    Model("c-disc-p3", "Capacitor_THT", "C_Disc_D7.5mm_W2.5mm_P5.00mm", offset=(1.31, 0.0),
          splay=True),
    Model("c-film-p2", "Capacitor_THT", "C_Rect_L7.0mm_W2.5mm_P5.00mm"),
    Model("c-film-p3", "Capacitor_THT", "C_Rect_L10.0mm_W2.5mm_P7.50mm_MKS4"),
    # -- everything with its own shape ------------------------------------
    # The WIDE one: legs bent out to 2.54 mm, which is what our footprint is. The inline
    # model is the part as made, legs 1.27 mm apart.
    Model("to92", "Package_TO_SOT_THT", "TO-92_Inline_Wide"),
    Model("to220", "Package_TO_SOT_THT", "TO-220-3_Vertical"),
    # A TO-126 has its legs 2.28 mm apart: a quarter of a millimetre off our holes at each end,
    # which is nothing beside the hole, and bending them would have stretched the case.
    Model("box-3x1-p1-r1-8x3.25x14-o0x-0.38", "Package_TO_SOT_THT", "TO-126-3_Vertical",
          offset=(0.26, 0.0), case_from=2.9),
    # TURNED END FOR END. KiCad's pin 1 is the CATHODE, and the flange's flat is on it; ours
    # is the anode (footprints.led_footprint), so drawn as it comes the flat -- the one
    # thing that says which way round an LED goes -- stood on the anode. Half a turn about z
    # puts the model's pin 2 at our pin 1, and the offset puts it back on the grid.
    Model("led-3mm", "LED_THT", "LED_D3.0mm", rotate=180.0, offset=(2.54, 0.0),
          materials=(("#720301", "lens"),)),
    Model("led-5mm", "LED_THT", "LED_D5.0mm", rotate=180.0, offset=(2.54, 0.0),
          materials=(("#720301", "lens"),)),
    Model("led-10mm", "LED_THT", "LED_D10.0mm", rotate=180.0, offset=(2.54, 0.0),
          materials=(("#720301", "lens"),)),
    Model("xtal-hc49", "Crystal", "Crystal_HC49-U_Vertical",
          materials=(("#2a2a2a", "steel"),)),
    # Legs 6.5 x 4.5 mm on a 5.08 x 2.54 mm footprint: the case is centred on the four holes,
    # as the footprint's courtyard is, and the legs bent in to them.
    Model("sw-tactile", "Button_Switch_THT", "SW_PUSH_6mm", offset=(-0.61, 0.98), splay=True),
    # The same buttons on the holes they go in (3 x 2 and 5 x 2), numbered as KiCad numbers
    # them and centred. The 6 mm one's legs are splayed the half millimetre out to the holes;
    # the 12 mm one's (12.5 x 5.0 mm) are a tenth off and go in as they are. KiCad has no
    # model of its plain 12 mm footprint; the Wuerth one is that button.
    Model("sw-tactile-6x6", "Button_Switch_THT", "SW_PUSH_6mm", offset=(0.56, -0.29),
          splay=True),
    Model("sw-tactile-12x12", "Button_Switch_THT", "SW_PUSH-12mm_Wuerth-430476085716",
          offset=(0.1, -0.04)),
    Model("screw-terminal-2", "TerminalBlock_Phoenix",
          "TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal"),
    Model("screw-terminal-3", "TerminalBlock_Phoenix",
          "TerminalBlock_Phoenix_MKDS-1,5-3-5.08_1x03_P5.08mm_Horizontal"),
    # -- displays ----------------------------------------------------------
    # A 16 x 2 on the male header it is soldered in by. KiCad paints the glass the beige of
    # a DO-41; the module builders buy is the yellow-green one, chosen by looking.
    Model("box-16x1-p1-r1-80x36x15-o12.95x15.5", "Display", "WC1602A", body="#186b2a",
          header="PinHeader_1x16_P2.54mm_Vertical", colours=(("#c6c4a0", "#b4c43a"),)),
    # The catalog's own CA56-12EWA (the pads are the CGKWA's to the micrometre), whose case
    # is fewer triangles than its segments. Kept in KiCad's black face and red segments, not
    # the "standard gray face, white segment" of Kingbright's datasheet: the black one is
    # what most builders hold, and the colour was chosen by looking at both.
    Model("box-2x6-p6-r1-19x50.3x8.1-ccw", "Display_7Segment", "CA56-12EWA", body="#0d0e10"),
    # One 0.56 inch digit, the SA56-11 and SC56-11. KiCad has no Kingbright single digit;
    # Lite-On's LTS-6760/6780 is the same package -- 19.05 x 12.7 x 8 mm, five pins a side in
    # rows 15.24 mm apart, its KiCad footprint the SA56-11's pad for pad, the decimal point
    # beside pin 5 as on Kingbright's drawing -- painted with the CA56-12's black face.
    Model("box-2x5-p6-r1-19.05x12.7x8-ccw", "Display_7Segment", "7SegmentLED_LTS6760_LTS6780",
          colours=(("#c6c4a0", "#0d0e10"),)),
    # Ten LEDs in one block, Broadcom's HDSP-48xx, and the slide DIP switches of CTS's 206
    # series: both on a DIP's own holes, and KiCad's pads are numbered as one's are. The bar's
    # tongues stand 0.4 mm past the 25.4 mm of HP's drawing, and its case 0.1 mm to one side.
    Model("box-2x10-p3-r1-10.5x26.2x6.1-ccw", "Display", "HDSP-4830", height=6.1,
          colours=(("#c6c4a0", "#2a2c30"),)),
    Model("box-2x4-p3-r1-9.9x12.34x6.8-ccw", "Button_Switch_THT",
          "SW_DIP_SPSTx04_Slide_9.78x12.34mm_W7.62mm_P2.54mm", rotate=-90.0, body="#04227c"),
    Model("box-2x8-p3-r1-9.9x22.5x6.8-ccw", "Button_Switch_THT",
          "SW_DIP_SPSTx08_Slide_9.78x22.5mm_W7.62mm_P2.54mm", rotate=-90.0, body="#04227c"),
    # -- buzzers -----------------------------------------------------------
    # The 12 mm active buzzer, its legs 7.6 mm apart bent the 0.02 mm out to our 7.62.
    # KiCad paints the bottom of the sound hole a disc capacitor's red-brown; it is the dark
    # of the hole.
    # The TCRT5000 reflective sensor, as Vishay sells it bare: its legs are 5.5 mm apart
    # across and 2.54 along, and it sits down on the board with them under it, so the
    # model is centred on our 5.08 mm holes (-0.21 mm) and drawn without them -- its two
    # mounting clips are the same uncoloured metal to the converter, and splaying found six
    # "legs" for four holes. The legs through the board are ours, as the relay's are.
    # Its domes the other way round in colour: KiCad's model is Vishay's top view (its
    # chamfered end on the LED's side, A and cathode, and its print on the emitter row), and
    # paints the dome over C and E blue -- where the blue one is the IR LED (ProtoSupplies:
    # "an IR emitter LED which is blue in color ... a phototransistor receiver that looks
    # black"). Its body is the black housing, not the print, which has more triangles.
    Model("box-2x2-p2-r1-10.3x5.9x7.2", "OptoDevice", "Vishay_TCRT5000", offset=(-0.21, 0.0),
          leads=False, body="#050505",
          colours=(("#030d72", "#222a2d"), ("#222a2d", "#030d72"))),
    # A diode bridge, flat as a DIP and round: KiCad's pads are numbered as ours are, pin for
    # pin on the same holes. Its flat one has the shoulders of the legs in another grey, and
    # its round one is 5.6 mm tall where a 2W10 is up to 7.4.
    Model("box-2x2-p3-r2-6.6x9.4x3.5-ccw", "Diode_THT", "Diode_Bridge_DIP-4_W7.62mm_P5.08mm",
          materials=(("#383838", "tinned"),), colours=(("#383838", "#aaaaaa"),)),
    Model("box-2x2-p2-r2-9.8x9.8x7.4-ccw", "Diode_THT", "Diode_Bridge_Round_D9.8mm", height=7.4),
    Model("box-2x1-p3-r1-12x12x9.5", "Buzzer_Beeper", "Buzzer_12x9.5RM7.6", splay=True,
          materials=(("#9e2705", "moulded"),), colours=(("#9e2705", "#141414"),)),
    # The passive one, CUI's CEM-1203(42): the same 12 mm can on the same legs, 8.5 mm tall.
    Model("box-2x1-p3-r1-12x12x8.5", "Buzzer_Beeper", "Buzzer_12x9.5RM7.6", splay=True,
          materials=(("#9e2705", "moulded"),), colours=(("#9e2705", "#141414"),), height=8.5),
    # The electret capsule, Same Sky's CMA-4544PF at 9.7 x 4.5 mm: KiCad has PUI's POM-2244P,
    # the same can at 6 mm with its legs 1.9 mm apart. The legs are 2 mm off the can's middle.
    # Its can is aluminium, with the black felt over the face; KiCad's is dark all over.
    Model("box-2x1-p1-r1-9.7x9.7x4.5-o0x-2", "Sensor_Audio", "POM-2244P-C3310-2-R", splay=True,
          rotate=180.0, offset=(1.9, 0.0), case_size=(9.7, 9.7, 4.14), case_shift=(0.32, 1.0),
          materials=(("#1d1d1d", "steel"), ("#021303", "moulded")), colours=(("#1d1d1d", "#b9bcc0"),)),
    # -- a relay, a trimmer and an RGB LED ---------------------------------
    # Songle's SRD relay is KiCad's Sanyou SRD, the same blue case: its blades are off our
    # grid, so its legs -- under its base, where nobody sees them -- are not drawn, and our
    # pads stay where they are. KiCad's case is 19.6 x 15.4 x 15.6 mm; it is drawn at the
    # 19.1 x 15.5 x 15.3 mm of Songle's drawing our footprint measures, centred on it.
    Model("relay-srd", "Relay_THT", "Relay_SPDT_SANYOU_SRD_Series_Form_C", leads=False,
          case_size=(19.1, 15.5, 15.3), case_shift=(0.17, 0.0)),
    # Bourns' 3296W, turned onto our pin order: the blue case and its adjusting screw, which
    # KiCad paints brown and is brass.
    Model("box-3x1-p1-r1-9.53x4.83x11.05", "Potentiometer_THT", "Potentiometer_Bourns_3296W_Vertical",
          rotate=180.0, colours=(("#772707", "#c9a45a"),)),
    # The 5 mm RGB LED, its dome a lens, seated on the board as our footprint measures it and
    # centred on our four holes; its 1.27 mm legs are under it and not drawn.
    Model("led-5mm-rgb", "LED_THT", "LED_D5.0mm-4_RGB", offset=(1.905, 0.0), leads=False,
          sink=3.0, materials=(("#c6c4a0", "lens"),)),
    # -- light and climate sensors ---------------------------------------
    # The GL5528 photoresistor: KiCad's 5 x 4.1 mm LDR, its legs 3 mm apart bent in to our
    # one pitch -- the cell the catalog took its size from.
    Model("box-2x1-p1-r1-5x4.1x4", "OptoDevice", "R_LDR_5.0x4.1mm_P3mm_Vertical",
          offset=(-0.23, 0.0), splay=True),
    # Vishay's TSOP382xx IR receiver in its MINICAST package, the dome facing down the rows.
    Model("box-3x1-p1-r1-5.92x4.8x10.35-o0x1", "OptoDevice", "Vishay_MINICAST-3Pin"),
    # Aosong's DHT11, turned a quarter onto our row.
    Model("box-4x1-p1-r1-12x5.5x15.5", "Sensor", "Aosong_DHT11_5.5x12.0_P2.54mm", rotate=90.0),
    # The DHT22 (AM2302): KiCad has its footprint and not its case, so it is the DHT11's grilled
    # case scaled to Aosong's 15.1 x 7.7 x 25.1 mm and painted the DHT22's white, its body
    # 1.4 mm in front of its pins as the footprint has it (the model's y runs up the board).
    Model("box-4x1-p1-r1-15.1x7.7x25.1-o0x1.4", "Sensor", "Aosong_DHT11_5.5x12.0_P2.54mm",
          rotate=90.0, case_size=(15.1, 7.7, 25.1), case_shift=(0.0, -1.4),
          materials=(("#04227c", "moulded"),), colours=(("#04227c", "#e9e7e1"),)),
    # -- JST XH, whole, and Molex KK 254 of any length, as three ways of the 3-pin one --
    #
    # An XH is 2.50 mm a pin and goes into 2.54 mm holes from two to four pins
    # (``footprints.pins_on_the_grid``), so each count is its own model, moved along x by
    # (n - 1) x 0.02 mm to sit centred on our holes; its posts stand at most 0.06 mm off
    # them, and below the board the leads are ours. A KK 254 is on the grid's own pitch
    # and is a repetition the way a terminal block is: cut out of the 3-pin model at the
    # middles between its pins, head + (n - 2) ways + tail is KiCad's own n-pin model for 2
    # to 6 pins, colour by colour to a relative surface difference of 1e-15 (measured on
    # KiCad 10). From 7 pins KiCad draws less of the housing's detail -- the posts and the
    # envelope still match exactly, the nylon's surface is 10 to 38 % less -- so a longer
    # header is drawn with the short one's ways, inside the same box. Three slices (14 KB)
    # draw 2 to 16 pins.
    Model("jst-xh-2", "Connector_JST", "JST_XH_B2B-XH-A_1x02_P2.50mm_Vertical",
          offset=(0.02, 0.0)),
    Model("jst-xh-2-side", "Connector_JST", "JST_XH_S2B-XH-A_1x02_P2.50mm_Horizontal",
          offset=(0.02, 0.0)),
    Model("jst-xh-3", "Connector_JST", "JST_XH_B3B-XH-A_1x03_P2.50mm_Vertical",
          offset=(0.04, 0.0)),
    Model("jst-xh-3-side", "Connector_JST", "JST_XH_S3B-XH-A_1x03_P2.50mm_Horizontal",
          offset=(0.04, 0.0)),
    Model("jst-xh-4", "Connector_JST", "JST_XH_B4B-XH-A_1x04_P2.50mm_Vertical",
          offset=(0.06, 0.0)),
    Model("jst-xh-4-side", "Connector_JST", "JST_XH_S4B-XH-A_1x04_P2.50mm_Horizontal",
          offset=(0.06, 0.0)),
    Model("kk254-head", "Connector_Molex", "Molex_KK-254_AE-6410-03A_1x03_P2.54mm_Vertical",
          clip=(-1000.0, 1.27)),
    Model("kk254-way", "Connector_Molex", "Molex_KK-254_AE-6410-03A_1x03_P2.54mm_Vertical",
          clip=(1.27, 3.81), offset=(-2.54, 0.0)),
    Model("kk254-tail", "Connector_Molex", "Molex_KK-254_AE-6410-03A_1x03_P2.54mm_Vertical",
          clip=(3.81, 1000.0), offset=(-5.08, 0.0)),
    # -- a terminal block of any length, as three ways of the 3-way one -----
    #
    # A MKDS-1,5 block IS a repetition, like a header, and it was measured rather than
    # assumed (KiCad 10): the N-way model is an end plate and a first way, N - 2 identical
    # middle ways, and a last way. Cut out of the 3-way model, the head + (N - 2) middles +
    # tail agree with KiCad's own 4- to 16-way models colour by colour to the last square
    # micrometre of surface. Three slices (about 38 KB) draw every length; the thirteen
    # models from 4 to 16 ways would have been 1.5 MB, three quarters again of everything
    # else in this directory together. Each slice is moved so its own pin sits at the
    # origin, because the renderer puts one at every pin (``view3d._terminal_block_pieces``).
    Model("screw-terminal-head", "TerminalBlock_Phoenix",
          "TerminalBlock_Phoenix_MKDS-1,5-3-5.08_1x03_P5.08mm_Horizontal",
          clip=(-1000.0, 2.54)),
    Model("screw-terminal-way", "TerminalBlock_Phoenix",
          "TerminalBlock_Phoenix_MKDS-1,5-3-5.08_1x03_P5.08mm_Horizontal",
          clip=(2.54, 7.62), offset=(-5.08, 0.0)),
    Model("screw-terminal-tail", "TerminalBlock_Phoenix",
          "TerminalBlock_Phoenix_MKDS-1,5-3-5.08_1x03_P5.08mm_Horizontal",
          clip=(7.62, 1000.0), offset=(-10.16, 0.0)),
    # -- the header a vertical terminal's plug stands in, of any length ----
    #
    # ``screw-terminal-<n>-v`` is a pluggable block on a vertical header, and the HEADER is in
    # KiCad's library (Phoenix MSTBVA 2,5/N-G-5,08) while the plug is not. It is a repetition
    # in exactly the way the MKDS block is -- measured on KiCad 10: head + (N - 2) ways + tail
    # cut from the 3-way model match the 2-, 4-, 8- and 16-way models colour by colour to a
    # relative surface difference of 1e-15 -- so it is cut the same way, at the same places,
    # and ``view3d`` stands the plug (drawn from Phoenix's MSTB 2,5/..-ST-5,08 dimensions) in it.
    Model("screw-terminal-v-head", "Connector_Phoenix_MSTB",
          "PhoenixContact_MSTBVA_2,5_3-G-5,08_1x03_P5.08mm_Vertical",
          clip=(-1000.0, 2.54)),
    Model("screw-terminal-v-way", "Connector_Phoenix_MSTB",
          "PhoenixContact_MSTBVA_2,5_3-G-5,08_1x03_P5.08mm_Vertical",
          clip=(2.54, 7.62), offset=(-5.08, 0.0)),
    Model("screw-terminal-v-tail", "Connector_Phoenix_MSTB",
          "PhoenixContact_MSTBVA_2,5_3-G-5,08_1x03_P5.08mm_Vertical",
          clip=(7.62, 1000.0), offset=(-10.16, 0.0)),
    # -- one pin of a header, drawn once per pin by the renderer -----------
    Model("hdr-pin", "Connector_PinHeader_2.54mm", "PinHeader_1x01_P2.54mm_Vertical"),
)

#: RESISTORS AND DIODES STOOD ON END, which exist only as generated ids
#: (``axial-<n>h-<L>x<D>[-pol]-v|-v2``): each is the id the importer gives KiCad's package,
#: so only an id that IS one of KiCad's packages has a model and every other standing size
#: is generated, as every generated id is. Both pitches a perfboard has; a diode's AnodeUp
#: stands over pad 1 (``-pol-v``) and its CathodeUp over pad 2 (``-pol-v2``), two models
#: because the band is at the other end. The heights in ``footprints`` ("Stood on end") are
#: these models' tops, measured on the B-rep, so every mesh is inside the envelope DRC
#: measures with no tolerance.
#:
#: Tessellated at ``STANDING_ANGULAR`` rather than ``ANGULAR``: the bent-over lead is a tube
#: a quarter of a millimetre in radius, and at 0.3 rad it alone was half of 1.2 MB for these
#: fourteen models -- facets nobody sees on a part a few millimetres across.
STANDING_MODELS: tuple[Model, ...] = tuple(
    [
        _standing("Resistor_THT", f"{body}_{pitch}_Vertical")
        for body in (
            "R_Axial_DIN0204_L3.6mm_D1.6mm",
            "R_Axial_DIN0207_L6.3mm_D2.5mm",
            "R_Axial_DIN0309_L9.0mm_D3.2mm",
        )
        for pitch in ("P2.54mm", "P5.08mm")
    ]
    + [
        _standing("Diode_THT", f"{body}_{pitch}_Vertical_{up}")
        for body in ("D_DO-35_SOD27", "D_DO-41_SOD81")
        for pitch in ("P2.54mm", "P5.08mm")
        for up in ("AnodeUp", "CathodeUp")
    ]
)


def _turned_end_for_end(model: Model) -> Turned:
    """A resistor stood over its SECOND pin: KiCad has one model of each size, over pad 1,
    and a resistor has no ends to tell apart -- so it is that model turned half round
    about z and shifted by the span, which puts the barrel on pin 2 and leaves pin 1 at the
    origin. Not a diode: its band would end up at the wrong pin, which is why KiCad draws
    CathodeUp as a model of its own."""
    from perfboard_studio.footprints import get_footprint
    from perfboard_studio.model import STANDARD_PITCH_MM

    footprint = get_footprint(model.footprint)
    if footprint is None or footprint.polarized or not model.footprint.endswith("-v"):
        raise SystemExit(f"{model.footprint}: not a resistor stood over pin 1")
    span = max(pin.d_col for pin in footprint.pins) * STANDARD_PITCH_MM
    return Turned(model.footprint + "2", model.footprint, 180.0, (span, 0.0))


STANDING_TURNED: tuple[Turned, ...] = tuple(
    _turned_end_for_end(model) for model in STANDING_MODELS if model.library == "Resistor_THT"
)

MODELS = MODELS + STANDING_MODELS

#: WHAT EACH OF KiCad'S COLOURS IS MADE OF. A table and not a heuristic, because the whole
#: library turns out to use THIRTEEN colours across every through-hole package in it -- and
#: a rule guessing from the numbers gets gold plating wrong (it is saturated, so every
#: "is it grey" test calls it plastic) while a table cannot. An unknown colour is reported
#: rather than assumed, so a model that introduces one is noticed instead of coming out
#: quietly matte.
MATERIALS: dict[str, str] = {
    "#aaaaaa": "tinned",  # uncoloured in the source: a bare lead
    "#a5a392": "steel",  # KiCad's metal grey: a tab, a can, a crimped rim
    "#050505": "moulded",  # black epoxy: an IC body, a sleeve, a diode
    "#000000": "moulded",  # the same, on a diode bridge
    "#04227c": "sleeve",  # an electrolytic's printed PVC
    "#6f6651": "sleeve",  # an electrolytic's minus stripe, printed down its sleeve (the top is #a5a392)
    "#c07635": "ceramic",  # a resistor's body
    "#9e2705": "ceramic",  # a disc capacitor's dip coating
    "#186b2a": "gloss",  # a terminal block's nylon
    "#005b84": "moulded",  # the band printed on a diode
    "#c6c4a0": "moulded",  # a DO-41's body
    "#b58136": "plated",  # gold on a header pin
    "#2a2a2a": "moulded",  # the base a crystal can is set into
    "#720301": "gloss",  # a film capacitor's case -- an LED's lens overrides this
    "#383838": "moulded",  # the collar round a 12 mm push button's plunger
    "#a4a392": "steel",  # the contacts in a Phoenix MSTB header, one shade off the metal grey
    "#0f0f0f": "moulded",  # a character LCD's bezel
    "#0d0e10": "moulded",  # a display's black case, and the backlight under an LCD's glass
    "#030103": "moulded",  # an IR receiver's black epoxy
    "#030d72": "gloss",  # a TCRT5000's IR LED lens, blue (``colours``)
    "#222a2d": "gloss",  # a TCRT5000's phototransistor lens, black
    "#772707": "gloss",  # the adjusting screw of a 3296 trimmer, painted brass (``colours``)
    "#c6c49f": "moulded",  # the natural nylon of a JST XH or a Molex KK housing
}


def _resize_case(groups: dict[Any, tuple[list[Any], list[Any]]], model: Model) -> dict[Any, tuple[list[Any], list[Any]]]:
    """Every piece but the metal scaled about the body's centre to ``model.case_size`` and
    moved ``model.case_shift`` (``Model.case_size``); the leads stay where they meet the board."""
    assert model.case_size is not None
    metal = ("tinned", "steel", "plated")
    body = max(
        (item for item in groups.items() if MATERIALS.get(hexed(item[0]), "moulded") not in metal),
        key=lambda item: len(item[1][1]),
    )
    xs = [x for x, _y, _z in body[1][0]]
    ys = [y for _x, y, _z in body[1][0]]
    zs = [z for _x, _y, z in body[1][0]]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    sx = model.case_size[0] / (max(xs) - min(xs))
    sy = model.case_size[1] / (max(ys) - min(ys))
    sz = model.case_size[2] / max(zs)
    dx, dy = model.case_shift
    resized = {}
    for colour, (points, faces) in groups.items():
        if MATERIALS.get(hexed(colour), "moulded") in metal:
            resized[colour] = (points, faces)
            continue
        resized[colour] = (
            [(cx + (x - cx) * sx + dx, cy + (y - cy) * sy + dy, z * sz) for x, y, z in points],
            faces,
        )
    return resized


def hexed(rgb: tuple[int, int, int]) -> str:
    """One colour as ``#rrggbb``, the way ``index.json`` writes it."""
    return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


def material_for(colour: str, overrides: dict[str, str]) -> str:
    return overrides.get(colour, MATERIALS.get(colour, "moulded"))


def _step_path(kicad: Path, model: Model) -> Path:
    return kicad / "share" / "kicad" / "3dmodels" / f"{model.library}.3dshapes" / f"{model.step}.step"


def find_kicad(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    roots = [
        Path(r"C:/Program Files/KiCad"),
        Path(r"C:/Program Files (x86)/KiCad"),
        Path("/usr/share/kicad").parent.parent,
        Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport").parent.parent,
    ]
    for root in roots:
        if not root.is_dir():
            continue
        versions = sorted((p for p in root.iterdir() if p.is_dir()), reverse=True)
        for version in versions:
            if (version / "share" / "kicad" / "3dmodels").is_dir():
                return version
    raise SystemExit("No KiCad installation found. Pass --kicad.")


def _cut_and_mesh(shape: Any) -> Any:
    """Everything above the board, tessellated. The cut is a real solid intersection, so
    the result is closed and its cut face is capped -- a clipped surface with a hole in it
    renders as a part you can see the inside of."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    keep = BRepPrimAPI_MakeBox(gp_Pnt(-200.0, -200.0, CUT_Z), gp_Pnt(200.0, 200.0, 200.0)).Shape()
    common = BRepAlgoAPI_Common(shape, keep)
    common.Build()
    return common.Shape() if common.IsDone() else shape


def groups_of(
    path: Path, rotate: float, offset: tuple[float, float], angular: float | None = None
) -> dict[tuple[int, int, int], tuple[list[Any], list[Any]]]:
    """Every face of a model, gathered by the colour KiCad gave it."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.Quantity import Quantity_Color
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDF import TDF_LabelSequence
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS
    from OCP.XCAFDoc import XCAFDoc_ColorType, XCAFDoc_DocumentTool

    document = TDocStd_Document(TCollection_ExtendedString("kicad"))
    reader = STEPCAFControl_Reader()
    reader.SetColorMode(True)
    reader.ReadFile(str(path))
    reader.Transfer(document)
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(document.Main())
    colours = XCAFDoc_DocumentTool.ColorTool_s(document.Main())
    labels = TDF_LabelSequence()
    shapes.GetFreeShapes(labels)

    # THE TURN AND THE SHIFT ARE APPLIED TO THE POINTS, not to the shape. Transforming the
    # solid first produces NEW faces, and the colours live in the XCAF document keyed on the
    # ORIGINAL ones -- so every face came back uncoloured and a five-colour electrolytic
    # collapsed into one grey lump. Moving the vertices as they are read costs nothing and
    # leaves the document's faces alone.
    angle = rotate * 3.141592653589793 / 180.0
    turn_cos, turn_sin = math.cos(angle), math.sin(angle)

    def place(x: float, y: float) -> tuple[float, float]:
        return (
            x * turn_cos - y * turn_sin + offset[0],
            x * turn_sin + y * turn_cos + offset[1],
        )

    by_colour: dict[tuple[int, int, int], tuple[list[Any], list[Any]]] = {}
    for index in range(1, labels.Length() + 1):
        shape = shapes.GetShape_s(labels.Value(index))
        shape = _cut_and_mesh(shape)
        BRepMesh_IncrementalMesh(shape, DEFLECTION, False, ANGULAR if angular is None else angular, True)
        explorer = TopExp_Explorer(shape, TopAbs_FACE)
        while explorer.More():
            face = TopoDS.Face_s(explorer.Current())
            explorer.Next()
            location = TopLoc_Location()
            triangulation = BRep_Tool.Triangulation_s(face, location)
            if triangulation is None:
                continue
            colour = Quantity_Color()
            key = (170, 170, 170)
            for kind in (XCAFDoc_ColorType.XCAFDoc_ColorSurf, XCAFDoc_ColorType.XCAFDoc_ColorGen):
                if colours.GetColor(face, kind, colour):
                    key = (
                        round(colour.Red() * 255),
                        round(colour.Green() * 255),
                        round(colour.Blue() * 255),
                    )
                    break
            points, faces = by_colour.setdefault(key, ([], []))
            base = len(points)
            transform = location.Transformation()
            for node in range(1, triangulation.NbNodes() + 1):
                where = triangulation.Node(node).Transformed(transform)
                x, y = place(where.X(), where.Y())
                points.append((x, y, where.Z()))
            flipped = face.Orientation() == TopAbs_REVERSED
            for number in range(1, triangulation.NbTriangles() + 1):
                a, b, c = triangulation.Triangle(number).Get()
                if flipped:
                    a, c = c, a
                faces.append((base + a - 1, base + b - 1, base + c - 1))
        # The cut solid is discarded here; nothing below the board survives into the mesh.
    return by_colour


def clip_x(
    points: list[Any], faces: list[Any], x0: float, x1: float
) -> tuple[list[Any], list[Any]]:
    """The triangles of one colour, cut to ``x0 <= x <= x1``.

    ON THE MESH, NOT THE SOLID, and that is not a shortcut. Cutting the STEP solid with a box
    makes NEW faces wherever the box splits one, and the colours live in the XCAF document
    keyed on the ORIGINAL faces: every face running the length of the block came back
    uncoloured, half a terminal's nylon turned lead-grey. Clipping the triangles after they
    have their colour keeps every one of them, and makes no cap at the cut -- neighbouring
    slices meet face to face, so a cap would only be a wall inside the part.

    A triangle lying IN a cut plane (the block's end face, against which the end plate sits)
    belongs to the slice that STARTS at that plane, never to both: counted twice it put
    110 mm² of extra nylon inside every block.
    """
    tolerance = 1e-6
    out_points: list[Any] = []
    out_faces: list[Any] = []
    shared: dict[tuple[float, float, float], int] = {}
    for triangle in faces:
        corners = [points[index] for index in triangle]
        xs = [corner[0] for corner in corners]
        if max(xs) - min(xs) < tolerance and (
            abs(xs[0] - x1) < tolerance and abs(xs[0] - x0) >= tolerance
        ):
            continue  # in the slice's far plane: the next slice's
        polygon = corners
        for plane, keep_above in ((x0, True), (x1, False)):
            clipped = []
            for i, a in enumerate(polygon):
                b = polygon[(i + 1) % len(polygon)]
                a_in = a[0] >= plane - tolerance if keep_above else a[0] <= plane + tolerance
                b_in = b[0] >= plane - tolerance if keep_above else b[0] <= plane + tolerance
                if a_in:
                    clipped.append(a)
                if a_in != b_in:
                    t = (plane - a[0]) / (b[0] - a[0])
                    clipped.append((plane, a[1] + t * (b[1] - a[1]), a[2] + t * (b[2] - a[2])))
            polygon = clipped
            if len(polygon) < 3:
                break
        if len(polygon) < 3:
            continue
        # Corners shared, as the tessellator shares them: a vertex per triangle corner
        # doubled the files for no difference anybody could see.
        indices = []
        for corner in polygon:
            key = (round(corner[0], 6), round(corner[1], 6), round(corner[2], 6))
            index = shared.get(key)
            if index is None:
                index = shared[key] = len(out_points)
                out_points.append(corner)
            indices.append(index)
        out_faces.extend(
            (indices[0], indices[k], indices[k + 1]) for k in range(1, len(indices) - 1)
        )
    return out_points, out_faces


#: How far above the cut a lead is sampled to find its foot. Well under the height of any
#: body's underside, so a lead's foot is never confused with the part it holds up.
_FOOT_BAND_MM = 0.3


def pin_positions(footprint_id: str) -> list[tuple[float, float]]:
    """Where our footprint's holes are, in the model's frame: pin 1 at the origin, x with
    the column and y against the row -- the frame ``partmodels`` places a mesh in."""
    from perfboard_studio.footprints import get_footprint
    from perfboard_studio.model import STANDARD_PITCH_MM

    footprint = get_footprint(footprint_id)
    if footprint is None:
        raise SystemExit(f"{footprint_id}: no such footprint")
    return [(p.d_col * STANDARD_PITCH_MM, -p.d_row * STANDARD_PITCH_MM) for p in footprint.pins]


def lead_feet(points: list[Any]) -> list[tuple[float, float]]:
    """Where each lead of a mesh meets the board: the centre of every separate patch of
    vertices within ``_FOOT_BAND_MM`` of the cut. Leads are millimetres apart and under a
    millimetre across, so a patch is one lead."""
    patches: list[list[tuple[float, float]]] = []
    for x, y, z in points:
        if z > CUT_Z + _FOOT_BAND_MM:
            continue
        for patch in patches:
            px = sum(p[0] for p in patch) / len(patch)
            py = sum(p[1] for p in patch) / len(patch)
            if math.hypot(px - x, py - y) < 1.0:
                patch.append((x, y))
                break
        else:
            patches.append([(x, y)])
    return [
        (sum(p[0] for p in patch) / len(patch), sum(p[1] for p in patch) / len(patch))
        for patch in patches
    ]


def _part_case(
    groups: dict[tuple[int, int, int], tuple[list[Any], list[Any]]], above: float
) -> dict[tuple[int, int, int], tuple[list[Any], list[Any]]]:
    """The uncoloured piece parted at ``above`` into a black case and bare legs."""
    out = dict(groups)
    points, faces = out.pop((170, 170, 170))
    for colour, wanted in (((5, 5, 5), True), ((170, 170, 170), False)):
        kept: list[Any] = []
        at: dict[int, int] = {}
        mine = [face for face in faces if (min(points[i][2] for i in face) > above) is wanted]
        for face in mine:
            for i in face:
                if i not in at:
                    at[i] = len(kept)
                    kept.append(points[i])
        out[colour] = (kept, [tuple(at[i] for i in face) for face in mine])
    return out


def splay_leads(
    groups: dict[Any, tuple[list[Any], list[Any]]], pins: list[tuple[float, float]]
) -> dict[Any, tuple[list[Any], list[Any]]]:
    """Every bare lead bent from where it leaves the part to the hole it goes in.

    A PART'S LEGS ARE NOT WHERE THE GRID IS, and on a perfboard nobody expects them to be:
    a 7.5 mm disc capacitor is made with its leads 5 mm apart and goes in holes 7.62 mm
    apart, so whoever fits it bends them. KiCad draws the part as made -- straight legs
    standing 1.3 mm beside our holes, which in a view that exists to show which hole a lead
    is in reads as the wrong footprint. This does what the builder does. Each lead keeps
    its top, where it leaves the body, as a hinge; its foot moves onto the nearest hole;
    and every point between leans in proportion to how far down the lead it is. The top
    staying put is what keeps the lead joined to whatever it came out of.

    Only the bare leads (``tinned``) move. Each foot goes to its nearest hole, and two feet
    wanting the same hole is a mapping that is wrong rather than one to bend into shape.
    """
    moved = dict(groups)
    for colour, (points, faces) in groups.items():
        if MATERIALS.get(hexed(colour)) != "tinned":
            continue
        feet = lead_feet(points)
        targets = [
            min(pins, key=lambda pin, fx=fx, fy=fy: math.hypot(pin[0] - fx, pin[1] - fy))
            for fx, fy in feet
        ]
        if len(set(targets)) != len(targets):
            raise SystemExit(f"two leads would go in one hole: feet {feet}, holes {targets}")
        owner = [
            min(range(len(feet)), key=lambda i, x=x, y=y: math.hypot(feet[i][0] - x, feet[i][1] - y))
            for x, y, _z in points
        ]
        tops = [
            max((p[2] for p, o in zip(points, owner, strict=True) if o == lead), default=CUT_Z)
            for lead in range(len(feet))
        ]
        bent = []
        for (x, y, z), lead in zip(points, owner, strict=True):
            top = tops[lead]
            share = 0.0 if top <= CUT_Z else min(1.0, max(0.0, (top - z) / (top - CUT_Z)))
            dx = targets[lead][0] - feet[lead][0]
            dy = targets[lead][1] - feet[lead][1]
            bent.append((x + dx * share, y + dy * share, z))
        moved[colour] = (bent, faces)
    return moved


def ply_bytes(points: list[Any], faces: list[Any]) -> bytes:
    """Binary little-endian PLY, which is what ``vtkPLYReader`` wants and what a mesh tool
    on any platform can open if somebody wants to look at one."""
    header = (
        "ply\nformat binary_little_endian 1.0\n"
        "comment Derived from the KiCad packages3D library, CC-BY-SA 4.0. See LICENSE.\n"
        f"element vertex {len(points)}\n"
        "property float x\nproperty float y\nproperty float z\n"
        f"element face {len(faces)}\n"
        "property list uchar int vertex_indices\n"
        "end_header\n"
    )
    out = bytearray(header.encode("ascii"))
    for x, y, z in points:
        out += struct.pack("<3f", x, y, z)
    for a, b, c in faces:
        out += struct.pack("<B3i", 3, a, b, c)
    return bytes(out)


def write_ply(path: Path, points: list[Any], faces: list[Any]) -> None:
    path.write_bytes(ply_bytes(points, faces))


def _fit(model: Model, groups: dict[Any, tuple[list[Any], list[Any]]]) -> str:
    """How the model's own size compares with the footprint's.

    THE ONE CHECK THAT KEEPS THE 3D VIEW A CHECKING TOOL. A generated body cannot disagree
    with its footprint because it is computed from it; a borrowed model can, and a part
    drawn two millimetres smaller than the courtyard DRC is measuring makes the picture and
    the rules two different accounts of the same board (PLAN.md 8.4). So the mapping is only
    allowed to name a model that IS the package the footprint describes, and this is what
    says whether it is -- printed for every entry rather than asserted, because "close
    enough" is a judgement about a physical part.
    """
    from perfboard_studio.footprints import get_footprint

    footprint = get_footprint(model.footprint)
    if footprint is None or not footprint.body_outline:
        return ""
    xs = [point.x for point in footprint.body_outline]
    ys = [point.y for point in footprint.body_outline]
    points = [point for group in groups.values() for point in group[0]]
    if not points:
        return ""
    model_x = max(p[0] for p in points) - min(p[0] for p in points)
    model_y = max(p[1] for p in points) - min(p[1] for p in points)
    return (
        f"courtyard {max(xs) - min(xs):5.1f} x {max(ys) - min(ys):5.1f}"
        f"  model {model_x:5.1f} x {model_y:5.1f}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kicad", help="A KiCad install directory, e.g. C:/Program Files/KiCad/9.0")
    parser.add_argument(
        "--only", nargs="+", help="Convert these footprint ids, for trying a mapping out"
    )
    parser.add_argument("--out", help="Write here instead of the source tree, to compare settings")
    args = parser.parse_args(argv)

    kicad = find_kicad(args.kicad)
    print(f"KiCad: {kicad}")
    out_dir = Path(args.out) if args.out else OUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    # A piece that is the same triangles as one already written is not written twice: the
    # index names that file instead. A standing part's barrel is one solid at both pitches,
    # and only its lead reaches a different hole. Seeded with what is on disk, so a run with
    # ``--only`` shares with the files it is adding to.
    written: dict[bytes, str] = {
        existing.read_bytes(): existing.name for existing in sorted(out_dir.glob("*.ply"))
    }
    index: dict[str, Any] = {}
    missing: list[str] = []
    for model in MODELS:
        if args.only and model.footprint not in args.only:
            continue
        source = _step_path(kicad, model)
        if not source.is_file():
            missing.append(f"{model.footprint}: {source.name}")
            continue
        parts = []
        if model.clip is None:
            groups = groups_of(source, model.rotate, model.offset, model.angular)
            if model.splay:
                groups = splay_leads(groups, pin_positions(model.footprint))
        else:
            # Clipped in the model's own frame, then moved: the cut positions are written
            # against the pins as KiCad places them.
            groups = {}
            for colour, (points, faces) in groups_of(source, model.rotate, (0.0, 0.0)).items():
                kept_points, kept_faces = clip_x(points, faces, *model.clip)
                dx, dy = model.offset
                groups[colour] = (
                    [(x + dx, y + dy, z) for x, y, z in kept_points],
                    kept_faces,
                )
        if model.header is not None:
            header = kicad / "share" / "kicad" / "3dmodels" / "Connector_PinHeader_2.54mm.3dshapes"
            # KiCad runs a header's pins down its rows; turned a quarter, they run along x.
            for colour, (points, faces) in groups_of(header / f"{model.header}.step", 90.0, (0.0, 0.0)).items():
                have_points, have_faces = groups.get(colour, ([], []))
                start = len(have_points)
                groups[colour] = (
                    [*have_points, *points],
                    [*have_faces, *((a + start, b + start, c + start) for a, b, c in faces)],
                )
        if not model.leads:
            groups = {
                colour: piece
                for colour, piece in groups.items()
                if MATERIALS.get(hexed(colour)) != "tinned"
            }
        if model.case_from is not None:
            groups = _part_case(groups, model.case_from)
        if model.sink:
            groups = {
                colour: ([(x, y, max(z - model.sink, 0.0)) for x, y, z in points], faces)
                for colour, (points, faces) in groups.items()
            }
        if model.case_size is not None:
            groups = _resize_case(groups, model)
        if model.height is not None:
            top = max(z for points, _faces in groups.values() for _x, _y, z in points)
            scale = model.height / top
            groups = {
                colour: ([(x, y, z * scale if z > 0 else z) for x, y, z in points], faces)
                for colour, (points, faces) in groups.items()
            }
        overrides = dict(model.materials)
        ordered = [item for item in sorted(groups.items(), key=lambda item: -len(item[1][1])) if item[1][1]]
        # THE BODY IS THE BIGGEST PIECE THAT IS NOT METAL, and it is worth naming because the
        # renderer paints it in OUR colour rather than KiCad's. `bodies.BODY_STYLES` is one
        # table for the 2D view, the 3D view and the guide's step images, and a red LED that
        # came out a different red in two of the three would give that up for a borrowed
        # mesh. Everything else -- leads, tabs, the gold on a pin -- keeps the colour the
        # model was drawn with, because our table has no opinion about those. (A diode's
        # band is the exception, and the renderer, not this, paints it: view3d._pieces_for.)
        body_index = next(
            (
                index
                for index, (colour, _mesh) in enumerate(ordered)
                # The LIBRARY's classification, not the override: a crystal's can is the
                # body of the part and is also metal, and asking the overridden answer
                # would take the body role away from the one piece anybody looks at.
                if (
                    hexed(colour) == model.body
                    if model.body is not None
                    else MATERIALS.get(hexed(colour), "moulded") not in ("tinned", "steel", "plated")
                )
            ),
            None,
        )
        if model.body is not None and body_index is None:
            raise SystemExit(f"{model.footprint}: no piece is {model.body}")
        for order, (colour, (points, faces)) in enumerate(ordered):
            data = ply_bytes(points, faces)
            name = written.get(data)
            if name is None:
                name = written[data] = f"{model.footprint}.{order}.ply"
                (out_dir / name).write_bytes(data)
            hex_colour = hexed(colour)
            if hex_colour not in MATERIALS and hex_colour not in overrides:
                print(f"  UNKNOWN COLOUR {hex_colour} in {model.footprint}", file=sys.stderr)
            part = {
                "mesh": name,
                "color": dict(model.colours).get(hex_colour, hex_colour),
                "material": material_for(hex_colour, overrides),
                # What the piece actually measures. The renderer needs it to print a
                # resistor's colour code ON the borrowed barrel rather than at the size
                # OUR footprint says the barrel is -- the two differ, because a footprint
                # records a package family and a model records one part in it.
                "bounds": [
                    round(min(p[axis] for p in points), 4) if axis < 3 else 0.0
                    for axis in range(3)
                ]
                + [round(max(p[axis] for p in points), 4) for axis in range(3)],
            }
            if order == body_index:
                part["role"] = "body"
            parts.append(part)
        index[model.footprint] = {"source": f"{model.library}/{model.step}", "parts": parts}
        total = sum(len(faces) for _points, faces in groups.values())
        print(f"  {model.footprint:20} {len(parts)} part(s) {total:6} triangles  {_fit(model, groups)}")

    for turned in STANDING_TURNED:
        if args.only and turned.footprint not in args.only and turned.like not in args.only:
            continue
        base = index.get(turned.like, {})
        index[turned.footprint] = {
            "like": turned.like,
            "rotate": turned.rotate,
            "offset": list(turned.offset),
            "source": f"{base.get('source', turned.like)}, turned end for end",
        }
        print(f"  {turned.footprint:20} {turned.like} turned {turned.rotate:g} deg")

    if args.only and (out_dir / "index.json").is_file():
        existing = json.loads((out_dir / "index.json").read_text(encoding="utf-8"))
        existing.update(index)
        index = existing
    (out_dir / "index.json").write_text(
        json.dumps(index, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    for line in missing:
        print(f"  MISSING {line}", file=sys.stderr)
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
