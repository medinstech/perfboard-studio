"""Translating the interface (PLAN.md milestone M7).

The Turkish catalogue lives here; the Chinese one lives in ``ui/i18n_zh.py``, because a
second full catalogue would double this file and neither table needs the other's keys to
be read. Both are the same shape, and the rules below hold for both.

WHY NOT Qt LINGUIST. Qt's own mechanism -- ``tr()``, ``.ts`` files, ``lrelease`` -- is
the obvious answer for a Qt application and is the wrong one here. It needs a build step
producing binary ``.qm`` files, which this project has no build step to hang off; the
catalogue lives in an XML format nothing else in the repo can read; and a missing or
stale translation is invisible until someone runs the application in that language. This
module is a dict, checked by tests, and it costs one function call at each string.

THE RULES, both enforced by tests/test_i18n.py:

  EVERY KEY IS THE ENGLISH STRING. There is no separate identifier to keep in step with
  anything, so a translation cannot silently attach to the wrong message, and English is
  never "missing" -- it is the key.

  THE CATALOGUE MAY NOT DRIFT. A test scans the UI source for every translated literal
  and fails if the catalogue names a string the interface no longer has, which is how a
  translation file usually rots. Missing translations are allowed and fall through to
  English, because a half-translated interface is useful and a crash is not.

WHAT IS NOT TRANSLATED, deliberately: hole addresses (``C7``), DRC rule ids, net names,
component references, file paths and the engine's own messages. The addresses are the
tool's vocabulary and are the same in every language; the rule ids are identifiers.
DRC and LVS message text is generated in the engine, which has no UI dependency and is
where the differential proof lives -- translating it there would mean translating
strings that golden fixtures compare byte for byte.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping

from ..phrasebook import fill
from .i18n_zh import CHINESE

#: Languages with a catalogue. English is the source language and needs none.
AVAILABLE = ("en", "tr", "zh")

TURKISH: Mapping[str, str] = {
    # -- menus ---------------------------------------------------------------
    "&File": "&Dosya",
    "&Edit": "Dü&zen",
    "&Wiring": "&Kablolama",
    "&View": "&Görünüm",
    "&Help": "Y&ardım",
    "No mounting holes or edge connectors": "Montaj deliği ya da kenar konnektörü yok",
    "{count} mounting hole": "{count} montaj deliği",
    "{count} mounting holes": "{count} montaj deliği",
    "{count} edge connector": "{count} kenar konnektörü",
    "{count} edge connectors": "{count} kenar konnektörü",
    "{count} to check at the bench": "tezgâhta kontrol edilecek {count} yer",
    "To check at the bench": "Tezgâhta kontrol edilecekler",
    "Not wrong: the build guide turns each of these into a check to make with a meter or by eye.": "Hata değil: montaj rehberi bunların her birini ölçü aletiyle ya da gözle yapılacak bir kontrole dönüştürür.",
    "An older package of this part.": "Bu parçanın eski bir kılıfı.",
    "Use the Current Package": "Güncel Kılıfı Kullan",
    "Use the C&urrent Package": "&Güncel Kılıfı Kullan",
    "{count} part is on the current package now.": "{count} parça artık güncel kılıfında.",
    "{count} parts are on the current package now.": "{count} parça artık güncel kılıfında.",
    "This board": "Bu kart",
    "The hole it is drilled at, or beside when it is in the border.": "Delindiği delik; kenar payındaysa yanındaki delik.",
    "How far the bore sits from its hole, across and down: into the border, for a corner hole clear of every pad.": "Montaj deliğinin, adres deliğinden yatay ve dikey uzaklığı: köşe deliğinin hiçbir pede değmemesi için kenar payına doğru.",
    "Offset": "Kaydırma",
    "outside {hole}": "{hole} deliğinin dışında",
    "Inset from the edge (holes)": "Kenardan uzaklık (delik)",
    "Mounting holes and edge connectors": "Montaj delikleri ve kenar konnektörleri",
    "None yet.": "Henüz yok.",
    "FR-4 (glass epoxy)": "FR-4 (cam epoksi)",
    "FR-2 (phenolic paper)": "FR-2 (pertinaks)",
    "FR-1 (phenolic paper)": "FR-1 (fenolik kâğıt)",
    "Could not be wired": "Kablolanamadı",
    "{count} connection could not be wired: why is in Problems.": "{count} bağlantı kablolanamadı: nedeni Sorunlar'da.",
    "{count} connections could not be wired: why is in Problems.": "{count} bağlantı kablolanamadı: nedenleri Sorunlar'da.",
    "perfboard, stripboard, move to, take to, transfer": "perfboard, delikli kart, şerit kart, taşı, aktar, geçir",
    "No part in the Library matches that.": "Kütüphanede buna uyan bir parça yok.",
    "Next Problem": "Sonraki Sorun",
    "Wire the connections that are left, as Next does on Wiring.": "Kalan bağlantıları kablolar; Kablolama adımında Sonraki düğmesinin yaptığı gibi.",
    "&Go to It": "&Oraya Git",
    "Auto-wire Its &Connections": "&Bağlantılarını Otomatik Kablola",
    "Auto-wire {count} Connection": "{count} Bağlantıyı Otomatik Kablola",
    "Auto-wire {count} Connections": "{count} Bağlantıyı Otomatik Kablola",
    "Nothing in the list to go to.": "Listede gidilecek bir şey yok.",
    "Solderless breadboard": "Lehimsiz breadboard",
    "Solderless breadboard, wide channel (ESP32 / modules)": "Lehimsiz breadboard, geniş oluklu (ESP32 / modüller)",
    "As the material is sold": "Malzemenin satıldığı gibi",
    "&Design the Board…": "Kartı Tas&arla…",
    "Start from a board you can buy -- green with an edge connector, brown phenolic -- and change its size, pads, holes, printing and colour, seen as you go.": (
        "Satın alabileceğiniz bir karttan başlayın -- kenar konnektörlü yeşil, kahverengi fenolik -- ve ölçüsünü, pedlerini, deliklerini, yazılarını ve rengini görerek değiştirin."
    ),
    "Design the Board": "Kartı Tasarla",
    "Board families": "Kart aileleri",
    "A name for this board, to save it as your own": "Kendi kartınız olarak kaydetmek için bir ad",
    "Save as My Board…": "Kendi Kartım Olarak Kaydet…",
    "Stock size": "Hazır ölçü",
    "Size in mm": "Ölçü (mm)",
    "Grid and pads": "Izgara ve pedler",
    "Pitch": "Aralık",
    "Pad diameter": "Ped çapı",
    "Drill": "Delik çapı",
    "Edge connector along two edges": "İki kenar boyunca kenar konnektörü",
    "Edges": "Kenarlar",
    "Shape": "Şekil",
    "Width": "Genişlik",
    "Mounting holes": "Montaj delikleri",
    "A hole in each corner": "Her köşede bir delik",
    "Diameter": "Çap",
    "Screw head": "Vida başı",
    "Legend and text": "Numaralandırma ve yazılar",
    "Letters": "Harfler",
    "Numbers": "Sayılar",
    "Printed on it": "Üzerinde yazan",
    "Mask": "Maske",
    "Pad finish": "Ped kaplaması",
    "Your own size": "Kendi ölçünüz",
    "no edge connector": "kenar konnektörü yok",
    "Made from {template}: the size in centimetres, as the board prints it.": (
        "{template} kalıbından: ölçü santimetre olarak, kartın bastığı gibi."
    ),
    "Pad per hole": "Delik başına ped",
    "Solderable breadboard": "Lehimlenebilir breadboard",
    "The short edges": "Kısa kenarlar",
    "The long edges": "Uzun kenarlar",
    "Rounded": "Yuvarlatılmış",
    "Oblong": "Oval",
    "Square": "Kare",
    "Along the top": "Üstte",
    "Along the bottom": "Altta",
    "Top and bottom": "Üstte ve altta",
    "Not printed": "Basılmamış",
    "Down the left": "Solda",
    "Down the right": "Sağda",
    "Down both sides": "İki yanda",
    "Green": "Yeşil",
    "No mask": "Maskesiz",
    "Tinned (HASL)": "Kalaylı (HASL)",
    "Tinned, lead-free": "Kalaylı, kurşunsuz",
    "Bare copper": "Çıplak bakır",
    "Gold (ENIG)": "Altın (ENIG)",
    "Green double-sided (FR-4, tinned)": "Yeşil çift yüzlü (FR-4, kalaylı)",
    "Phenolic single-sided (bare copper)": "Pertinaks tek yüzlü (çıplak bakır)",
    "&Circuit": "D&evre",
    "&Board": "Ka&rt",
    "&Export": "Dışa Ak&tar",
    "Sho&w on the Board": "Kartta &Göster",
    "&Build Guide…": "Montaj &Rehberi…",
    "&Schematic…": "Ş&ema…",
    "1:1 &PDF (component side + solder side)…": "1:1 &PDF (parça + lehim yüzü)…",
    "Board Ima&ge (PNG)…": "K&art Resmi (PNG)…",
    "3D S&napshot…": "3D &Görüntü…",
    "3D &Model (STEP)…": "3D &Model (STEP)…",
    # -- file ----------------------------------------------------------------
    "&New Board": "&Yeni Kart",
    "New Board from This &Design…": "Bu Tasarımdan Yeni Kart &Oluştur…",
    "The same circuit on a board with nothing on it yet — how a design tried on a breadboard goes on to perfboard. The board it is on now, and its file, stay exactly as they are.":
        "Aynı devre, üzerinde henüz hiçbir şey olmayan bir kartta — breadboard'da denenen bir tasarım perfboard'a böyle geçer. Şimdiki kart ve dosyası olduğu gibi kalır.",
    "There is no circuit here to take to another board.": "Burada başka bir karta taşınacak bir devre yok.",
    "Same &Layout on a Solderable Breadboard…": "Aynı Yerleşimle &Lehimlenebilir Breadboard'a…",
    "Every part and every jumper on the same holes of a solderable breadboard, as a new document — how a circuit that works on the breadboard is made permanent. The breadboard and its file stay exactly as they are.":
        "Her parça ve her jumper, lehimlenebilir bir breadboard'un aynı deliklerinde, yeni bir belge olarak — breadboard'da çalışan bir devre böyle kalıcı hâle getirilir. Breadboard ve dosyası olduğu gibi kalır.",
    "Only a solderless breadboard's layout moves to a solderable one.": "Yalnızca lehimsiz bir breadboard'un yerleşimi lehimlenebilir bir karta taşınır.",
    "The same layout on a solderable breadboard: {parts} and {wires}, each on the holes it had.": "Aynı yerleşim lehimlenebilir bir breadboard'da: {parts} ve {wires}, her biri eski deliklerinde.",
    "{count} part waiting in the design: choose the board it goes on.": (
        "Tasarımda {count} parça bekliyor: hangi karta gideceğini seçin."
    ),
    "{count} parts waiting in the design: choose the board they go on.": (
        "Tasarımda {count} parça bekliyor: hangi karta gideceklerini seçin."
    ),
    "&Open…": "&Aç…",
    "&Save": "&Kaydet",
    "Save &As…": "&Farklı Kaydet…",
    "Reload from Dis&k": "Diskten Ye&niden Yükle",
    "Reload from disk?": "Diskten yeniden yüklensin mi?",
    # Ayar&ları, not &Ayarları: "&Aç…" already claims A in this menu, and two items with
    # the same accelerator means one of them cannot be reached from the keyboard at all.
    "Board &Features…": "Kart &Öğeleri…",
    "Open Recen&t": "&Son Kullanılanlar",
    "(nothing yet)": "(henüz yok)",
    "&Clear List": "Listeyi &Temizle",
    "&Import from KiCad…": "KiCad'den &İçe Aktar…",
    # Ş rather than S: "&Son Kullanılanlar" has S in this menu, and Turkish treats the two
    # as different letters -- which is exactly what makes it a free accelerator here.
    "Write the circuit as a sheet: SVG to embed or edit, PDF to print, PNG to "
    "paste into a message asking somebody what is wrong with it.": (
        "Devreyi bir sayfa olarak yazın: gömmek ya da düzenlemek için SVG, basmak için "
        "PDF, birine neyin yanlış olduğunu sormak üzere mesaja yapıştırmak için PNG."
    ),
    "Write the board as solids for a mechanical CAD program: the board with its holes "
    "and every part as the room it takes, named by its reference — to draw the "
    "enclosure round.": (
        "Kartı mekanik bir CAD programı için katı olarak yazın: delikleriyle kart ve her "
        "parça kapladığı hacim olarak, referansıyla adlandırılmış — kutusunu çevresine "
        "çizmek için."
    ),
    "&Quit": "&Çıkış",
    # -- edit ----------------------------------------------------------------
    "&Undo": "&Geri Al",
    "That change is no longer the last one, so nothing was undone.": (
        "Bu değişiklik artık en son yapılan değil, bu yüzden hiçbir şey geri alınmadı."
    ),
    "&Redo": "&Yinele",
    # Kopyala takes p and Yapıştır takes r: G, Y, D, T, A, K and S are all spoken for in
    # this menu already, and an item whose accelerator is claimed cannot be reached from
    # the keyboard at all.
    "Cop&y": "Ko&pyala",
    "&Paste": "Yapıştı&r",
    "Dupl&icate": "&Çoğalt",
    "Rotate &Clockwise": "Saat Yönünde &Döndür",
    "Rotate": "Döndür",
    "Rotate Counter-clock&wise": "Saat Yönünün &Tersine Döndür",
    "&Mirror": "&Aynala",
    "Toggle &Lock": "&Kilidi Aç/Kapat",
    "&Delete": "&Sil",
    # -- draw ----------------------------------------------------------------
    "&Solder Trace": "&Lehim Yolu",
    "&Reinforced Solder Trace": "&Telli Lehim Yolu",
    "&Bare Wire": "&Çıplak Tel",
    "&Insulated Wire": "İ&zoleli Tel",
    "&Jumper Over the Parts": "Parçaların Üstünden &Jumper",
    "Join adjacent pads with solder. Orthogonal steps only — solder spans the "
    "0.6 mm gap to the next pad and not the 1.7 mm diagonal one. Click where "
    "the run starts and wherever it turns: every pad between is soldered. "
    "Enter, right-click or a double-click finishes.": (
        "Komşu pedleri lehimle birleştirir. Yalnızca düz adımlar — lehim yandaki pede olan "
        "0,6 mm boşluğu kapatır, çaprazdaki 1,7 mm boşluğu kapatmaz. Yolun başladığı ve "
        "döndüğü yerlere tıklayın: aradaki her ped lehimlenir. Enter, sağ tık ya da çift "
        "tık bitirir."
    ),
    "A solder trace laid over a tinned wire: about ten times lower resistance, and what a "
    "power or ground rail longer than five or six pads wants.": (
        "Kalaylı bir telin üzerine çekilen lehim yolu: yaklaşık on kat düşük direnç; beş "
        "altı pedden uzun bir güç ya da toprak rayının istediği de budur."
    ),
    "Tinned wire on the solder side. Cannot cross other copper. Click where it starts "
    "and wherever it turns; Enter, right-click or a double-click finishes.": (
        "Lehim yüzünde kalaylı tel. Başka bakırın üzerinden geçemez. Başladığı ve döndüğü "
        "yerlere tıklayın; Enter, sağ tık ya da çift tık bitirir."
    ),
    "May cross anything, at the cost of stripping it. Click where it starts and wherever "
    "it turns; Enter, right-click or a double-click finishes.": (
        "Her şeyin üzerinden geçebilir; bedeli uçlarını soymaktır. Başladığı ve döndüğü "
        "yerlere tıklayın; Enter, sağ tık ya da çift tık bitirir."
    ),
    "An insulated wire on the component side, hopping over everything below. It takes room "
    "the parts would use.": (
        "Parça yüzünde, alttaki her şeyin üstünden atlayan izoleli tel. Parçaların "
        "kullanacağı yeri kaplar."
    ),
    "C&ut Strip": "Şeridi &Kes",
    "Sto&p the Current Tool": "Aracı &Bırak",
    # -- nets ----------------------------------------------------------------
    # "&Net" becomes the plural "Netler": a menu named with the same word in both
    # languages would be an untranslated entry, which the catalogue tests refuse.
    "&Connect Two Pins": "&İki Pini Bağla",
    "&New Net…": "&Yeni Net…",
    "&Add Pins to Net": "Nete &Pin Ekle",
    "&Finish Adding Pins": "Pin Eklemeyi &Bitir",
    "&Edit Net…": "Neti &Düzenle…",
    "&Disconnect Selected Pins": "Seçili Pinleri &Ayır",
    "De&lete Net": "Neti Si&l",
    "Delete net": "Neti sil",
    "Name": "Ad",
    "Class": "Sınıf",
    "Signal": "Sinyal",
    "Ground — wired first, and wants a rail": "Toprak — önce kablolanır, ray ister",
    "Power — wired after ground, same reason": "Güç — topraktan sonra kablolanır, aynı "
                                                "sebeple",
    "Current": "Akım",
    "Voltage": "Gerilim",
    "not stated": "belirtilmedi",
    "state a voltage": "gerilim belirtin",
    # -- place and route -----------------------------------------------------
    "&Rearrange Parts": "Parçaları Yeniden &Diz",
    "&Try Another Arrangement": "&Başka Bir Yerleşim Dene",
    "&Auto-wire Everything": "Hepsini &Otomatik Kablola",
    "Auto-wire the S&election": "&Seçileni Otomatik Kablola",
    "Wire Selected": "Seçileni Kablola",
    "Redo All &Wiring": "Bütün Kablolamayı &Yeniden Yap",
    "Redo Wiring of the Se&lection": "Seçilenin Kablolamasını Yeniden Y&ap",
    "Remove Ou&t-of-Date Wiring": "Eski&miş Kablolamayı Kaldır",
    "Remo&ve All Wiring…": "Bütün Kablolamayı Kal&dır…",
    "Take up all wiring on the board's nets, leaving hand-drawn copper with no net "
    "untouched. Asked first; one Ctrl+Z puts it back.": (
        "Karttaki netlerin bütün kablolamasını kaldırır; netsiz elle çizilmiş bakıra "
        "dokunmaz. Önce onay ister; tek Ctrl+Z geri getirir."
    ),
    "There is no wiring to remove.": "Kaldırılacak kablolama yok.",
    "Remove all wiring?": "Bütün kablolama kaldırılsın mı?",
    "Remove All Wiring": "Bütün Kablolamayı Kaldır",
    "{count} conductor on the board's nets will be removed. Hand-drawn copper with no "
    "net assigned is left alone.": (
        "Karttaki netlere ait {count} iletken kaldırılacak. Neti olmayan elle çizilmiş "
        "bakıra dokunulmayacak."
    ),
    "{count} conductors on the board's nets will be removed. Hand-drawn copper with no "
    "net assigned is left alone.": (
        "Karttaki netlere ait {count} iletken kaldırılacak. Neti olmayan elle çizilmiş "
        "bakıra dokunulmayacak."
    ),
    "Removed all wiring · Ctrl+Z brings it back": (
        "Bütün kablolama kaldırıldı · Ctrl+Z ile geri getirebilirsiniz"
    ),
    "Wiring St&yle": "Kablolama Ta&rzı",
    "&Try each and keep the best": "&Hepsini dene, en iyisini tut",
    "&Solder trace where possible": "Mümkün olan her yerde &lehim yolu",
    "&Balanced": "&Dengeli",
    "&Wire where possible": "Mümkün olan her yerde &tel",
    "Bend component &legs where possible": "Mümkün olan her yerde &bacak bük",
    "Wire the board once with every style, measure what each would cost to build — traces, "
    "wires, wire length, bridging risk — and keep the best. Takes about as long as wiring "
    "it twice; the comparison is reported.": (
        "Kartı her tarzla bir kez kablolar, her birinin yapım maliyetini ölçer — lehim "
        "yolları, teller, tel uzunluğu, köprüleme riski — ve en iyisini tutar. İki sıradan "
        "kablolama kadar sürer; karşılaştırma raporlanır."
    ),
    "Every connection a solder trace can make, IS one — wire only where a trace physically "
    "cannot get there. A short jumper carries a run over anything it must cross. On the "
    "NE555 example: all 14 connections, not one wire.": (
        "Bir lehim yolunun yapabildiği her bağlantı lehim yolu olur — tel yalnızca lehim "
        "yolunun fiziksel olarak ulaşamadığı yerde. Kesmesi gereken her şeyin üzerinden "
        "kısa bir atlama teli geçirir. NE555 örneğinde: 14 bağlantının hepsi, tek tel yok."
    ),
    "No commitment: weigh each kind of connection on its own cost and take the cheapest "
    "each time. The default. On a populated board this comes out as wire far more often "
    "than people expect.": (
        "Bağlılık yok: her bağlantı türü kendi maliyetiyle tartılır ve her seferinde en "
        "ucuzu alınır. Varsayılan budur. Dolu bir kartta beklenenden çok daha sık tel "
        "çıkar."
    ),
    "For anyone assembling with wire: every connection a wire can make is a "
    "wire, including the rails. Solder only where a wire cannot reach.": (
        "Telle kuranlar için: bir telin yapabildiği her bağlantı tel olur, raylar dahil. "
        "Lehim yalnızca telin ulaşamadığı yerde."
    ),
    "Fold a component's own leg to a nearby hole first, then solder, then wire. "
    "The cheapest connection there is — no wire to cut, and already soldered "
    "at one end.": (
        "Önce parçanın kendi bacağını yakındaki bir deliğe bükün, sonra lehim, sonra tel. "
        "Olabilecek en ucuz bağlantı — kesilecek tel yok, bir ucu zaten lehimli."
    ),
    "Wiring style": "Kablolama tarzı",
    "applies the next time you auto-wire": "bir sonraki otomatik kablolamada geçerli olur",
    "Wire S&hape": "Tel Şekl&i",
    "Wire shape": "Tel şekli",
    "&Straight (no bends)": "&Düz (kıvrımsız)",
    "Straight or single &L-bend (max 1 bend)": "Düz veya tek &L-kıvrımı (en fazla 1 kıvrım)",
    "Along the &grid (multi-bend)": "&Izgara boyunca (çok kıvrımlı)",
    "How auto-wire shapes each wire: completely straight (0 bends), at most one 90° L-bend for stiff solid-core wire (no zigzags), or multi-bend along the grid.": (
        "Otomatik kablolamanın telleri nasıl şekillendireceği: tamamen düz (0 kıvrım), sert tek damarlı tel için en fazla bir 90° L-kıvrımı (zikzaksız) veya ızgara boyunca çok kıvrımlı."
    ),
    "One straight run from pad to pad with zero bends — best for pre-cut straight jumpers or flexible hookup wire pulled point to point.": (
        "Lehim noktasından diğerine sıfır kıvrımlı tek düz tel — hazır düz jumper'lar veya uçtan uca çekilen esnek kablolar için en uygunu."
    ),
    "Straight along a row or column, or at most one 90° L-bend — never produces multi-bend zigzags. Ideal for stiff solid-core wire.": (
        "Satır veya sütun boyunca düz ya da en fazla tek bir 90° L-kıvrımı — asla çok kıvrımlı zikzak üretmez. Sert tek damarlı tel için idealdir."
    ),
    "Route wires square to the grid with two or more bends when needed to step around pads and components — best for flexible wire.": (
        "Gerektiğinde pedlerin ve parçaların etrafından dolanmak için ızgaraya dik iki veya daha fazla kıvrımla tel çeker — esnek kablo için en uygunu."
    ),
    "Wire on Both &Faces": "İki Y&üzde Kablola",
    "Wire on Both Faces laid nothing on the component side, where no net came out "
    "shorter: a net's Face set to Component Side puts it there": (
        "İki Yüzde Kablola parça yüzüne hiçbir şey döşemedi, orada daha kısa çıkan net "
        "olmadı: bir netin Yüzünü Parça Yüzü yapmak onu oraya koyar"
    ),
    "{count} via": "{count} via",
    "{count} vias": "{count} via",
    "Via": "Via",
    "Joins the other face at {holes}": "{holes} deliğinde öbür yüze bağlanır",
    "Joins the other face at the holes {holes}": "{holes} deliklerinde öbür yüze bağlanır",
    "Every net may use the component side too, changing face through a pad with no pin where that is shorter. Off, the wiring stays on the solder side, except a net whose Face is the component side.": (
        "Her net parça yüzünü de kullanabilir; daha kısaysa pimsiz bir pedden yüz "
        "değiştirir. Kapalıyken kablolama lehim yüzünde kalır; Yüzü parça yüzü olan netler "
        "bunun dışındadır."
    ),
    "This board has no copper on the component side.": "Bu kartın parça yüzünde bakır yok.",
    "When a Trace Must &Cross": "Lehim Yolu Kesi&şirse",
    "When a trace must cross": "Lehim yolu kesişirse",
    "&Hop over it with a short jumper": "Kısa bir &atlama teliyle üstünden geç",
    "Make the whole connection one &wire": "Bağlantının tamamını tek bir &tel yap",
    "&Never use wire; leave it unwired": "&Hiç tel kullanma; kablolanmadan bırak",
    "Solder trace as far as it goes, and one short insulated jumper over each "
    "thing it may not cross — what somebody building by hand does. Most of the "
    "run is solder and only the crossing costs a piece of wire. The default.": (
        "Lehim yolu gidebildiği yere kadar gider, geçemeyeceği her şeyin üstünden de "
        "kısa bir izoleli atlama teli geçer — elle kart yapan birinin yaptığı gibi. "
        "Yolun çoğu lehimdir, yalnızca kesişme bir parça tele mal olur. Varsayılan."
    ),
    "A connection that has to cross something becomes one insulated wire from "
    "end to end, for anybody who would rather run one clean wire than solder up "
    "to a jumper.": (
        "Bir şeyin üstünden geçmesi gereken bağlantı baştan sona tek bir izoleli tel "
        "olur; bir atlama teline kadar lehim çekmektense tek temiz bir tel döşemeyi "
        "tercih eden için."
    ),
    "No wire of any kind, whichever wiring style is chosen: solder traces only. A "
    "connection a trace cannot make is left unwired and named, rather than made with wire "
    "you did not ask for. On a crowded board that can be several, and moving parts is "
    "usually the answer.": (
        "Kablolama tarzı ne olursa olsun hiçbir türde tel yok: yalnızca lehim yolu. Bir "
        "yolun yapamadığı bağlantı, istemediğiniz bir telle yapılmak yerine kablolanmadan "
        "bırakılır ve adıyla bildirilir. Kalabalık bir kartta bunlar birkaç tane olabilir; "
        "çözüm çoğu zaman parçaları taşımaktır."
    ),
    "on": "açık",
    "off": "kapalı",
    # -- view ----------------------------------------------------------------
    "Flip Board (component side / solder side)": "Kartı Çevir (parça yüzü / lehim yüzü)",
    "&Fit Board": "Karta &Sığdır",
    "&Zoom In": "&Yakınlaştır",
    "Zoom &Out": "&Uzaklaştır",
    "Show &Missing Connections": "Eksik &Bağlantıları Göster",
    "Show Hole &Addresses": "Delik &Adreslerini Göster",
    "&Copper on the Far Side": "Karşı &Yüzdeki Bakır",
    "&Net Names on Wires": "Kablolarda &Net Adları",
    "Parts &Off the Board": "Kart &Dışındaki Parçalar",
    "Draw what each part on wires or on a cable is — the battery, the display, "
    "the button — at its own size beside the board, its wires running to it. "
    "Drag one to put it somewhere else. The screen only: prints and exports "
    "show the board alone.": (
        "Tellerle ya da kabloyla bağlanan her parçayı — pili, ekranı, butonu — kendi "
        "boyutunda kartın yanında, telleri ona uzanarak çizer. Başka bir yere koymak için "
        "sürükleyin. Yalnızca ekranda: baskılar ve dışa aktarmalar yalnızca kartı gösterir."
    ),
    "Write each net's name on its wires and solder runs: once per net with the board in "
    "view, on every long run zoomed in. Never on the far face's copper.": (
        "Her netin adını kablolarının ve lehim yollarının üzerine yazar: kart ekrana "
        "sığarken her nete bir kez, yakınlaştırınca her uzun düz parçaya. Karşı yüzdeki "
        "bakırın üzerine hiç yazmaz."
    ),
    "Both Faces": "İki Yüz",
    "This Face": "Bu Yüz",
    "The copper on the far face is drawn through the board, dimmed.": (
        "Karşı yüzdeki bakır kartın içinden, soluk olarak çizilir."
    ),
    "Only the face in front. A selected wire or a lit net's copper still shows from the far "
    "face.": (
        "Yalnızca öndeki yüz. Seçili bir tel ya da vurgulanan bir netin bakırı karşı yüzden "
        "yine görünür."
    ),
    "Measure &Distance": "&Mesafe Ölç",
    "&Go to Part…": "Parçaya G&it…",
    "Filter parts…  (R37, 10k, TO-220, C7)": "Parçaları süz…  (R37, 10k, TO-220, C7)",
    "Show &3D View": "&3D Görünümü Göster",
    # Ca&mera, not &Camera: "Board &Colour" has C in the same menu.
    "Reset 3D Ca&mera": "3D K&amerayı Sıfırla",
    # Par&çaları / Parça &Listesini / &Netleri / L&VS: ç, L, N and V are the free letters
    # in the Turkish View menu, where S, Y, U, B, D, T, M, G, K, R and Ş are all spoken
    # for and P went to "&Patlatılmış Görünüm". The library takes ç, the Part List L; the
    # English Part List has no letter at all, every one of its own being taken.
    "Show &Library": "Kütüp&haneyi Göster",
    "Show &Nets": "&Netleri Göster",
    "Show P&arts": "Par&çaları Göster",
    "Show Part Val&ues": "Parça De&ğerlerini Göster",
    "Print each part's value after its reference — 4k7, 100n, 1N4148 — on the board and on "
    "the 1:1 print, to check the board against the build at a glance.": (
        "Her parçanın değerini referansının yanına yazar — 4k7, 100n, 1N4148 — kartta ve 1:1 "
        "baskıda; kartı bir bakışta montajla karşılaştırmak için."
    ),
    "Show &Problems": "Sorunlar&ı Göster",
    "Board &Colour": "Kart R&engi",
    "As the &Board Says": "&Kartın Kendi Rengi",
    "Green (FR-4)": "Yeşil (FR-4)",
    "Blue": "Mavi",
    "Black": "Siyah",
    "Red": "Kırmızı",
    "Purple": "Mor",
    "White": "Beyaz",
    "Orange (phenolic)": "Turuncu (pertinaks)",
    "&Keyboard Shortcuts…": "&Klavye Kısayolları…",
    "Check for &Updates…": "&Güncellemeleri Denetle…",
    "Check Automatically at &Startup": "Açılışta Otomatik &Denetle",
    "&About Perfboard Studio": "Perfboard Studio &Hakkında",
    # -- the update check (updater.py), from "is there one?" to "here is the file" ---
    "Ask GitHub whether a newer release has been published.":
        "GitHub'a sorar: daha yeni bir sürüm yayınlanmış mı?",
    "Look once a day, as the window opens. Nothing is downloaded or installed "
    "without you asking for it.":
        "Günde bir kez, pencere açılırken bakar. Siz istemeden hiçbir şey indirilmez, "
        "hiçbir şey kurulmaz.",
    "Check for updates?": "Güncellemeler denetlensin mi?",
    "Should Perfboard Studio look for new versions?": "Perfboard Studio yeni sürümlere baksın mı?",
    "It would ask GitHub once a day, as the window opens, and tell you when a "
    "newer release exists. Nothing is downloaded or installed without you "
    "asking for it. Either answer can be changed in the Help menu.":
        "Günde bir kez, pencere açılırken GitHub'a sorar ve daha yeni bir sürüm varsa "
        "size söyler. Siz istemeden hiçbir şey indirilmez, hiçbir şey kurulmaz. İki "
        "yanıt da Yardım menüsünden değiştirilebilir.",
    "Check for Updates": "Güncellemeleri Denetle",
    "Do Not Check": "Denetleme",
    "Checking for updates…": "Güncellemeler denetleniyor…",
    "Perfboard Studio {version} is the newest release.":
        "En yeni sürüm zaten bu: Perfboard Studio {version}.",
    "Could not check for updates: {reason}": "Güncellemeler denetlenemedi: {reason}",
    "Perfboard Studio {new} is available — you have {old}.":
        "Perfboard Studio {new} çıktı — sizde {old} var.",
    "Download": "İndir",
    "Fetch the installer into your Downloads folder and check it arrived intact.":
        "Kurulum dosyasını İndirilenler klasörüne indirir ve eksiksiz geldiğini doğrular.",
    "Open the Download Page": "İndirme Sayfasını Aç",
    "There is no installer for this build. If you installed with pip, the "
    "update is “pip install -U perfboard-studio”; the release page carries "
    "everything else.": (
        "Bu yapı için kurulum dosyası yok. pip ile kurduysanız güncelleme "
        "“pip install -U perfboard-studio”; geri kalan her şey sürüm sayfasında."
    ),
    "What Changed": "Ne Değişti",
    "Read what this release changes.": "Bu sürümün neleri değiştirdiğini okuyun.",
    "What Changed in {version}": "{version} sürümünde ne değişti",
    "This release carries no notes.": "Bu sürümün notu yok.",
    "Open on GitHub": "GitHub'da Aç",
    "Open this release's page in your browser.":
        "Bu sürümün sayfasını tarayıcınızda açar.",
    "Install and Restart": "Kur ve Yeniden Başlat",
    "Update {version}": "Güncelleme {version}",
    "Perfboard Studio {version} is available. Click to read what changed.":
        "Perfboard Studio {version} çıktı. Neler değiştiğini okumak için tıklayın.",
    "Close this window (asking about unsaved work), run the installer — Windows "
    "asks for permission — and open the new version.":
        "Bu pencereyi kapatır (kaydedilmemiş iş varsa sorar), kurulum dosyasını "
        "çalıştırır — Windows izin ister — ve yeni sürümü açar.",
    "The update is downloaded and its checksum matched.":
        "Güncelleme indirildi ve sağlama toplamı tuttu.",
    "Install and Restart closes this window, asking about unsaved work, runs "
    "the installer and opens the new version.":
        "Kur ve Yeniden Başlat bu pencereyi kapatır, kaydedilmemiş iş varsa sorar, "
        "kurulum dosyasını çalıştırır ve yeni sürümü açar.",
    "The update was not installed.": "Güncelleme kurulmadı.",
    "The installer is no longer where it was saved.":
        "Kurulum dosyası kaydedildiği yerde artık yok.",
    "Could not read the installer: {error}": "Kurulum dosyası okunamadı: {error}",
    "The installer changed after it was checked, so it was deleted and "
    "nothing was installed.":
        "Kurulum dosyası denetlendikten sonra değişmiş, o yüzden silindi ve hiçbir "
        "şey kurulmadı.",
    "Windows did not give permission, so nothing was installed.":
        "Windows izin vermedi, o yüzden hiçbir şey kurulmadı.",
    "The installer could not be started: {error}":
        "Kurulum dosyası başlatılamadı: {error}",
    "The installer's signature could not be checked: {error}":
        "Kurulum dosyasının imzası denetlenemedi: {error}",
    "The installer is not signed, so it was deleted and nothing was installed.":
        "Kurulum dosyası imzalı değil, o yüzden silindi ve hiçbir şey kurulmadı.",
    "The installer is signed by {signer}, not by this program's publisher, so it "
    "was deleted and nothing was installed.":
        "Kurulum dosyasını bu programın yayıncısı değil {signer} imzalamış, o yüzden "
        "silindi ve hiçbir şey kurulmadı.",
    "The installer's signature does not hold, so it was deleted and nothing was installed.":
        "Kurulum dosyasının imzası geçerli değil, o yüzden silindi ve hiçbir şey kurulmadı.",
    "Show the File": "Dosyayı Göster",
    "Open the folder the installer was saved in.":
        "Kurulum dosyasının kaydedildiği klasörü açar.",
    "Hide": "Gizle",
    "Stop mentioning this version. The next one will still be announced when "
    "it is released.":
        "Bu sürümü bir daha anmaz. Bir sonraki çıktığında yine haber verilir.",
    "Downloading… {done:.0f} of {all:.0f} MB": "İndiriliyor… {done:.0f} / {all:.0f} MB",
    "Downloading… {done:.0f} MB": "İndiriliyor… {done:.0f} MB",
    "{speed:.1f} MB/s": "{speed:.1f} MB/sn",
    "{speed:.0f} MB/s": "{speed:.0f} MB/sn",
    "{percent}%": "%{percent}",
    "{seconds} s left": "{seconds} sn kaldı",
    "{minutes} min left": "{minutes} dk kaldı",
    "Downloaded to {path}": "Şuraya indirildi: {path}",
    "Its checksum matched. Close Perfboard Studio before you run it.":
        "Sağlama toplamı tuttu. Çalıştırmadan önce Perfboard Studio'yu kapatın.",
    "This release published no checksum, so the file was not verified.":
        "Bu sürüm sağlama toplamı yayınlamamış, dosya doğrulanamadı.",
    "The update could not be downloaded.": "Güncelleme indirilemedi.",
    "The download did not match its published checksum, so it was deleted.":
        "İndirilen dosya yayınlanan sağlama toplamıyla uyuşmadı, o yüzden silindi.",
    "The download could not be saved.": "İndirilen dosya kaydedilemedi.",
    # -- the shortcut card, the mode banner and the empty-board guidance -------
    "Keyboard Shortcuts": "Klavye Kısayolları",
    "Action": "Eylem",
    "Shortcut": "Kısayol",
    "On the board": "Kart üzerinde",
    "⌀{drill} mm, {head} mm head": "⌀{drill} mm, {head} mm vida başı",
    "Nothing is drilled into a solderless breadboard.": "Lehimsiz bir breadboard'a delik açılmaz.",
    "A breadboard's edges are its rails, not fingers.": "Breadboard'un kenarlarında parmak değil, raylar var.",
    "cathode is the banded end": "katot, çizgili uçtur",
    "TO-92 legs 1-2-3 left to right, flat face towards you, legs down":
        "TO-92 bacakları soldan sağa 1-2-3, düz yüz size dönük, bacaklar aşağıda",
    "TO-220 legs 1-2-3 left to right, printed face towards you, tab behind":
        "TO-220 bacakları soldan sağa 1-2-3, yazılı yüz size dönük, metal sırt arkada",
    "Middle-drag": "Orta tuşla sürükle",
    "Pan the board": "Kartı kaydır",
    # The status bar's line of keys: a verb each.
    "Pan": "Kaydır",
    "Zoom": "Yakınlaştır",
    "Nudge": "Bir delik kaydır",
    "Select &All": "Tü&münü Seç",
    "Every part on the board, or every symbol on the sheet when the sheet has the keyboard.":
        "Karttaki bütün parçalar; klavye şemadaysa şemadaki bütün semboller.",
    "Space+drag": "Boşluk+sürükle",
    "Component Values": "Parça Değerleri",
    "As &Typed": "Yazıldığı &Gibi",
    "Every value is shown the way it was typed.": "Her değer yazıldığı gibi gösterilir.",
    "4.7k is shown as 4K7 and 2.2nF as 2n2, on the board, the schematic, the lists and the build guide. The file keeps what was typed.": (
        "4.7k yerine 4K7, 2.2nF yerine 2n2 gösterilir: kartta, şemada, listelerde ve montaj rehberinde. Dosyada yazdığınız gibi kalır."
    ),
    "How 4.7k and 2.2nF are written on the board, the schematic, the lists and the guide.": (
        "4.7k ve 2.2nF kartta, şemada, listelerde ve rehberde nasıl yazılsın."
    ),
    "Mouse Wheel": "Fare Tekerleği",
    "&Zooms": "&Yakınlaştırır",
    "&Scrolls (Ctrl+Wheel Zooms)": "&Kaydırır (Ctrl+Tekerlek yakınlaştırır)",
    "The wheel zooms about the pointer; a trackpad that says it is one pans.":
        "Tekerlek imlecin çevresinde yakınlaştırır; kendini dokunmatik yüzey olarak bildiren bir yüzey kaydırır.",
    "The wheel and two fingers on a trackpad move the board; Ctrl+wheel or a pinch zooms.":
        "Tekerlek ve dokunmatik yüzeyde iki parmak kartı kaydırır; Ctrl+tekerlek ya da sıkıştırma yakınlaştırır.",
    "Pinch, or Ctrl+wheel": "Sıkıştır ya da Ctrl+tekerlek",
    "Wheel": "Tekerlek",
    "Zoom about the pointer": "İmlecin çevresinde yakınlaştır",
    "Drag a part": "Bir parçayı sürükle",
    "Shift- or Ctrl-click": "Shift ya da Ctrl ile tıkla",
    "Add to the selection, or take out of it": "Seçime ekle ya da seçimden çıkar",
    "Move it, snapping to the nearest hole": "Taşı, en yakın deliğe oturt",
    "Arrow keys": "Ok tuşları",
    "Nudge the selected part one hole (Shift: five)": "Seçili parçayı bir delik kaydır (Shift: beş)",
    "Right-click": "Sağ tık",
    "Finish the trace or net being drawn": "Çizilmekte olan lehim yolunu ya da neti bitir",
    "Finish it without moving the pointer": "İmleci oynatmadan bitir",
    "Turn the corner of the trace being drawn the other way":
        "Çizilmekte olan yolun köşesini öbür yana çevir",
    "Leave the current mode": "Geçerli kipten çık",
    "Double-click a net": "Bir nete çift tıkla",
    "Wire just that net": "Yalnızca o neti kablola",
    "Click a problem": "Bir soruna tıkla",
    "Zoom to the holes it names": "Andığı deliklere yakınlaş",
    "Undo": "Geri Al",
    "Nothing to undo": "Geri alınacak bir şey yok",
    "Redo": "Yinele",
    "Nothing to redo": "Yinelenecek bir şey yok",
    "Placing": "Yerleştiriliyor:",
    "click a hole, Esc cancels": "bir deliğe tıklayın, Esc iptal eder",
    "{ref} in hand · {count} more to place · click a hole, Esc stops": (
        "{ref} elinizde · {count} parça daha var · bir deliğe tıklayın, Esc bırakır"
    ),
    "{ref} in hand, the last one · click a hole, Esc stops": (
        "{ref} elinizde, son parça · bir deliğe tıklayın, Esc bırakır"
    ),
    "Drawing": "Çiziliyor:",
    "click both ends or drag from one to the other, Esc cancels": (
        "iki ucu da tıklayın ya da birinden ötekine sürükleyin, Esc iptal eder"
    ),
    "click where it turns or drag pad to pad, Enter or right-click finishes, / flips the corner, Esc cancels": (
        "döndüğü yere tıklayın ya da pedden pede sürükleyin, Enter veya sağ tık bitirir, / "
        "köşeyi çevirir, Esc iptal eder"
    ),
    "Cutting tracks": "Şerit kesiliyor",
    "click a hole, Esc ends": "bir deliğe tıklayın, Esc bitirir",
    "Measuring": "Ölçülüyor",
    "click the first hole, then the second: holes across, mm between centres, steps of "
    "solder trace": (
        "önce ilk deliğe, sonra ikinciye tıklayın: kaç delik, merkezler arası mm, kaç adım "
        "lehim yolu"
    ),
    "click the second hole": "ikinci deliğe tıklayın",
    "click two more holes to measure again": "yeniden ölçmek için iki deliğe daha tıklayın",
    "Esc ends": "Esc bitirir",
    "Adding pins to": "Pin ekleniyor:",
    "Enter or right-click finishes, Esc cancels": "Enter veya sağ tık bitirir, Esc iptal eder",
    "no pins yet": "henüz pin yok",
    "The guide has no steps yet: it is written from the parts on the board.":
        "Rehberde henüz adım yok: rehber karttaki parçalardan yazılır.",
    "{count} part in the design is not on the board yet: Place on the Board puts it there.": "Tasarımdaki {count} parça henüz kartta değil: Karta Yerleştir onu oraya koyar.",
    "{count} parts in the design are not on the board yet: Place on the Board puts them there, arranged.": "Tasarımdaki {count} parça henüz kartta değil: Karta Yerleştir onları dizerek oraya koyar.",
    "Copied {parts}, {conductors}": "{parts}, {conductors} kopyalandı",
    "{count} conductor": "{count} iletken",
    "{count} conductors": "{count} iletken",
    "{count} lead bend left behind: a bent leg belongs to a part that was not in the selection": "{count} bacak bükme geride kaldı: bükülen bacak, seçimde olmayan bir parçanın",
    "{count} lead bends left behind: a bent leg belongs to a part that was not in the selection": "{count} bacak bükme geride kaldı: bükülen bacak, seçimde olmayan bir parçanın",
    "Pasted {parts} and {conductors} at {hole}": "{parts} ve {conductors} {hole} deliğine yapıştırıldı",
    "Duplicated {parts} and {conductors} at {hole}": "{parts} ve {conductors} {hole} deliğine çoğaltıldı",
    "{count} conductor would have run off the board": "{count} iletken kartın dışına taşacaktı",
    "{count} conductors would have run off the board": "{count} iletken kartın dışına taşacaktı",
    "{ref} at {hole}": "{ref}, {hole} deliğinde",
    "untitled": "adsız",
    "{path} is a directory, not a .perf document.": "{path} bir klasör, .perf belgesi değil.",
    "Cannot open {path}: {reason}.": "{path} açılamıyor: {reason}.",
    "There is no file {path}. It may have been moved, renamed or deleted.":
        "{path} diye bir dosya yok. Taşınmış, adı değiştirilmiş ya da silinmiş olabilir.",
    "Cannot open {path}: another program has it open, or you are not allowed to read it.":
        "{path} açılamıyor: başka bir program kullanıyor ya da okuma izniniz yok.",
    "Cannot open {path}: it is not a text file.":
        "{path} açılamıyor: bu bir metin dosyası değil.",
    "{count} conductor is now out of date; Ctrl+R clears and rewires it":
        "{count} iletken eskidi; Ctrl+R temizler ve yeniden kablolar",
    "{count} conductors are now out of date; Ctrl+R clears and rewires them":
        "{count} iletken eskidi; Ctrl+R temizler ve yeniden kablolar",
    "{count} out-of-date conductor removed first": "önce {count} eskimiş iletken kaldırıldı",
    "{count} out-of-date conductors removed first": "önce {count} eskimiş iletken kaldırıldı",
    "“{style}” beat {count} other style": "“{style}” diğer {count} stilden iyi çıktı",
    "“{style}” beat {count} other styles": "“{style}” diğer {count} stilden iyi çıktı",
    "Filter nets…  (gnd, power, U1)": "Netleri süz…  (gnd, güç, U1)",
    "Filter parts…  (resistor, dip, 5mm)": "Parçaları süz…  (direnç, dip, 5mm)",
    # -- toolbar ---------------------------------------------------------------
    # Short labels for the buttons; the menus keep the full wording. Qt draws an action's
    # iconText on a toolbar and its text in a menu, so these are the only place they differ.
    "Auto-wire": "Otomatik Kablola",
    "Delete": "Sil",
    # "Flip Side" was here until the toolbar stopped making its own action for it and
    # started sharing the View menu's, whose button label is "Flip".
    "Flip": "Çevir",
    # -- the connect tool ------------------------------------------------------
    "Connecting": "Bağlanıyor",
    "click the first pin, Esc cancels": "ilk pine tıklayın, Esc iptal eder",
    "Connecting from": "Bağlantı başlangıcı:",
    "click the pin it joins, Esc cancels": "birleşeceği pine tıklayın, Esc iptal eder",
    # -- docks ---------------------------------------------------------------
    "Library": "Kütüphane",
    "Nets": "Netler",
    "Parts": "Parçalar",
    "3D View": "3D Görünüm",
    "Problems": "Sorunlar",
    # -- dialogs -------------------------------------------------------------
    "Rows": "Satır",
    "Material": "Malzeme",
    # -- board setup: which kind of board this is -----------------------------
    "Strips run": "Şeritler",
    # -- board setup: the sizes you can buy -----------------------------------
    "Board": "Kart",
    # -- board setup: pad shape and the printed legend ------------------------
    "Pad shape": "Ped şekli",
    "Pad length": "Ped uzunluğu",
    "Long axis": "Uzun eksen",
    "Round": "Yuvarlak",
    "Oblong — solder bridges easily along the long axis": (
        "Oval — lehim uzun eksen boyunca kolayca köprü yapar"
    ),
    "Down a column": "Sütun boyunca",
    "Along a row": "Satır boyunca",
    "Row digits": "Satır basamağı",
    "Columns printed as": "Sütunlarda basılı",
    "Rows printed as": "Satırlarda basılı",
    "Use printed numbering as hole addresses": "Basılı numaralandırmayı delik adresi olarak kullan",
    "Make the rulers, status bar, DRC messages and build guide speak the board's printed numbering (for example A1–L46) instead of A1–AT12. Works only when every hole has a unique printed label.": (
        "Cetvellerin, durum çubuğunun, DRC mesajlarının ve montaj rehberinin A1–AT12 yerine "
        "kartın basılı numaralandırmasını (örneğin A1–L46) kullanmasını sağlar. Yalnızca her "
        "deliğin benzersiz bir basılı etiketi olduğunda çalışır."
    ),
    "marked every": "işaret aralığı",
    "digits": "basamak",
    "What the board prints along its columns when that is not the addresses: runs of "
    "letters or of numbers from the first hole on. A-Z, A-P is A to Z and then A to P "
    "again. Left empty, the board prints the addresses.": (
        "Kart sütunlar boyunca adresleri değil de kendi numaralandırmasını basıyorsa o: "
        "ilk delikten itibaren harf ya da sayı dizileri. A-Z, A-P: önce A–Z, sonra "
        "yeniden A–P. Boş bırakılırsa kart adresleri basar."
    ),
    "What the board prints down its rows when that is not the addresses: runs of "
    "letters or of numbers from the first hole on. A-Z, 1-4 is A to Z and then 1 to 4. "
    "Left empty, the board prints the row numbers.": (
        "Kart satırlar boyunca adresleri değil de kendi numaralandırmasını basıyorsa o: "
        "ilk delikten itibaren harf ya da sayı dizileri. A-Z, 1-4: önce A–Z, sonra 1–4. "
        "Boş bırakılırsa kart satır numaralarını basar."
    ),
    "Only every Nth hole carries a label: 5 is a board numbered 05, 10, 15 and so on.": (
        "Yalnızca her N. delikte bir etiket var: 5, kartın 05, 10, 15 diye numaralandığı "
        "demek."
    ),
    "Numbers are padded to this many digits: 2 prints 5 as 05. Letters never are.": (
        "Sayılar bu kadar basamağa tamamlanır: 2 ile 5, 05 olarak basılır. Harfler "
        "tamamlanmaz."
    ),
    "{hole}, printed {printed}": "{hole}, kartta {printed} yazar",
    '2 prints row 7 as "07", the way most such boards do.': (
        '2, 7. satırı "07" olarak basar; bu kartların çoğu böyle yapar.'
    ),
    # -- board features: mounting holes and edge connectors -------------------
    "Where": "Yer",
    "Size": "Ölçü",
    "Remove": "Kaldır",
    "Mounting hole": "Montaj deliği",
    "Edge connector": "Kenar konnektörü",
    "Hole diameter": "Delik çapı",
    "How many holes in from each corner; 0 uses the corner hole itself.": (
        "Her köşeden kaç delik içeride; 0, köşe deliğinin kendisini kullanır."
    ),
    "Add Corner Holes": "Köşe Delikleri Ekle",
    "Add Edge Connector": "Kenar Konnektörü Ekle",
    "Edge": "Kenar",
    "Top": "Üst",
    "Bottom": "Alt",
    "Left": "Sol",
    "Right": "Sağ",
    "First hole": "İlk delik",
    "Fingers": "Parmak sayısı",
    "That inset does not fit on this board.": "Bu kaçıklık bu karta sığmıyor.",
    "E&xploded View": "&Patlatılmış Görünüm",
    "Play": "Oynat",
    "Pause": "Duraklat",
    "Play the build from here, one step at a time.": (
        "Montajı buradan itibaren adım adım oynatır."
    ),
    "Drag back to see the board part-way through the build.": (
        "Geriye sürükleyerek kartın montajın ortasındaki hâlini görün."
    ),
    "Back one step. The left arrow key does the same while the 3D view has the focus.": (
        "Bir adım geri. 3D görünüm odaktayken sol ok tuşu da aynısını yapar."
    ),
    "Forward one step. The right arrow key does the same while the 3D view has the focus.": (
        "Bir adım ileri. 3D görünüm odaktayken sağ ok tuşu da aynısını yapar."
    ),
    "Finished board": "Bitmiş kart",
    "Bare board": "Boş kart",
    "Lift every part off the board, with a line down to the holes it goes in.": (
        "Her parçayı karttan kaldırır; girdiği deliklere inen bir çizgi ile birlikte."
    ),
    "Height limit": "Yükseklik sınırı",
    "No limit": "Sınırsız",
    "Clear height inside the case, above the board. Taller parts are reported by DRC.": (
        "Kutunun içinde, kartın üstünde kalan net yükseklik. "
        "Daha yüksek parçaları DRC bildirir."
    ),
    "Unsaved changes": "Kaydedilmemiş değişiklikler",
    "Open failed": "Açılamadı",
    "it is open in another program. Close it there and try again":
        "dosya başka bir programda açık. Orada kapatıp yeniden deneyin",
    "it is open in another program, or this folder may not be written to":
        "dosya başka bir programda açık ya da bu klasöre yazma izniniz yok",
    "the disk is full":
        "disk dolu",
    "the file or its folder is not there any more":
        "dosya ya da klasörü artık yerinde değil",
    "the disk is read-only":
        "disk salt okunur",
    "If you have another copy of it, open that one.":
        "Başka bir kopyası varsa onu açın.",
    "The file {name} is empty.":
        "{name} dosyası boş.",
    "The file {name} was saved by a newer version of Perfboard Studio. Update Perfboard Studio to open it.":
        "{name} dosyası Perfboard Studio'nun daha yeni bir sürümüyle kaydedilmiş. Açmak için Perfboard Studio'yu güncelleyin.",
    "The file {name} is damaged, or part of it is missing.":
        "{name} dosyası bozulmuş ya da bir bölümü eksik.",
    "The file {name} is not a Perfboard Studio board.":
        "{name} bir Perfboard Studio kartı değil.",
    "The file {name} holds something that cannot be on a board, so it was not opened.":
        "{name} dosyasında bir kartta olamayacak bir şey var, bu yüzden açılmadı.",
    "Technical detail: {detail}":
        "Teknik ayrıntı: {detail}",
    "Import failed": "İçe aktarılamadı",
    "The file {name} is a KiCad board, not a circuit. Choose the schematic of the same project, the .kicad_sch file beside it.":
        "{name} bir KiCad kartı, devre değil. Aynı projenin şemasını, yanındaki .kicad_sch dosyasını seçin.",
    "Save or export it from KiCad again.":
        "KiCad'den yeniden kaydedin ya da dışa aktarın.",
    "The file {name} is not a KiCad schematic or netlist.":
        "{name} bir KiCad şeması ya da netlist'i değil.",
    "Export failed": "Dışa aktarılamadı",
    "Working": "Çalışıyor",
    "{seconds} s": "{seconds} sn",
    "Drawing the build steps…": "Montaj adımları çiziliyor…",
    # -- messages that used to be built as English f-strings -------------------
    "Esc to stop placing.": "yerleştirmeyi bitirmek için Esc.",
    "Cannot place there: {why}": "Oraya yerleştirilemez: {why}",
    "{ref} is only named by a net; edit the net to remove it.": (
        "{ref} yalnızca bir nette adı geçiyor; kaldırmak için neti düzenleyin."
    ),
    "{count} would not fit": "{count} tanesi sığmadı",
    "Ctrl+R wires it; Ctrl+Shift+A tries another arrangement.": (
        "Ctrl+R bağlantıları kurar; Ctrl+Shift+A başka bir yerleşim dener."
    ),
    "Pressing Rearrange again tries another arrangement.": (
        "Yeniden Diz'e yeniden basmak başka bir yerleşim dener."
    ),
    "Done: {what}": "Yapıldı: {what}",
    "Undone: {what}": "Geri alındı: {what}",
    "Redone: {what}": "Yinelendi: {what}",
    "Everything is wired already, so Auto-wire plans it again.": (
        "Her şey zaten kablolanmış; Otomatik Kablola hepsini yeniden planlıyor."
    ),
    "Wired again, and it came out exactly as it is. A different Wiring ▸ Wiring Style or "
    "Wiring ▸ When a Trace Must Cross gives different wiring.": (
        "Yeniden kablolandı ve tıpatıp aynısı çıktı. Farklı bir kablolama için Kablolama ▸ "
        "Kablolama Tarzı ya da Kablolama ▸ Lehim Yolu Kesişirse ayarını değiştirin."
    ),
    "This board is wired by its own planner — cuts and links on stripboard, jumpers on a "
    "breadboard — so this does not apply to it.": (
        "Bu kartı kendi planlayıcısı kurar — şeritli kartta kesim ve köprü, breadboard'da "
        "jumper — bu yüzden bu ayar ona uygulanmaz."
    ),
    "On a breadboard this shapes the jumpers: straight from clip to clip, at most one "
    "L-bend, or multi-bend along rows and columns around parts.": (
        "Breadboard'da jumper'ların biçimini belirler: klipsten klipse düz, en fazla bir "
        "L-kıvrımı veya parçaların etrafından satır ve sütunlar boyunca çok kıvrımlı."
    ),
    "Planned again, and it came out exactly as it is. "
    "Moving a part is what gives a different one.": (
        "Yeniden planlandı ve tıpatıp aynısı çıktı. Farklı bir sonucu "
        "bir parçayı taşımak verir."
    ),
    "Nothing to re-route": "Yeniden kablolanacak bir şey yok",
    "Ctrl+Z puts them back.": "Ctrl+Z geri getirir.",
    "Nothing to wire:": "Kablolanacak bir şey yok:",
    "Move or delete whatever is in the way and try again.": (
        "Yolda ne varsa taşıyın ya da silin, sonra yeniden deneyin."
    ),
    "From {pin} — click the pin it joins.": "{pin} pininden — birleşeceği pine tıklayın.",
    "Could not write the guide: {err}": "Rehber yazılamadı: {err}",
    "{name} and {count} more": "{name} ve {count} dosya daha",
    "Written to {folder}, with {count} thing it could not cover:": "{folder} klasörüne yazıldı; kapsayamadığı {count} şey var:",
    "Written to {folder}, with {count} things it could not cover:": "{folder} klasörüne yazıldı; kapsayamadığı {count} şey var:",
    "Could not write the schematic: {err}": "Şema yazılamadı: {err}",
    "Perfboard layout design, verification and a soldering guide.": (
        "Perfboard yerleşim tasarımı, doğrulama ve bir lehimleme rehberi."
    ),
    "Code: Apache-2.0 · 3D part models: CC-BY-SA 4.0, from KiCad": (
        "Kod: Apache-2.0 · 3D parça modelleri: CC-BY-SA 4.0, KiCad'den"
    ),
    "{ref} is in the design, not on the board yet.": "{ref} tasarımda var, ama henüz kartta değil.",
    "{ref} is on another board: {board}.": "{ref} başka bir kartta: {board}.",
    # The board strip and the System view (reach's words).
    "System": "Sistem",
    "+ Add Board": "+ Kart Ekle",
    "&Add Board": "Kart &Ekle",
    "Another board in this document, for a circuit built on more than one: the circuit stays "
    "one, and a cable joins a connector on one board to one on the other.": (
        "Bu belgede bir kart daha, birden çok karta kurulan bir devre için: devre tek kalır, "
        "bir kablo bir karttaki konnektörü ötekindekine bağlar."
    ),
    "second board, several boards, system": "ikinci kart, birden çok kart, sistem",
    "Click a board or a cable to see it in Properties; double-click a board to open it.":
        "Özellikler'de görmek için bir karta ya da kabloya tıklayın; açmak için bir karta "
        "çift tıklayın.",
    # Properties with System in front: the system, a board picked on it, a cable.
    "This board's name among the others: on the strip, in System, on the harness and on "
    "its build guide. Left empty, it is called by its place.":
        "Bu kartın diğerleri arasındaki adı: şeritte, Sistem'de, kablo demetinde ve kendi "
        "montaj kılavuzunda. Boş bırakılırsa sırasındaki yerle anılır.",
    "The name of the whole document: its file, its project and every board's guide.":
        "Belgenin tamamının adı: dosyası, projesi ve her kartın kılavuzu.",
    "Contents": "İçerik",
    "Add Board": "Kart Ekle",
    "Add Cable…": "Kablo Ekle…",
    "Click a board or a cable to see it here.":
        "Burada görmek için bir karta ya da kabloya tıklayın.",
    "Open": "Aç",
    "This board in front, to place and wire it.":
        "Parça yerleştirip kablolamak için bu kartı öne getirir.",
    "Remove Board": "Kartı Kaldır",
    "Take this board out of the document. Its parts go back to the design, wired as they "
    "were. A cable that reaches it has to be removed first.":
        "Bu kartı belgeden çıkarır. Parçaları bağlantıları korunarak tasarıma geri döner. "
        "Bu karta ulaşan bir kablo varsa önce o kaldırılmalıdır.",
    "What the harness and the cut list call this cable.":
        "Kablo demetinin ve kesim listesinin bu kabloya verdiği ad.",
    "Pin to pin": "Pinden pine",
    "Not given": "Verilmedi",
    "How long to cut it, end to end; the guide adds what is stripped. Not given, the guide "
    "leaves the length to you.":
        "Uçtan uca kesim uzunluğu; soyulacak kısmı kılavuz ekler. Verilmezse uzunluğu "
        "kılavuz size bırakır.",
    "Anything the builder should know about this cable.":
        "Kabloyu yapacak kişinin bilmesi gereken her şey.",
    "Remove Cable": "Kabloyu Kaldır",
    "No wires": "Tel yok",
    "{board} has nothing on it yet": "{board} üzerinde henüz bir şey yok",
    "Drag a part here from the Library or the schematic, or right-click a part on another "
    "board: Move to Board.":
        "Kütüphaneden ya da şemadan buraya bir parça sürükleyin veya başka bir karttaki bir "
        "parçaya sağ tıklayın: Karta Taşı.",
    "A cable then joins the boards: Board > Add Cable.":
        "Ardından kartları bir kablo birleştirir: Kart > Kablo Ekle.",
    "The 3D View shows the board in front.": "3D Görünüm, öndeki kartı gösterir.",
    "{count} board": "{count} kart",
    "{count} boards": "{count} kart",
    "{count} cable": "{count} kablo",
    "{count} cables": "{count} kablo",
    "{ref} is {length} mm; its ends are {span} mm apart in this row": (
        "{ref} {length} mm; bu dizilişte uçları arası {span} mm"
    ),
    # A board's own command done on one board of several (``board.on``'s undo label), and a
    # board nobody named, as the phrasebook calls it.
    "{what} on {board}": "{what} ({board})",
    # Add Cable, in reach's words.
    "Add &Cable…": "&Kablo Ekle…",
    "A cable from a connector on one board to a connector on another. Its wires are paired "
    "by net: a pin of each on the same net takes a wire, and what is not certain is left "
    "for you and said.": (
        "Bir karttaki konnektörden başka bir karttaki konnektöre giden kablo. Telleri nete "
        "göre eşlenir: iki uçta aynı nette olan pinler birer tel alır; kesin olmayan "
        "eşleşmeler size bırakılır ve söylenir."
    ),
    "harness, wire between boards, connect boards": "kablo demeti, kartlar arası tel, kartları bağla",
    "A cable joins two boards: add a board first.": "Kablo iki kartı bağlar: önce bir kart ekleyin.",
    "Add Cable": "Kablo Ekle",
    "From": "Nereden",
    "To": "Nereye",
    "Length": "Uzunluk",
    "cut to fit": "ölçüye göre",
    "Choose a connector at each end.": "Her iki uç için bir konnektör seçin.",
    "{count} wire, paired by net:": "Nete göre eşlenen {count} tel:",
    "{count} wires, paired by net:": "Nete göre eşlenen {count} tel:",
    "Not paired:": "Eşlenmeyenler:",
    "{count} pin left unpaired": "{count} pin eşlenmedi",
    "{count} pins left unpaired": "{count} pin eşlenmedi",
    "Add a board": "Kart ekle",
    "Add the board '{boardname}'": "'{boardname}' kartını ekle",
    "Name the board '{boardname}'": "Kartın adını '{boardname}' yap",
    "Unname {board}": "Kartın adını kaldır ({board})",
    "Remove the board '{board}'": "Kartı çıkar ({board})",
    "Add the cable {ref}": "{ref} kablosunu ekle",
    "Change the cable {ref}": "{ref} kablosunu değiştir",
    "Remove the cable {ref}": "{ref} kablosunu çıkar",
    "Take away the case": "Kutuyu kaldır",
    "Cas&e and Drill Template…": "Kutu ve Delme &Şablonu…",
    "The box a finished build goes in: which holes to drill for its knobs, jacks and switches, whether it all fits, and a page at true size to drill by.": "Biten devrenin gireceği kutu: potansiyometreleri, jakları ve anahtarları için hangi delikler açılacak, hepsi sığıyor mu, ve üzerinden delinecek gerçek boyutlu bir sayfa.",
    "enclosure, box, pedal, 1590B, drilling": "kutu, muhafaza, pedal, 1590B, delme",
    "No part of this circuit goes through a panel yet. Right-click a knob, a jack or a switch on the schematic and choose Mount on the Panel.": "Bu devrede henüz panelden geçen bir parça yok. Şemada bir potansiyometreye, jaka ya da anahtara sağ tıklayıp Panele Monte Et'i seçin.",
    "Find a Fault…": "Arıza Bul…",
    "For a board that is soldered and does not work: says where to measure with a multimeter, and lists what would make it read so.": "Lehimlenmiş ama çalışmayan bir kart için: multimetreyle nereyi ölçeceğinizi söyler ve ölçtüğünüz değere yol açabilecek arızaları sıralar.",
    "debug, troubleshoot, multimeter, does not work, broken": "hata ayıklama, sorun giderme, multimetre, çalışmıyor, bozuk",
    "Power Budget…": "Güç Bütçesi…",
    "Adds up what every supply has to give: what each part draws, how long the battery lasts, how strong an adapter it needs and how hot a regulator gets.": "Her beslemeden ne kadar akım istendiğini toplar: hangi parça ne çeker, pil ne kadar dayanır, nasıl bir adaptör gerekir ve regülatör ne kadar ısınır.",
    "current, mA, battery life, adapter, heat, regulator, consumption": "akım, mA, pil ömrü, adaptör, ısı, regülatör, tüketim",
    "Supply and part": "Besleme ve parça",
    "Now": "Şu an",
    "At most": "En çok",
    "As the circuit stands: what is off takes nothing. Chips and modules are counted by their data sheets, so this may be more than the simulation shows.": "Devrenin şu anki hali: kapalı olan bir şey çekmez. Entegreler ve modüller veri sayfalarına göre sayılır, bu yüzden simülasyonun gösterdiğinden fazla olabilir.",
    "With everything on at the same moment.": "Her şey aynı anda açıkken.",
    "Its share of the supply: the thick bar is now, the thin one the most.": "Beslemedeki payı: kalın çubuk şu an, ince çubuk en çok.",
    "Nothing here can be added up yet: draw the circuit first.": "Burada toplanacak bir şey yok: önce devreyi çizin.",
    "Adding up…": "Toplanıyor…",
    "Nothing feeds this circuit, so there is nothing to add up. It needs a battery, a USB board or a connector its power comes in by.": "Bu devreyi besleyen bir şey yok, o yüzden toplanacak akım da yok. Bir pil, USB'li bir kart ya da gücün geleceği bir konnektör ekleyin.",
    "The simulation finds no answer for this circuit, so what runs in it is not known.": "Simülasyon bu devre için bir sonuç bulamıyor, bu yüzden akımlar bilinmiyor.",
    "nothing feeds it": "besleyen yok",
    # -- what a program says on I2C and SPI (ui/trafficpanel.py)
    "I2C / SPI": "I2C / SPI",
    "Address": "Adres",
    "Called": "Çağrılma",
    "What became of it": "Sonuç",
    "Where it is joined": "Nereye bağlı",
    "To whom": "Kime",
    "What it is told": "Ne söylüyor",
    "once": "bir kez",
    "{n} times": "{n} kez",
    "{addresses} and {n} more": "{addresses} ve {n} adres daha",
    "wrong way round: SDA is on {data} and SCL on {clock} of {chip}": "ters bağlı, {chip}: SDA {data} pininde, SCL {clock} pininde",
    "SDA is on {data} and SCL on {clock} of {chip}": "{chip}: SDA {data} pininde, SCL {clock} pininde",
    "its two wires do not both go to a chip": "iki hattı birden bir çipe gitmiyor",
    "nobody answers": "cevap veren yok",
    "nobody answers at any of these {n} addresses": "bu {n} adresin hiçbirinde cevap veren yok",
    "{bytes} … {count} bytes": "{bytes} … {count} bayt",
    "is called, and told nothing": "çağrılıyor, bir şey söylenmiyor",
    "is sent {bytes}, and sends {back}": "gönderilen {bytes}, gelen {back}",
    "is read: {bytes}": "okunan {bytes}",
    "is sent {bytes}": "gönderilen {bytes}",
    "Every message, in bytes": "Her mesaj, bayt olarak",
    "Each message as it went by, instead of what it meant to the part.": "Her mesajı parça için ne anlama geldiği yerine, hattan geçtiği gibi gösterir.",
    "No program runs in this circuit, so nothing is said on these wires. A program for it has to call these addresses.": "Bu devrede program çalışmıyor, o yüzden bu hatlarda konuşan yok. Yazacağınız programın şu adresleri çağırması gerekir.",
    "The program has called nobody on I2C yet, and sent nothing on SPI.": "Program henüz I2C'de kimseyi çağırmadı, SPI'dan da bir şey göndermedi.",
    "The SPI of {chips} goes through the circuit bit by bit and is not listed: tick its nets to see it on the traces.": "{chips} SPI'ı devreden bit bit geçiyor ve burada listelenmiyor: izlerde görmek için netlerini işaretleyin.",
    "Only the last messages are kept.": "Yalnız son mesajlar tutuluyor.",
    "from {part}": "{part} veriyor",
    "{part}, for {net}": "{part}, {net} için",
    "{n} minutes": "{n} dakika",
    "{n} hours": "{n} saat",
    "{n} days": "{n} gün",
    "{n} months": "{n} ay",
    "{part} is too low from the start: {other} stops under {volts} V.": "{part} baştan yetersiz: {other} {volts} V altında çalışmaz.",
    "How long {part} lasts is not known: write its capacity in its value, as in 2000mAh.": "{part} ne kadar dayanır bilinmiyor: kapasitesini değerine yazın, örneğin 2000mAh.",
    "Nothing takes current from {part} as it is now.": "{part} şu anki haliyle akım vermiyor.",
    "Nothing takes current from {part} as it is now. With everything on it lasts {long} at the most.": "{part} şu anki haliyle akım vermiyor. Her şey açıkken en çok {long} dayanır.",
    "Nothing takes current from {part} as it is now. With everything on it lasts about {long}.": "{part} şu anki haliyle akım vermiyor. Her şey açıkken yaklaşık {long} dayanır.",
    "Counted down to {volts} V, which is as far as it may be emptied.": "{volts} V'a kadar sayıldı: pil bundan fazla boşaltılmamalı.",
    "Changed since soldering": "Sonradan değişenler",
    "Heat each joint and draw the lead out: {holes}.": "Her lehimi ısıtıp bacağı çekin: {holes}.",
    "Clear the holes with a solder pump or wick, or nothing new goes in.": "Delikleri lehim pompası ya da fitiliyle temizleyin, yoksa yenisi girmez.",
    "Take it off where it is soldered: {holes}.": "Lehimli olduğu yerlerden sökün: {holes}.",
    "Look for solder left between two pads.": "İki ped arasında lehim kalmadığına bakın.",
    "The design no longer has it.": "Tasarımda artık yok.",
    "{count} of the {total} things soldered come out: a new board may be less work.": "Lehimli {total} şeyin {count} tanesi sökülecek: yeni bir kart daha az iş olabilir.",
    "Something else is soldered at {holes} too: look at that joint again afterwards.": "Şu deliklerde başka lehim de var: {holes}. İş bitince onlara yeniden bakın.",
    "Counted down to {volts} V, where {part} stops.": "{volts} V'a kadar sayıldı: bunun altında {part} çalışmaz.",
    "Nothing feeds {net}: draw the battery or the connector it comes from.": "{net} hattını besleyen bir şey yok: geldiği pili ya da konnektörü çizin.",
    "Everything that feeds this circuit is switched off, so nothing runs in it. Switch a supply on to add up what it gives.": "Bu devreyi besleyen her şey kapalı, o yüzden akım geçmiyor. Ne çektiğini görmek için bir beslemeyi açın.",
    "{part} lasts {long} at the most.": "{part} en fazla {long} dayanır.",
    "{part} lasts about {long}, with everything as it is now.": "{part} yaklaşık {long} dayanır (her şey şu anki halinde kalırsa).",
    "{part} turns {watts} W into heat with everything on. How hot that makes it is not known.": "{part} her şey açıkken {watts} W ısı üretir. Bununla ne kadar ısındığı bilinmiyor.",
    "from the USB of {part}": "{part} kartının USB'si veriyor",
    "{part} turns {watts} W into heat with everything on and would pass the {limit} °C it may get to inside: it needs a heatsink, or less voltage coming in.": "{part} her şey açıkken {watts} W ısı üretir ve içinde {limit} °C sınırını aşar: soğutucu ya da daha düşük giriş gerilimi gerekir.",
    "A USB port gives {limit} and is asked for {peak} with everything on.": "USB bağlantısı {limit} verir, her şey açıkken ondan {peak} isteniyor.",
    "With everything on it takes {peak} of the {limit} a USB port gives.": "Her şey açıkken USB bağlantısının verdiği {limit} akımın {peak} kadarını çeker.",
    "{part} needs a supply of {volts} V that can give {peak}, plus what goes through {others}.": "{part} için {volts} V'luk, {peak} ve üstüne {others} üzerinden geçeni verebilen bir kaynak gerekir.",
    "{part} needs {volts} V too, at least {peak} of it: from a supply with a negative output, or a second one with its plus on ground.": "{part} için {volts} V da gerekir, en az {peak}: eksi çıkışı olan bir kaynaktan ya da artısı toprağa bağlı ikinci bir kaynaktan.",
    "{part} gets to {degrees} °C inside or more with everything on, and may get to {limit} °C.": "{part} her şey açıkken içinde {degrees} °C ya da daha fazla olur; sınırı {limit} °C.",
    "{part} gets to {degrees} °C inside with everything on, and may get to {limit} °C.": "{part} her şey açıkken içinde {degrees} °C olur; sınırı {limit} °C.",
    "{part} can give {limit} and is asked for {peak} with everything on.": "{part} en çok {limit} verebilir, her şey açıkken ondan {peak} isteniyor.",
    "In air at 25 °C, with no heatsink.": "25 °C havada, soğutucusuz.",
    "{net} is written down as {declared} and may carry {peak}: its wires are chosen for the smaller of the two.": "{net} için {declared} yazılmış ama {peak} geçebilir: telleri bu iki değerin küçüğüne göre seçiliyor.",
    "What these take is not known: {parts}. A sum marked ≥ may be more.": "Şunların ne kadar çektiği bilinmiyor: {parts}. ≥ işaretli toplamlar daha büyük olabilir.",
    "Share": "Pay",
    "of {limit}": "sınır {limit}",
    "{n} years": "{n} yıl",
    "{part} lasts more than a year, with everything as it is now.": "{part} bir yıldan uzun dayanır (her şey şu anki halinde kalırsa).",
    "{part} needs a supply of {volts} V that can give at least {peak}.": "{part} için {volts} V ve en az {peak} verebilen bir kaynak gerekir.",
    "How much it can give depends on what is plugged in.": "Ne kadar verebileceği, takılan kaynağa bağlı.",
    "How much it can give is not known.": "Ne kadar verebileceği bilinmiyor.",
    "Click a line to see where its figure is from.": "Bir satıra tıklayın, sayısının nereden geldiği burada yazar.",
    "Tolerance": "Tolerans",
    "No resistor or capacitor is exactly what is printed on it. This runs the circuit many times, each part somewhere inside its tolerance, and shows how far every net goes.": (
        "Hiçbir direnç ya da kondansatör tam üstünde yazan değerde değildir. Burada devre defalarca çalıştırılır; her parça toleransının içinde bir yerdedir. Sonuç, her netin nereye kadar gittiğini gösterir."
    ),
    "A part with its own written in its value, like 10k 1%, keeps that.": (
        "Değerinde kendi toleransı yazan parça (10k 1% gibi) onu korur."
    ),
    "Resistors": "Dirençler",
    "Capacitors": "Kondansatörler",
    "Try Tolerances": "Toleransı Dene",
    "As drawn": "Çizimde",
    "Usually": "Genelde",
    "Mostly from": "Nedeni",
    "at rest": "salınmıyor",
    "At worst, with every part off the way that hurts: {range}.": (
        "En kötüsü, bütün parçalar birden kötü yöne saptığında: {range}."
    ),
    "Nothing here can be tried yet: draw the circuit first.": (
        "Burada denenecek bir şey yok: önce devreyi çizin."
    ),
    "Trying…": "Deneniyor…",
    "A program runs on this circuit, and its pins go where the program puts them: tolerance cannot be tried on it.": (
        "Bu devrede bir program çalışıyor ve pinleri program sürüyor: tolerans burada denenemez."
    ),
    "There is no resistor or capacitor here whose value can be read.": (
        "Burada değeri okunabilen direnç ya da kondansatör yok."
    ),
    "The simulation finds no answer for this circuit, so there is nothing to compare with.": (
        "Simülasyon bu devre için bir sonuç bulamıyor, bu yüzden karşılaştıracak bir şey yok."
    ),
    "Nothing moves: every net stays where the drawing says.": (
        "Hiçbir şey oynamıyor: her net çizimdeki değerinde kalıyor."
    ),
    "{net} goes furthest: {range} at worst. {part} moves it most.": (
        "En çok {net} oynuyor: en kötü {range}. Onu en çok {part} oynatıyor."
    ),
    "In {count} of {samples} tries {net} did not start at all.": (
        "{samples} denemenin {count} tanesinde {net} hiç salınıma başlamadı."
    ),
    "At worst {net} does not start at all.": "En kötüsünde {net} hiç salınıma başlamıyor.",
    "Find a Fault": "Arıza Bul",
    "For a board that is soldered and does not work. Switch the real board on, hold the meter's black probe on ground, and type what the red one reads.": "Lehimlenmiş ama çalışmayan bir kart için. Gerçek karta güç verin, ölçü aletinin siyah ucunu toprakta tutun ve kırmızı ucun gösterdiği değeri yazın.",
    "Measure at": "Ölçüm yeri",
    "What the meter shows": "Ölçü aletinin gösterdiği",
    "Add Reading": "Ölçümü Ekle",
    "Measured at": "Ölçülen yer",
    "Meter": "Ölçü aleti",
    "Delete takes the picked reading out.": "Delete, seçili ölçümü çıkarır.",
    "What it may be": "Olası arıza",
    "Would read": "Okunacak değer",
    "Start Over": "Baştan Başla",
    "Forget the readings, for another board.": "Başka bir kart için ölçümleri siler.",
    "A joint of {ref} does not hold: solder {pins} again.": "{ref} parçasının bir lehimi tutmuyor: {pins} yeniden lehimlenmeli.",
    "A run of {net} does not reach: check it from {a} to {b}.": "{net} netinde bir hat kopuk: {a} ile {b} arasını kontrol edin.",
    "Solder joins {a} and {b}: look between {holes}.": "Lehim {a} ile {b} netlerini birleştirmiş: şu deliklerin arasına bakın: {holes}.",
    "{ref} is in the wrong way round.": "{ref} ters takılmış.",
    "{ref} is {value} where {meant} belongs: read its bands again.": "{ref} yerine {meant} değil {value} takılmış: renk bantlarını yeniden okuyun.",
    "{a} and {b} are in each other's places.": "{a} ile {b} birbirinin yerine takılmış.",
    "Nothing here can be measured yet: draw the circuit first.": "Burada henüz ölçülecek bir şey yok: önce devreyi çizin.",
    "Measure {net} first, at {pin}.": "Önce {net} netini ölçün, yeri: {pin}.",
    "Stopped. Add a reading to look again.": "Durduruldu. Yeniden aramak için bir ölçüm ekleyin.",
    "Looking…": "Aranıyor…",
    "Measure {net} next, at {pin}.": "Sırada {net} neti var, yeri: {pin}.",
    "No single fault reads like this. Measure again, or look for two at once.": "Tek bir arıza bu değerleri vermez. Yeniden ölçün ya da aynı anda iki arıza arayın.",
    "So far the board reads as it should.": "Kart şimdiye kadar olması gerektiği gibi ölçülüyor.",
    "One fault reads like this:": "Bu değerleri tek bir arıza veriyor:",
    "{count} faults read like this, the likeliest first.": "Bu değerleri {count} arıza verebilir, en olasısı başta.",
    "Case and Drill Template": "Kutu ve Delme Şablonu",
    "The case folded out flat": "Kutunun açılmış hali",
    "My own size": "Kendi ölçüm",
    "Long side across": "Uzun kenarı yatay",
    "Depth without the lid": "Kapaksız derinlik",
    "Wall thickness": "Duvar kalınlığı",
    "Parts that get a hole": "Delik açılacak parçalar",
    "Tick a part to give it a hole in the case.": "Kutuda delik açmak için parçayı işaretleyin.",
    "Turn the Part": "Parçayı Döndür",
    "Turns the part a quarter in its hole, so its lugs point another way (R).": "Parçayı deliğinde çeyrek tur döndürür, böylece uçları başka yöne bakar (R).",
    "On": "Yüz",
    "Across": "Yatay",
    "Down": "Dikey",
    "Lay Out Again": "Yeniden Yerleştir",
    "Puts every ticked part's hole where it fits best in this case.": "İşaretli her parçanın deliğini bu kutuda en uygun yere koyar.",
    "Case": "Kutu",
    "Keep the Case": "Kutuyu Kaydet",
    "Save the Template…": "Şablonu Kaydet…",
    "Saves a PDF at true size, to tape on the case and drill through.": "Gerçek ölçüde bir PDF kaydeder; kutuya bantlayıp üzerinden delersiniz.",
    "PDF or SVG (*.pdf *.svg)": "PDF veya SVG (*.pdf *.svg)",
    "Everything with a hole fits. Without one: {parts}": "Deliği olan her şey sığıyor. Deliği olmayanlar: {parts}",
    "Everything fits, the board too.": "Kart da dahil her şey sığıyor.",
    "Could not save the template": "Şablon kaydedilemedi",
    "Lay out the case": "Kutuyu yerleştir",
    "Change the case": "Kutuyu değiştir",
    # Move to Board, in reach's words: the boards in a submenu, so a name stands alone.
    "Move to &Board": "Karta &Taşı",
    "Wire it again: {board}.": "Yeniden kablolayın: {board}.",
    "Move {ref} to the board {board}": "{ref} parçasını başka karta taşı: {board}",
    "taking off {count} conductor that ran to it": "ona giden {count} iletken kaldırıldı",
    "taking off {count} conductors that ran to it": "ona giden {count} iletken kaldırıldı",
    "Board {n}": "Kart {n}",
    "In the design, not on the board yet.": "Tasarımda var, ama henüz kartta değil.",
    "{ref} is in the design, not on the board yet. Place on the Board puts it there.": (
        "{ref} tasarımda var, ama henüz kartta değil. Karta Yerleştir onu karta koyar."
    ),
    "{ref} is named by a net and is not in the design at all.": (
        "{ref} yalnızca bir nette adı geçiyor; tasarımda hiç yok."
    ),
    "Could not read the file.": "Dosya okunamadı.",
    # -- what the findings panel calls each rule ---------------------------------
    "Parts overlap": "Parçalar çakışıyor",
    "Part off the board": "Parça kartın dışında",
    # -- a part dragged across the board, while it is dragged ---------------------------
    "and {count} more": "ve {count} parça daha",
    "off the board": "kartın dışında",
    "{count} pin in a used hole": "{count} pin dolu bir delikte",
    "{count} pins in a used hole": "{count} pin dolu bir delikte",
    "{count} pin where there is no pad": "{count} pin pedi olmayan bir yerde",
    "{count} pins where there is no pad": "{count} pin pedi olmayan bir yerde",
    "Part hangs past the edge": "Parça kenardan taşıyor",
    "Part too tall for the case": "Parça kutuya göre fazla yüksek",
    "Wires or traces cross": "Teller ya da yollar kesişiyor",
    "Wire or trace off the board": "Tel ya da yol kartın dışında",
    "Too close for the voltage": "Gerilime göre fazla yakın",
    "Two nets in one hole": "Bir delikte iki net",
    "Too thin for the current": "Akıma göre fazla ince",
    "Pin on a cut strip": "Kesik şerit üzerinde pin",
    "Two pins in one hole": "Bir delikte iki pin",
    "Pin on an edge finger": "Kenar konnektörü parmağında pin",
    "Heat source too close": "Isı kaynağı fazla yakın",
    "Jumper under a part": "Parçanın altında jumper",
    "Copper hidden under a part": "Parçanın altında kalan bakır",
    "Solder where the board has no pads": "Pedi olmayan yüzde lehim",
    "Rail with no bridge to the board": "Karta köprüsü olmayan ray",
    "Gap too wide for plain solder": "Telsiz lehim yolu için fazla geniş boşluk",
    "Copper at a pin under its own part": "Gövdesinin altında kalan pinde bakır",
    "Joint under its own part": "Lehim noktası parçanın altında",
    "Bent leg too long": "Bükülen bacak fazla uzun",
    "Too close to a mounting hole": "Montaj deliğine fazla yakın",
    "Mounting hole through the edge": "Montaj deliği kart kenarını kesiyor",
    "Pin on a mounting hole": "Montaj deliğinde pin",
    "No hole there": "Orada delik yok",
    "Not possible on a breadboard": "Breadboard'da olmaz",
    "Pin on the wrong rail": "Pin yanlış rayda",
    "Pads may lift": "Pedler kalkabilir",
    "Pin connected to nothing": "Hiçbir yere bağlı olmayan pin",
    "Solder trace skips a hole": "Lehim yolu bir deliği atlıyor",
    "Solder next to another net": "Başka bir netin yanında lehim",
    "Solder trace too long": "Lehim yolu fazla uzun",
    "Screw terminal's wire entry blocked": "Klemensin kablo girişi kapalı",
    "Screw terminal faces inward": "Klemens kartın içine bakıyor",
    "USB socket blocked": "USB girişinin önü kapalı",
    "Turn the module so that its USB socket faces a board edge, or move the part in front of it.":
        "Modülü USB girişi bir kart kenarına bakacak şekilde çevirin ya da önündeki parçayı taşıyın.",
    "Part under a module": "Modülün altında parça",
    "{name} (old numbering)": "{name} (eski numaralama)",
    "Older package": "Eski kılıf",
    "Measure between bodies": "Gövdeler arasını ölç",
    "Body clearance": "Gövde aralığı",
    "Off, parts are kept apart by their courtyards (a half-pitch margin round each). On, by "
    "their real bodies plus this clearance — tighter, for a board where every hole counts.": (
        "Kapalıyken parçalar çevrelerindeki yarım adımlık güvenlik paylarıyla ayrı tutulur. "
        "Açıkken gerçek gövdeleri ve bu aralıkla ölçülür — her deliğin önemli olduğu bir kart "
        "için daha sıkı."
    ),
    "How far apart two parts' bodies must stand. A pin under another part's body is still in "
    "its way.": (
        "İki parçanın gövdeleri arasında kalması gereken mesafe. Başka bir parçanın gövdesinin "
        "altında kalan bir bacak yine engel sayılır."
    ),
    "Unknown package": "Bilinmeyen kılıf",
    "Bare wire on a joint": "Lehim noktası üzerinde çıplak tel",
    "Wire too thick for the hole": "Tel delik için fazla kalın",
    "Power pin not connected": "Besleme pini bağlı değil",
    "Power pin on the wrong net": "Besleme pini yanlış nette",
    "Part drawn backwards": "Parça ters çizilmiş",
    "Net names a missing pin": "Net olmayan bir pini anıyor",
    "One power pin left open": "Bir besleme pini boşta",
    "Nothing brings power in": "Karta güç getiren bir şey yok",
    "“No connect” pin wired": "“Bağlanmaz” (NC) pini bağlanmış",
    "Net with only one pin": "Tek pinli net",
    "Part connected to nothing": "Parça hiçbir yere bağlı değil",
    "Net names a part that isn't there": "Net, olmayan bir parçayı anıyor",
    # The three groups of the Problems panel: what each check is, its acronym after it.
    "Circuit check (ERC)": "Devre denetimi (ERC)",
    "Board check (DRC)": "Kart denetimi (DRC)",
    "Matches circuit (LVS)": "Devreyle uyum (LVS)",
    "Whether the circuit itself is right, before any board is asked about.": (
        "Devrenin kendisinin doğru olup olmadığı — daha hiçbir karta bakılmadan."
    ),
    "Broken: a net in pieces": "Kopuk: net parçalı",
    "Short circuit: two nets touch": "Kısa devre: iki net birbirine değiyor",
    "Copper joined to no pin": "Hiçbir pine bağlı olmayan bakır",
    "Part not on the board": "Parça kartta değil",
    "Net not wired yet": "Net henüz bağlanmadı",
    "Pin not wired yet": "Pin henüz bağlanmadı",
    "error": "hata",
    "warning": "uyarı",
    "Export 1:1 PDF": "1:1 PDF Dışa Aktar",
    "Export 1:1 PDF — the solder side is written beside it": (
        "1:1 PDF Dışa Aktar — lehim yüzü yanına yazılır"
    ),
    "PDF (*.pdf)": "PDF belgesi (*.pdf)",
    "Export Board Image": "Kart Resmini Dışa Aktar",
    "Image written": "Resim yazıldı",
    "Open the Image": "Resmi Aç",
    "Write the side of the board in view as a PNG, drawn as the 2D view shows it but whole and without the panels, selection or problem markers.": (
        "Kartın görünen yüzünü PNG olarak yazar: 2D görünümdeki gibi çizilir, ama "
        "bütün olarak ve paneller, seçim ya da sorun işaretleri olmadan."
    ),
    "Export 3D Snapshot": "3D Görüntüyü Dışa Aktar",
    "PNG image (*.png)": "PNG görüntüsü (*.png)",
    "Export 3D Model (STEP)": "3D Modeli Dışa Aktar (STEP)",
    "STEP model (*.step *.stp)": "STEP modeli (*.step *.stp)",
    "Export Build Guide — the cut list, parts list and JSON go beside it": (
        "Montaj Rehberini Dışa Aktar — kesim listesi, parça listesi ve JSON yanına yazılır"
    ),
    "HTML page (*.html)": "HTML sayfası (*.html)",
    "Export Schematic — the SVG and PNG are written beside it": (
        "Şemayı Dışa Aktar — SVG ve PNG yanına yazılır"
    ),
    "Open E&xample": "Örn&ek Aç",
    "Opens as a new, untitled board: Save asks where your copy goes.": (
        "Yeni, adsız bir kart olarak açılır: Kaydet, kopyanın nereye gideceğini sorar."
    ),
    "Opened the example {name}. Save keeps a copy of your own.": (
        "{name} örneği açıldı. Kaydet, kendi kopyanızı saklar."
    ),
    "Drawing step {done} of {total}…": "{total} adımın {done}. adımı çiziliyor…",
    "Skip the Pictures": "Görselleri Atla",
    "without its pictures": "görselleri olmadan",
    "Cancel": "İptal",
    "Delete parts": "Parçaları sil",
    "Redo the wiring?": "Kablolama yeniden yapılsın mı?",
    "Redo Wiring": "Yeniden Kablola",
    # Hand copper: what the step being drawn would do, what was drawn, what went.
    "{hole}: this would join {a} to {b}, a short": "{hole}: bu, {a} ile {b} netlerini birleştirir; kısa devre",
    "{hole}: this would cross {other}, and they would touch": "{hole}: bu, {other} ile kesişir ve birbirlerine değerler",
    "{hole}: this would lie on {joint}, another net's joint": "{hole}: bu, başka bir netin lehim noktası olan {joint} üzerine yatar",
    "{hole}: this runs along {other}": "{hole}: bu, {other} boyunca uzanır",
    "Drew {what}": "{what} çizildi",
    "Extended {what}": "{what} uzatıldı",
    "Reshaped {what}": "{what} yeniden biçimlendirildi",
    "on {net}": "{net} netinde",
    "not on any net yet": "henüz hiçbir nette değil",
    "it joins {a} to {b} at {hole}, a short. Ctrl+Z takes it back.": (
        "{hole} deliğinde {a} ile {b} netlerini birleştiriyor, bu bir kısa devre. Ctrl+Z ile "
        "geri alabilirsiniz."
    ),
    "it crosses {other} near {hole}, and they would touch. Ctrl+Z takes it back.": (
        "{hole} deliği yakınında {other} ile kesişiyor ve birbirlerine değerler. Ctrl+Z ile "
        "geri alabilirsiniz."
    ),
    "it lies on {joint} at {hole}, another net's joint. Ctrl+Z takes it back.": (
        "{hole} deliğinde başka bir netin lehim noktası olan {joint} üzerine yatıyor. Ctrl+Z "
        "ile geri alabilirsiniz."
    ),
    "it runs along {other} from {hole}.": "{hole} deliğinden itibaren {other} boyunca uzanıyor.",
    "{other} already lies here: Enter adds nothing": (
        "{other} zaten burada: Enter hiçbir şey eklemez"
    ),
    "Already joined by {other}: nothing added": "Zaten {other} ile bağlı: hiçbir şey eklenmedi",
    "{count} pad": "{count} ped",
    "{count} pads": "{count} ped",
    "past {limit} pads Shift+T lays it with a wire in it": (
        "{limit} pedden uzun: Shift+T içine tel koyarak döşer"
    ),
    "{which} of {count} here · click again for the next": (
        "Üst üste {count} iletken: seçili olan {which}. · Sıradaki için yeniden tıklayın"
    ),
    "Deleted {what} · Ctrl+Z brings it back": "{what} silindi · Ctrl+Z ile geri getirebilirsiniz",
    "Deleted {count} conductors · Ctrl+Z brings them back": "{count} iletken silindi · Ctrl+Z ile geri getirebilirsiniz",
    "Select All of {net}": "{net} Netinin Tümünü Seç",
    "Part with no value": "Değeri olmayan parça",
    "LED with no resistor": "Dirençsiz LED",
    "A part on SPI that is not heard": "SPI'da duyulmayan parça",
    "{ref_b} holds the MISO wire of {chip} even when nobody asks it, so {ref} is not heard beside it. Use only one of the two, or a card module that lets go of that wire.": "{ref_b}, {chip} için MISO hattını kimse sormadığında da tutuyor; bu yüzden yanındaki {ref} duyulmaz. İkisinden yalnızca birini ya da o hattı bırakan bir kart modülü kullanın.",
    "Take one of the two off this controller, or fit a card module whose maker says it can share the SPI wires.": "İkisinden birini bu denetleyiciden ayırın ya da üreticisinin SPI hatlarını paylaşabildiğini söylediği bir kart modülü takın.",
    "Same I2C address": "Aynı I2C adresi",
    "{netlist} answer at the same I2C address, {address}, so a program cannot talk to one of them alone.": "{netlist} aynı I2C adresinde ({address}) cevap veriyor, bu yüzden bir program yalnızca biriyle konuşamaz.",
    "Put the address pin of one of them on its supply, or change its address jumper.": "Birinin adres pinini beslemesine bağlayın ya da adres köprüsünü değiştirin.",
    "Part held off by an open pin": "Açık bir pini yüzünden çalışmayan parça",
    "{ref} cannot be relied on with {netlist} left open: join that to its logic supply, or to a pin a program holds high.": "{ref}, {netlist} açıkta kaldığı sürece bir çalışır bir çalışmaz: orayı lojik beslemesine ya da programın yüksekte tuttuğu bir pine bağlayın.",
    "{ref} cannot be relied on with {netlist} left open: join that to ground, or to a pin a program holds low.": "{ref}, {netlist} açıkta kaldığı sürece bir çalışır bir çalışmaz: orayı toprağa ya da programın alçakta tuttuğu bir pine bağlayın.",
    "{ref} does nothing with {netlist} left open: join that to its logic supply, or to a pin a program holds high.": "{ref}, {netlist} açıkta kaldığı için hiçbir şey yapmaz: orayı lojik beslemesine ya da programın yüksekte tuttuğu bir pine bağlayın.",
    "{ref} does nothing with {netlist} left open: join that to ground, or to a pin a program holds low.": "{ref}, {netlist} açıkta kaldığı için hiçbir şey yapmaz: orayı toprağa ya da programın alçakta tuttuğu bir pine bağlayın.",
    "Its board leaves that pin to you. On the supply or on ground it is always on; on a controller's pin a program can put it to sleep.": "Kartı bu pini size bırakır. Beslemede ya da toprakta hep açık kalır; denetleyicinin bir pininde program onu uyutabilir.",
    "No pin left on the controller": "Denetleyicide boş pin kalmadı",
    "{chip} has no free pin left for {netlist}.": "{chip} üzerinde {netlist} için boş pin kalmadı.",
    "Take something off it, or give some of them to a chip that adds pins: a PCF8574 or an MCP23017 for buttons and relays, a 74HC595 for LEDs, a PCA9685 for servos, an ADS1115 for voltages.": "Üzerinden bir şey çıkarın ya da bir kısmını pin çoğaltan bir entegreye verin: buton ve röleler için PCF8574 ya da MCP23017, LED'ler için 74HC595, servolar için PCA9685, gerilimler için ADS1115.",
    "Part the controller cannot use yet": "Denetleyicinin henüz kullanamadığı parça",
    "{ref} has its supply, but {chip} cannot use it yet: {netlist} still to be joined.": "{ref} besleniyor, ama {chip} onu henüz kullanamaz: {netlist} bağlanmadı.",
    "Join them to free pins of the controller. A Pro Mini's SDA and SCL are A4 and A5, on pads beside its rows of pins.": "Denetleyicinin boş pinlerine bağlayın. Pro Mini'nin SDA ve SCL uçları A4 ve A5'tir, pin sıralarının yanındaki deliklerdedir.",
    "Signal too high for the part": "Sinyal parça için fazla yüksek",
    "{chip} works at {volts} V, and these inputs of {ref} take 3.3 V: {netlist}. That can damage it.": "{chip} {volts} V ile çalışıyor, {ref} parçasının şu girişleri ise 3,3 V kaldırır: {netlist}. Parça zarar görebilir.",
    "Bring each of these signals down: 1k in its way and 2k from the part's pin to ground, or a level shifter for several. A controller of 3.3 V needs neither.": "Bu sinyallerin her birini düşürün: yoluna 1k, parçanın pininden toprağa 2k koyun; sinyal çoksa seviye dönüştürücü kullanın. 3,3 V'luk bir denetleyicide ikisi de gerekmez.",
    "Signal too high for the controller": "Sinyal denetleyici için fazla yüksek",
    "{ref} pin {pin_no} ({name}) goes up to the {volts} V it runs on, and {first} of {chip} takes 3.3 V. That can damage the controller.": "{ref} parçasının {pin_no}. pini ({name}) beslendiği {volts} V'a kadar çıkıyor, {chip} üzerindeki {first} ise 3,3 V kaldırır. Denetleyici zarar görebilir.",
    "Run the part on 3.3 V if it can, or bring the signal down with 1k in its way and 2k from the controller's pin to ground.": "Parça çalışabiliyorsa 3,3 V ile besleyin; yoksa sinyalin yoluna 1k, denetleyicinin pininden toprağa da 2k koyarak sinyali düşürün.",
    "Power It from 3.3 V": "3,3 V ile Besle",
    "Add Two Resistors": "İki Direnç Ekle",
    "{ref} is straight on {lead} of {chip}: it takes more current than a pin can give, and that can kill the pin.": "{ref} doğrudan {chip} üzerindeki {lead} pinine bağlı: bir pinin verebileceğinden fazla akım çeker, bu da pini yakabilir.",
    "Nothing between {lead} of {chip} and the base of {ref} holds the current down: it can kill the pin or the transistor.": "{chip} üzerindeki {lead} ile {ref} transistörünün beyzi arasında akımı sınırlayan bir şey yok: pin ya da transistör yanabilir.",
    "{lead} of {chip} can only be read, so a program cannot drive {ref} with it.": "{chip} üzerindeki {lead} yalnızca okunabilir; bir program {ref} parçasını onunla süremez.",
    "{lead} of {chip} has no pull-up inside, so nothing holds it while {ref} is open.": "{chip} üzerindeki {lead} pininin içinde yukarı çekme direnci yok; {ref} açıkken bu pini tutan bir şey kalmaz.",
    "{ref} joins {lead} of {chip} to {net}, and nothing brings that pin down while it is open: it reads at random.": "{ref}, {chip} üzerindeki {lead} pinini {net} netine bağlıyor ve açıkken bu pini aşağı çeken bir şey yok: rastgele okunur.",
    "{ref} gives a voltage, and {lead} of {chip} only knows high and low.": "{ref} bir gerilim verir; {chip} üzerindeki {lead} ise yalnızca 0 ile 1'i ayırt eder, gerilimi okuyamaz.",
    "{lead} of {chip} is one of the wires to the memory its program is in: with {ref} on it, it may not start.": "{chip} üzerindeki {lead}, programının durduğu belleğe giden hatlardan biri: üzerinde {ref} varken denetleyici başlamayabilir.",
    "Let a transistor switch it, with a resistor before the transistor and a diode across the coil, or use a driver board. The pin then only says when.": "Onu bir transistör açıp kapatsın: transistörün önüne bir direnç, bobinin iki ucuna bir diyot koyun ya da bir sürücü kartı kullanın. Pin o zaman yalnızca ne zaman çalışacağını söyler.",
    "Put about 1k between the pin and the base.": "Pin ile beyz arasına yaklaşık 1k koyun.",
    "Move that wire to another pin. The ones that can only be read are good for sensors that drive their own wire.": "Bu hattı başka bir pine taşıyın. Yalnızca okunabilen pinler, hattını kendi süren sensörler için uygundur.",
    "Put about 10k from the pin to ground for a button that goes up to the supply, or wire the button to ground and use the pull-up inside the controller, on a pin that has one.": "Beslemeye giden bir buton için pinden toprağa yaklaşık 10k koyun ya da butonu toprağa bağlayıp denetleyicinin içindeki yukarı çekme direncini, bunun bulunduğu bir pinde kullanın.",
    "Move that wire to an analog pin: A0 to A3 on a Nano, GP26 to GP28 on a Pico, 32 to 35 on an ESP32.": "Bu hattı bir analog pine taşıyın: Nano'da A0–A3, Pico'da GP26–GP28, ESP32'de 32–35.",
    "Leave these pins open, and move the wire to another one.": "Bu pinleri boş bırakın ve hattı başka bir pine taşıyın.",
    "Too much for a pin": "Bir pine fazla gelen yük",
    "Transistor with no base resistor": "Beyz direnci olmayan transistör",
    "Pin that can only be read": "Yalnızca okunabilen pin",
    "Nothing holds this pin": "Bu pini tutan bir şey yok",
    "Voltage on a pin that cannot read one": "Gerilim okuyamayan pinde gerilim",
    "Pin the controller needs itself": "Denetleyicinin kendine gereken pin",
    "Switch It with a Transistor": "Transistörle Sür",
    "Add a Pull-down Resistor": "Aşağı Çekme Direnci Ekle",
    "Use Another Pin": "Başka Pin Kullan",
    "{ref} takes at most {limit} V at {lead}, and {net} gives it {volts} V: that can destroy it.": "{ref}, {lead} ucunda en fazla {limit} V alır; {net} ise ona {volts} V veriyor: bu onu bozabilir.",
    "{ref} asks for at least {limit} V at {lead}, and {net} gives it {volts} V: it may not work.": "{ref}, {lead} ucunda en az {limit} V ister; {net} ise ona {volts} V veriyor: çalışmayabilir.",
    "Take it off before you switch anything on. Give it a supply it is made for, or put a regulator or a converter between the two; a controller board often has a pin for more: VIN or RAW.": "Enerji vermeden önce onu bu hattan ayırın. Uygun bir beslemeye bağlayın ya da araya bir regülatör veya dönüştürücü koyun; denetleyici kartlarında çoğu zaman daha yükseği için bir pin vardır: VIN ya da RAW.",
    "Move it to the 5 V of the controller, or to a supply that gives what it asks for.": "Onu denetleyicinin 5 V'una ya da istediği gerilimi veren bir beslemeye taşıyın.",
    "Supply too high for the part": "Besleme parçaya fazla",
    "Supply too low for the part": "Besleme parçaya az",
    "Give It Another Supply": "Başka Besleme Ver",
    "{ref} is the wrong way round: its {lead} is on {net}, where its {name} belongs, so it does not switch as it should.": "{ref} ters bağlı: {lead} ucu {net} netinde, oysa orada {name} ucu olmalı; bu yüzden gerektiği gibi açılıp kapanmaz.",
    "{ref} is the wrong way round: its cathode goes to {lead} of {chip} and its anode to {net}, so it never lights.": "{ref} ters bağlı: katodu {chip} üzerindeki {lead} pinine, anodu {net} netine gidiyor; bu yüzden hiç yanmaz.",
    "{ref} is the wrong way round: its anode goes to {lead} of {chip} and its cathode to {net}, so it never lights.": "{ref} ters bağlı: anodu {chip} üzerindeki {lead} pinine, katodu {net} netine gidiyor; bu yüzden hiç yanmaz.",
    "{ref}'s {name} goes to {lead} of {chip}: what one of them says on its TX, the other hears on its RX.": "{ref} parçasının {name} ucu {chip} üzerindeki {lead} pinine gidiyor: birinin TX ucundan söylediğini öteki RX ucundan duyar.",
    "{ref}'s {name} goes to {lead} of {chip}, which is where its {first} belongs.": "{ref} parçasının {name} ucu {chip} üzerindeki {lead} pinine gidiyor; oraya {first} ucu gelmeli.",
    "{ref} joins {net} straight to {net_b} when it is closed: a short circuit.": "{ref} kapandığında {net} ile {net_b} netini doğrudan birleştirir: kısa devre.",
    "{ref} joins {net} straight to {net_b} at one end of its turn: a short circuit.": "{ref} bir uca kadar çevrildiğinde {net} ile {net_b} netini doğrudan birleştirir: kısa devre.",
    "Wire it between a pin and one of the two, and let a resistor hold the pin to the other. A knob has its two ends on the supply and the ground, and its middle one on the pin.": "Onu bir pin ile bu ikisinden biri arasına bağlayın, pini ötekine bir direnç tutsun. Potansiyometrenin iki dış ucu beslemeye ve toprağa, orta ucu pine gider.",
    "Swap those two wires. Hold the part the way its data sheet draws it before you count its legs: the order differs from one type to the next.": "Bu iki teli değiştirin. Bacakları saymadan önce parçayı veri sayfasındaki gibi tutun: sıra türden türe değişir.",
    "Swap the two data wires.": "İki veri telini değiştirin.",
    "Supply joined to ground": "Besleme toprağa birleşiyor",
    "Transistor the wrong way round": "Ters bağlı transistör",
    "Data wires the wrong way round": "Veri telleri ters",
    "Swap Its Two Leads": "İki Ucunu Değiştir",
    "{name} and {lead} of {chip} are joined on {net}: when a program makes one high and the other low, it is a short circuit.": "{chip} üzerindeki {name} ile {lead} {net} netinde birleşiyor: program birini yüksek, ötekini düşük yaptığında kısa devre olur.",
    "{ref}'s {name} and {ref_b}'s {lead} both drive {net}: when one is high and the other low, neither is read right.": "{ref} parçasının {name} ucu ile {ref_b} parçasının {lead} ucu aynı {net} netini sürüyor: biri yüksek, öteki düşükken ikisi de doğru okunmaz.",
    "{net} joins {name} of {ref} to {lead} of {chip}: two different voltages on one wire, which can destroy the board.": "{net} neti {ref} üzerindeki {name} ile {chip} üzerindeki {lead} ucunu birleştiriyor: tek telde iki ayrı gerilim kartı bozabilir.",
    "{lead} of {chip} is straight on {net}: as soon as a program makes it an output, it can be a short circuit.": "{chip} üzerindeki {lead} pini doğrudan {net} netinde: program onu çıkış yaptığı anda kısa devre olabilir.",
    "{ref} brings the {volts} V of {net} to {lead} of {chip}, which takes 3.3 V. That can damage the controller.": "{ref}, {net} netindeki {volts} V'u {chip} üzerindeki {lead} pinine taşıyor; bu pin 3,3 V alır. Denetleyici zarar görebilir.",
    "{ref} lets only about {amps} mA through {ref_b}, and an LED wants 2 to 20 mA: it stays all but dark.": "{ref}, {ref_b} üzerinden yalnızca yaklaşık {amps} mA geçirir; LED ise 2 ile 20 mA arası ister: neredeyse hiç yanmaz.",
    "{ref} is {name}, and its {lead} is on {net}, where {first} belongs: no pin can switch it there.": "{ref} bir {name} ve {lead} ucu {net} netinde: orası {first} yeridir, böyle hiçbir pin onu açıp kapatamaz.",
    "Transistor of the other kind": "Transistör öbür türden",
    "Take Its Counterpart": "Karşılığını Kullan",
    "Take the one of the other kind. An NPN or an N-MOSFET goes between the load and ground, a PNP or a P-MOSFET between the supply and the load.": "Öbür türdekini kullanın. NPN ya da N-MOSFET yük ile toprak arasına, PNP ya da P-MOSFET besleme ile yük arasına girer.",
    "{ref} lets about {count} mA through {ref_b}, and an LED is made for 20 mA: it or the pin that feeds it can burn out.": "{ref}, {ref_b} üzerinden yaklaşık {count} mA geçirir; LED ise 20 mA için yapılmıştır: LED ya da onu besleyen pin yanabilir.",
    "Take one of the two off this net. What needs 3.3 V and what needs 5 V each get a net of their own.": "İkisinden birini bu netten ayırın. 3,3 V isteyenlerle 5 V isteyenler ayrı netlerde olmalı.",
    "Give each a pin of its own. The program can put the two together.": "Her birine kendi pinini verin. İkisini program birleştirebilir.",
    "Take it off. A pin that has to stay high or low is set by the program, or held by a resistor of about 10k.": "Onu ayırın. Yüksek ya da düşük kalması gereken pini program ayarlar ya da yaklaşık 10k'lık bir direnç tutar.",
    "Take that end to the 3.3 V of the controller. The knob or the switch works the same there.": "O ucu denetleyicinin 3,3 V'una bağlayın. Potansiyometre ya da anahtar orada da aynı çalışır.",
    "Take 330 ohms at 5 V, 220 at 3.3 V, 1k at 12 V.": "5 V'ta 330 ohm, 3,3 V'ta 220 ohm, 12 V'ta 1k kullanın.",
    "Two voltages joined": "İki gerilim birleşik",
    "Two outputs on one wire": "Tek telde iki çıkış",
    "Pin straight on a supply": "Pin doğrudan beslemede",
    "Too many volts for a pin": "Pine fazla gerilim",
    "Resistor too big for the LED": "LED direnci çok büyük",
    "Resistor too small for the LED": "LED direnci çok küçük",
    "Take the Pin Off": "Pini Ayır",
    "Take a Smaller Resistor": "Daha Küçük Direnç Kullan",
    "Join It across the Coil": "Bobinin Uçlarına Bağla",
    "Join the Two Loose Ends": "Boştaki İki Ucu Birleştir",
    "Join It to the Supply": "Beslemeye Bağla",
    "Take a Bigger Resistor": "Daha Büyük Direnç Kullan",
    "{lead} of {chip} is looked at as the board starts, and {ref} holds it high then: it may not start its program.": "{chip} açılırken {lead} pinine bakar; {ref} ise onu o anda yüksek tutuyor: kart programını başlatmayabilir.",
    "{lead} of {chip} is looked at as the board starts, and {ref} holds it low then: it may not start its program.": "{chip} açılırken {lead} pinine bakar; {ref} ise onu o anda düşük tutuyor: kart programını başlatmayabilir.",
    "Take another pin for this. The board looks at a few of its pins for an instant as it starts, and what is on them then decides what it does.": "Bunun için başka bir pin kullanın. Kart açılırken birkaç pinine bir an bakar; ne yapacağını o anda üzerlerinde olan belirler.",
    "Pin that decides how it starts": "Kartın açılışını belirleyen pin",
    "{ref}'s {name} goes to {lead} of {chip}, but their grounds, {net} and {net_b}, are not joined: neither can tell what the other says.": "{ref} parçasının {name} ucu {chip} üzerindeki {lead} pinine gidiyor, ama toprakları ({net} ve {net_b}) birleşik değil: birbirlerinin söylediğini anlayamazlar.",
    "Join the - of every supply to the ground of the controller. A signal is a voltage against ground, so both ends need the same one; the + of each stays apart.": "Her beslemenin - ucunu denetleyicinin toprağıyla birleştirin. Sinyal, toprağa göre bir gerilimdir; iki ucun toprağı aynı olmalı. + uçları ayrı kalır.",
    "Grounds not joined": "Topraklar birleşik değil",
    "Join the Two Grounds": "İki Toprağı Birleştir",
    "Take an IRLZ44N": "IRLZ44N Kullan",
    "Gate voltage too low": "Geyt gerilimi düşük",
    "{ref} is a MOSFET for 10 V on its gate, and {lead} of {chip} gives it 3.3 V: with a real load it may stay off or get hot.": "{ref}, geytinde 10 V isteyen bir MOSFET; {chip} üzerindeki {lead} ise ona 3,3 V verir: gerçek bir yükle açılmayabilir veya ısınabilir.",
    "Take a logic-level MOSFET, such as an IRLZ44N, which has the same legs in the same order. For a MOSFET module, use a 5 V controller.": "Bacakları aynı sırada olan IRLZ44N gibi lojik seviyeli bir MOSFET kullanın. MOSFET modülü için 5 V'luk bir denetleyici kullanın.",
    "Add a Level Converter": "Seviye Dönüştürücü Ekle",
    "I2C wires at 5 V": "I2C hatları 5 V'ta",
    "{ref} holds SDA and SCL up to the {volts} V it runs on, and {first} and {second} of {chip} take 3.3 V. It often works all the same, but the controller's maker does not allow it.": "{ref} SDA ve SCL hatlarını beslendiği {volts} V'a çekiyor, {chip} üzerindeki {first} ve {second} ise 3,3 V kaldırır. Çoğu zaman yine de çalışır, ama denetleyicinin üreticisi buna izin vermiyor.",
    "Run the part on 3.3 V if it can, or put a level converter in its two wires. Two resistors are no help here, since both ends talk on them.": "Parça çalışabiliyorsa 3,3 V ile besleyin; yoksa iki hattın arasına bir seviye dönüştürücü koyun. Burada iki direnç işe yaramaz, çünkü bu hatlarda iki uç da konuşur.",
    "Change One Address": "Birinin Adresini Değiştir",
    "I2C on the wrong pins": "I2C yanlış pinlerde",
    "{ref}'s SDA and SCL go to {first} and {second} of {chip}. The I2C that Wire uses is on its {sda} (SDA) and {scl} (SCL), so Wire does not find it.": "{ref} parçasının SDA ve SCL uçları {chip} üzerinde {first} ve {second} pinlerine gidiyor. Wire'ın kullandığı I2C ise {sda} (SDA) ve {scl} (SCL) pinlerinde, bu yüzden Wire onu bulamaz.",
    "{ref}'s {line} goes to {first} of {chip}. The I2C that Wire uses is on its {sda} (SDA) and {scl} (SCL), so Wire does not find it.": "{ref} parçasının {line} ucu {chip} üzerinde {first} pinine gidiyor. Wire'ın kullandığı I2C ise {sda} (SDA) ve {scl} (SCL) pinlerinde, bu yüzden Wire onu bulamaz.",
    "Move its SDA and SCL to those two pins. On others it needs a library that makes I2C in software.": "SDA ve SCL uçlarını o iki pine taşıyın. Başka pinlerde I2C'yi yazılımla yapan bir kitaplık gerekir.",
    "Data wire with no pull-up": "Yukarı çekme direnci olmayan veri hattı",
    "{ref} pin {pin_no} (DQ) has no resistor up to its supply, so nothing on {net} is heard. It takes one of about 4.7k, whatever the number of sensors on it.": "{ref} parçasının {pin_no}. pininden (DQ) beslemesine giden bir direnç yok, bu yüzden {net} üzerindeki hiçbir şey duyulmaz. Üzerinde kaç sensör olursa olsun yaklaşık 4,7k'lık tek bir direnç ister.",
    "Put about 4.7k between the data wire and the sensor's supply.": "Veri hattı ile sensörün beslemesi arasına yaklaşık 4,7k koyun.",
    "Pin roles don't fit the package": "Pin görevleri kılıfa uymuyor",
    # -- where a figure of the power budget is from (ui/engine_text.BUDGET_TEMPLATES)
    "Espressif ESP32-WROOM-32: average 80 mA with Wi-Fi in use; ESP32-WROOM-32E v2.1: 379 mA peak sending 802.11b": "Espressif ESP32-WROOM-32: Wi-Fi kullanılırken ortalama 80 mA; ESP32-WROOM-32E v2.1: 802.11b gönderirken tepe 379 mA",
    "Espressif ESP32-S3-WROOM-1 v1.8: 95 mA receiving Wi-Fi; 355 mA peak sending 802.11b": "Espressif ESP32-S3-WROOM-1 v1.8: Wi-Fi alırken 95 mA; 802.11b gönderirken tepe 355 mA",
    "Espressif ESP32-C3-MINI-1 v2.3: 82 mA receiving Wi-Fi; 350 mA peak sending 802.11b": "Espressif ESP32-C3-MINI-1 v2.3: Wi-Fi alırken 82 mA; 802.11b gönderirken tepe 350 mA",
    "Ai-Thinker ESP32-CAM at 5 V: 180 mA with the flash off, 310 mA with it at its brightest": "Ai-Thinker ESP32-CAM, 5 V ile: flaş kapalıyken 180 mA, en parlakken 310 mA",
    "Espressif ESP8266EX v7: average 80 mA; 170 mA sending 802.11b": "Espressif ESP8266EX v7: ortalama 80 mA; 802.11b gönderirken 170 mA",
    "Arduino's store page: 19 mA for the board; its manual gives no figure, and a copy differs": "Arduino mağaza sayfası: kart için 19 mA; kılavuzunda sayı yok, kopya kartlarda değişir",
    "Atmel ATmega328P at 16 MHz and 5 V: the chip alone, not the board's LED": "Atmel ATmega328P, 16 MHz ve 5 V ile: yalnız çip, kartın LED'i hariç",
    "Atmel ATmega32U4 at 8 MHz and 5 V: the chip alone, and it runs at 16": "Atmel ATmega32U4, 8 MHz ve 5 V ile: yalnız çip; kartta 16 MHz ile çalışır",
    "Raspberry Pi RP2040 and Pico data sheets at 5 V: both cores busy at 125 MHz; at most, playing video, with the board that shows it": "Raspberry Pi RP2040 ve Pico veri sayfaları, 5 V ile: iki çekirdek 125 MHz'te çalışırken; en çok, video oynatırken, görüntüyü veren kartla birlikte",
    "ST STM32F103x8 at 72 MHz with everything in it on: the chip alone": "ST STM32F103x8, 72 MHz ile, içindeki her şey açıkken: yalnız çip",
    "Atmel ATmega328P: active at 16 MHz and 5 V": "Atmel ATmega328P: 16 MHz ve 5 V ile çalışırken",
    "Atmel ATtiny85: active at 8 MHz and 5 V": "Atmel ATtiny85: 8 MHz ve 5 V ile çalışırken",
    "Nordic nRF24L01+: receiving at 2 Mbps; 11.3 mA sending at 0 dBm": "Nordic nRF24L01+: 2 Mbps ile alırken; 0 dBm ile gönderirken 11,3 mA",
    "HC-12 manual v1.18: 16 mA idle in FU3; 100 mA sending": "HC-12 kılavuzu v1.18: FU3 kipinde boştayken 16 mA; gönderirken 100 mA",
    "u-blox NEO-6: tracking at 3 V, and the most it takes; the module alone": "u-blox NEO-6: 3 V ile uydu izlerken ve en çok çektiği; yalnız modül",
    "HC-SR04 data sheet: working current": "HC-SR04 veri sayfası: çalışma akımı",
    "HC-SR501 data sheet: under 50 uA at rest; the 65 mA in some copies is more than its regulator gives": "HC-SR501 veri sayfası: dururken 50 uA altında; bazı kopyalarındaki 65 mA, regülatörünün verebileceğinden fazla",
    "Aosong DHT11: measuring": "Aosong DHT11: ölçerken",
    "Aosong AM2302: measuring": "Aosong AM2302: ölçerken",
    "Maxim DS18B20: converting; nothing to speak of between": "Maxim DS18B20: dönüştürürken; arada yok denecek kadar az",
    "TI LM35: under 60 uA": "TI LM35: 60 uA altında",
    "Analog Devices TMP36: 50 uA at most": "Analog Devices TMP36: en çok 50 uA",
    "Allegro A3144: output off": "Allegro A3144: çıkış kapalıyken",
    "Vishay TSOP382: at 3.3 V in the dark": "Vishay TSOP382: karanlıkta, 3,3 V ile",
    "Allegro ACS712: at 5 V": "Allegro ACS712: 5 V ile",
    "InvenSense MPU-6050: gyroscope, accelerometer and DMP on; not the board's LED": "InvenSense MPU-6050: jiroskop, ivmeölçer ve DMP açıkken; kartın LED'i hariç",
    "Sensirion SCD4x at 3.3 V: average of one measurement in 5 s, and its peak": "Sensirion SCD4x, 3,3 V ile: 5 saniyede bir ölçümün ortalaması ve tepesi",
    "Rohm BH1750FVI: measuring": "Rohm BH1750FVI: ölçerken",
    "Sensirion SHT3x: measuring": "Sensirion SHT3x: ölçerken",
    "ST VL53L0X: ranging, and its peak with the laser on": "ST VL53L0X: mesafe ölçerken ve lazer açıkken tepesi",
    "ST VL53L1X: average while ranging": "ST VL53L1X: mesafe ölçerken ortalama",
    "ams CCS811: while its heater is on": "ams CCS811: ısıtıcısı açıkken",
    "ST LSM6DS3: both sensors at full rate": "ST LSM6DS3: iki sensör de tam hızda",
    "Bosch BNO055: nine axes at 100 Hz": "Bosch BNO055: 100 Hz ile dokuz eksen",
    "TI INA219: the chip": "TI INA219: yalnız çip",
    "TI ADS1115: converting": "TI ADS1115: dönüştürürken",
    "Avia HX711: under 1.5 mA; the load cell it feeds is not in it": "Avia HX711: 1,5 mA altında; beslediği yük hücresi hariç",
    "Microchip MCP4725: output not loaded": "Microchip MCP4725: çıkışı yüksüzken",
    "NXP MFRC522: digital, analog and transmitter supplies with the field on": "NXP MFRC522: alan açıkken sayısal, analog ve verici beslemeleri",
    "Bosch BMP280: during a pressure measurement; microamperes between them": "Bosch BMP280: basınç ölçerken; arada mikroamperler",
    "Univision UG-2864HSWEG01: 17.3 mA typical, 28.9 mA at its brighter setting": "Univision UG-2864HSWEG01: tipik 17,3 mA, daha parlak ayarda 28,9 mA",
    "Waveshare's page for the module: 26 mA at 5 V with its light on; Winstar WH1602B: 41.5 mA at most, 40 of them its white light": "Waveshare'in modül sayfası: 5 V'ta ışığı açıkken 26 mA; Winstar WH1602B: en çok 41,5 mA, bunun 40'ı beyaz ışığı",
    "Xiamen Ocular GDM1602K: the display without its light": "Xiamen Ocular GDM1602K: ışığı hariç ekran",
    "Maxim MAX7219: every LED on at 40 mA a segment": "Maxim MAX7219: her LED açık, segment başına 40 mA",
    "Maxim MAX7219, four of them: every LED on at 40 mA a segment": "Maxim MAX7219, dört tane: her LED açık, segment başına 40 mA",
    "Songle SRD-05VDC-SL-C: its coil at 5 V": "Songle SRD-05VDC-SL-C: 5 V ile bobini",
    "Songle SRD-05VDC-SL-C: both coils at 5 V": "Songle SRD-05VDC-SL-C: 5 V ile iki bobin",
    "Songle SRD-05VDC-SL-C: four coils at 5 V": "Songle SRD-05VDC-SL-C: 5 V ile dört bobin",
    "DFPlayer Mini data sheet: standing by; playing depends on the speaker": "DFPlayer Mini veri sayfası: beklerken; çalarken hoparlöre bağlı",
    "TI NE555: no load, output low": "TI NE555: yüksüz, çıkış alçakken",
    "TI NE556 at 5 V: no load, outputs low": "TI NE556, 5 V ile: yüksüz, çıkışlar alçakken",
    "TI TLC555 at 5 V": "TI TLC555, 5 V ile",
    "TI LM358B: both amplifiers": "TI LM358B: iki yükselteç birlikte",
    "TI LM324: four amplifiers at 30 V": "TI LM324: 30 V ile dört yükselteç",
    "TI LM311 at +-15 V": "TI LM311, +-15 V ile",
    "TI TL071 at +-15 V": "TI TL071, +-15 V ile",
    "TI TL072 at +-15 V: both amplifiers": "TI TL072, +-15 V ile: iki yükselteç birlikte",
    "TI TL074 at +-15 V: four amplifiers": "TI TL074, +-15 V ile: dört yükselteç",
    "TI TL081 at +-15 V": "TI TL081, +-15 V ile",
    "TI TL082 at +-15 V: both amplifiers": "TI TL082, +-15 V ile: iki yükselteç birlikte",
    "TI NE5532: both amplifiers": "TI NE5532: iki yükselteç birlikte",
    "TI LM741 at +-15 V": "TI LM741, +-15 V ile",
    "TI LM386 at 6 V: no signal; loud, it takes what its speaker does": "TI LM386, 6 V ile: sinyal yokken; yüksek seste hoparlörün aldığını çeker",
    "Microchip MCP3008: converting at 5 V": "Microchip MCP3008: 5 V ile dönüştürürken",
    "Microchip MCP23017: 1 mA at most": "Microchip MCP23017: en çok 1 mA",
    "TI PCF8574: at 100 kHz": "TI PCF8574: 100 kHz ile",
    "onsemi MC78L00A, TO-92: 200 C/W": "onsemi MC78L00A, TO-92: watt başına 200 °C",
    "onsemi MC7800, TO-220 with no heatsink: 65 C/W": "onsemi MC7800, soğutucusuz TO-220: watt başına 65 °C",
    "onsemi MC7900, TO-220 with no heatsink: 65 C/W": "onsemi MC7900, soğutucusuz TO-220: watt başına 65 °C",
    "onsemi LM317, TO-220 with no heatsink: 65 C/W": "onsemi LM317, soğutucusuz TO-220: watt başına 65 °C",
    "onsemi LM337, TO-220 with no heatsink: 65 C/W": "onsemi LM337, soğutucusuz TO-220: watt başına 65 °C",
    "ST LD1117, TO-220: 50 C/W": "ST LD1117, TO-220: watt başına 50 °C",
    "Microchip MCP1700, TO-92: 92 C/W": "Microchip MCP1700, TO-92: watt başına 92 °C",
    "Microchip MCP1702, TO-92: 131.9 C/W": "Microchip MCP1702, TO-92: watt başına 131,9 °C",
    "Energizer 522, alkaline 9 V, down to 4.8 V": "Energizer 522, alkalin 9 V, 4,8 V'a inene kadar",
    "Energizer E91, alkaline AA, down to 0.8 V a cell": "Energizer E91, alkalin AA, pil başına 0,8 V'a inene kadar",
    "Energizer CR2032, at 0.19 mA down to 2 V": "Energizer CR2032, 0,19 mA ile 2 V'a inene kadar",
    "a USB 2.0 port; a charger gives what is printed on it": "USB 2.0 portu; şarj aleti üzerinde yazanı verir",
    "Arduino Nano pinout: 50 mA from its 3.3 V pin": "Arduino Nano pin şeması: 3,3 V pininden 50 mA",
    "Raspberry Pi Pico data sheet: under 300 mA from its 3V3 pin": "Raspberry Pi Pico veri sayfası: 3V3 pininden 300 mA altında",
    "Energizer 522, alkaline 9 V: its hours at 620 and 270 ohm, down to where the circuit stops": "Energizer 522, alkalin 9 V: 620 ve 270 ohm ile verdiği saatler, devrenin durduğu gerilime kadar",
    "Aerosemi MT3608: 80 % of it gets through from 3 V, 90 % from 4 V and 92 % from 5 V": "Aerosemi MT3608: 3 V girişte %80'i, 4 V'ta %90'ı, 5 V'ta %92'si çıkışa geçer",
    "XLSEMI XL6009: 92 % of it gets through, from 12 V to 18.5 V": "XLSEMI XL6009: 12 V'tan 18,5 V'a çıkarken %92'si çıkışa geçer",
    "TI LM2596: 73 % of it gets through at 3 V out, 80 % at 5 V and 90 % at 12 V, and 5 mA of its own": "TI LM2596: 3 V çıkışta %73'ü, 5 V'ta %80'i, 12 V'ta %90'ı geçer; kendisi 5 mA çeker",
    "Adafruit's NeoPixel guide: 60 mA an LED at its brightest white; a V6 takes 36 by Worldsemi's page": "Adafruit NeoPixel rehberi: en parlak beyazda LED başına 60 mA; Worldsemi'nin sayfasına göre V6 36 mA çeker",
    "how many LEDs it has is not written on it": "üzerinde kaç LED olduğu yazmıyor",
    "nothing feeds it, so there is no telling what it would take": "onu besleyen bir şey yok, bu yüzden ne çekeceği bilinmiyor",
    # -- what a program says on I2C (ui/engine_text.TRAFFIC_TEMPLATES)
    "{who} answers": "{who} cevap veriyor",
    "{ref}'s program calls I2C address 0x{address:02X} and nobody answers: no part on these wires can be there": "{ref} programı 0x{address:02X} I2C adresini çağırıyor ve cevap veren yok: bu hattaki hiçbir parça o adreste olamaz",
    "{ref} does not answer on I2C: its {pin} goes to no pin of the chip": "{ref} I2C'de cevap vermiyor: {pin} ucu çipin hiçbir pinine gitmiyor",
    "{ref} does not answer on I2C: it has no power": "{ref} I2C'de cevap vermiyor: beslemesi yok",
    "{ref} does not answer on I2C: its supply is too low for it": "{ref} I2C'de cevap vermiyor: beslemesi ona yetmeyecek kadar düşük",
    "{ref} does not answer on I2C: {pin}, which its wires go through, has no power": "{ref} I2C'de cevap vermiyor: hatlarının geçtiği {pin} beslenmiyor",
    "{ref} does not answer on I2C: its {pin} pin keeps it off": "{ref} I2C'de cevap vermiyor: {pin} pini onu kapalı tutuyor",
    "{ref} hears nothing on SPI: its {pin} goes to no pin of the chip": "{ref} SPI'da bir şey duymuyor: {pin} ucu çipin hiçbir pinine gitmiyor",
    "{ref} hears nothing on SPI: the chip's SPI is on other pins ({pin})": "{ref} SPI'da bir şey duymuyor: çipin SPI'ı başka pinlerde ({pin})",
    "{ref} hears nothing on SPI: it has no power": "{ref} SPI'da bir şey duymuyor: beslemesi yok",
    "{ref} hears nothing on SPI: its supply is too low for it": "{ref} SPI'da bir şey duymuyor: beslemesi ona yetmeyecek kadar düşük",
    "{ref} hears nothing on SPI: its {pin} pin keeps it off": "{ref} SPI'da bir şey duymuyor: {pin} pini onu kapalı tutuyor",
    "{ref} hears nothing on SPI: the program never pulls its {pin} low": "{ref} SPI'da bir şey duymuyor: program {pin} ucunu hiç LOW yapmıyor",
    "the I2C address in its value is not one it can have, so it is taken to be where it is as sold": "değerinde yazan I2C adresi onun olabileceği bir adres değil, bu yüzden satıldığı adreste sayılıyor",
    "nobody answers: {others} is there, with its SDA and SCL the wrong way round": "cevap veren yok: {others} orada ama SDA ve SCL'si ters bağlı",
    "nobody answers: {others} is there, but its {lead} goes to no pin of the chip": "cevap veren yok: {others} orada ama {lead} ucu çipin hiçbir pinine gitmiyor",
    "nobody answers: {others} is there, but its supply is too low for it": "cevap veren yok: {others} orada ama beslemesi ona yetmeyecek kadar düşük",
    "nobody answers: {others} is behind {lead}, which has no power": "cevap veren yok: {others}, beslenmeyen {lead} parçasının arkasında",
    "nobody answers: {others} has power, but its {lead} pin keeps it off": "cevap veren yok: {others} besleniyor ama {lead} pini onu kapalı tutuyor",
    "hears what the program sends": "programın gönderdiğini duyuyor",
    "is never selected: the program does not pull its {lead} low, which is on {at}": "hiç seçilmiyor: program {at} pinindeki {lead} ucunu LOW yapmıyor",
    "hears nothing: the chip's SPI is on other pins ({at})": "bir şey duymuyor: çipin SPI'ı başka pinlerde ({at})",
    "hears nothing: its {lead} goes to no pin of the chip": "bir şey duymuyor: {lead} ucu çipin hiçbir pinine gitmiyor",
    "hears nothing: it has no power": "bir şey duymuyor: beslemesi yok",
    "hears nothing: its supply is too low for it": "bir şey duymuyor: beslemesi ona yetmeyecek kadar düşük",
    "hears nothing: its {lead} pin keeps it off": "bir şey duymuyor: {lead} pini onu kapalı tutuyor",
    "hears nothing: its ground is not joined to the chip's": "bir şey duymuyor: GND'si çipinkine bağlı değil",
    "is not heard: {at} holds the MISO wire": "duyulmuyor: MISO hattını {at} tutuyor",
    "{ref} is said to be at I2C address {address}, where a display like this cannot be: one with a PCF8574 on its back is at 0x20 to 0x27, and one with a PCF8574A at 0x38 to 0x3F. It is taken to be at {at}.": "{ref} değerinde {address} I2C adresi yazıyor ama böyle bir ekran o adreste olamaz: arkasında PCF8574 olan 0x20–0x27, PCF8574A olan 0x38–0x3F arasındadır. {at} adresinde sayılıyor.",
    "{ref} is said to be at I2C address {address}, where a display like this cannot be: it is at 0x3C or 0x3D. It is taken to be at {at}.": "{ref} değerinde {address} I2C adresi yazıyor ama böyle bir ekran o adreste olamaz: 0x3C ya da 0x3D adresindedir. {at} adresinde sayılıyor.",
    "Impossible I2C address": "Olmayacak bir I2C adresi",
    "Write the address your module has in its value, such as LCD1602 I2C 0x3F. A sketch that scans the I2C wires prints it.": "Modülünüzün adresini değerine yazın, örneğin LCD1602 I2C 0x3F. I2C hattını tarayan bir program adresi ekrana yazar.",
    "nobody answers: nothing is on these two wires": "cevap veren yok: bu iki hatta hiçbir parça yok",
    "nobody answers: nothing on these wires has this address": "cevap veren yok: bu hattaki hiçbir parçanın adresi bu değil",
    "nobody answers, and the program never calls {others}": "cevap veren yok; programın hiç çağırmadığı parça: {others}",
    "nobody answers: on other pins than the program uses there is {others}": "cevap veren yok; programın kullanmadığı pinlere bağlı olan: {others}",
    "nobody answers: {others} is there and has no power": "cevap veren yok: {others} orada ama beslemesi yok",
    "nobody answers: {others} is there, but its ground is not joined to the chip's": "cevap veren yok: {others} orada ama GND'si çipinkine bağlı değil",
    "nobody answers: {others} is behind a channel of a multiplexer that the program has not opened": "cevap veren yok: {others} bir çoklayıcının, programın açmadığı bir kanalında",
    "nobody answers: {others} is there, and was busy each time": "cevap veren yok: {others} orada ama her seferinde meşguldü",
    "nobody answers: {others} is there, but is not simulated": "cevap veren yok: {others} orada ama simüle edilmiyor",
    'writes "{text}"': 'yazıyor: "{text}"',
    "clears the screen": "ekranı siliyor",
    "goes to row {row}, column {column}": "{row}. satır, {column}. sütuna geçiyor",
    "switches the display on": "ekranı açıyor",
    "switches the display off": "ekranı kapatıyor",
    "switches the light on": "arka ışığı yakıyor",
    "switches the light off": "arka ışığı söndürüyor",
    "sets the display up": "ekranı ayarlıyor",
    "says where to draw": "nereye çizileceğini söylüyor",
    "sends {count} bytes of picture": "{count} baytlık görüntü gönderiyor",
    "sends {count} bytes of picture, all of it dark": "{count} baytlık görüntü gönderiyor, hepsi karanlık",
    "reads {count} bytes from {register}: {purpose}": "{register} yazmacından {count} bayt okuyor: {purpose}",
    "reads {count} bytes from {register}": "{register} yazmacından {count} bayt okuyor",
    "reads {count} bytes, going on where it was": "kaldığı yerden {count} bayt okuyor",
    "writes {value} to {register}: {purpose}": "{register} yazmacına {value} yazıyor: {purpose}",
    "writes {value} to {register}": "{register} yazmacına {value} yazıyor",
    "writes {count} bytes to {register}: {purpose}": "{register} yazmacından başlayarak {count} bayt yazıyor: {purpose}",
    "writes {count} bytes to {register}": "{register} yazmacından başlayarak {count} bayt yazıyor",
    "asks for {register}: {purpose}": "{register} yazmacını istiyor: {purpose}",
    "asks for {register}": "{register} yazmacını istiyor",
    "sends one byte of picture": "bir baytlık görüntü gönderiyor",
    "sends one byte of picture, all of it dark": "bir baytlık görüntü gönderiyor, hepsi karanlık",
    "reads one byte from {register}: {purpose}": "{register} yazmacından bir bayt okuyor: {purpose}",
    "reads one byte from {register}": "{register} yazmacından bir bayt okuyor",
    "reads one byte, going on where it was": "kaldığı yerden bir bayt okuyor",
    "which chip it is": "hangi çip olduğu",
    "its calibration": "kalibrasyonu",
    "how it measures": "nasıl ölçeceği",
    "whether it is measuring": "ölçüm yapıp yapmadığı",
    "start over": "baştan başlatma",
    "what it measures": "ölçtüğü değer",
    "asleep or awake": "uykuda mı, uyanık mı",
    "the time": "saat ve tarih",
    "its settings": "ayarları",
    "memory of the program's own": "programın kendi belleği",
    "how warm it is": "sıcaklığı",
    "in the simulation": "simülasyonda",
    "in the simulation, with the pin that turns it on held there": "simülasyonda, onu açan pin o seviyede tutulurken",
    "in the simulation, with its button pressed or its sensor at the other end": "simülasyonda, düğmesine basılıyken ya da sensörü öbür uçtayken",
    "in the simulation, averaged": "simülasyonda, ortalama",
    "no figure for it at hand": "bunun için elde değer yok",
    "what is plugged in there is not on the sheet": "oraya ne takıldığı şemada yok",
    "no figure for how it cools without a heatsink": "soğutucusuz nasıl soğuduğuna dair değer yok",
    "no figure for how it cools": "nasıl soğuduğuna dair değer yok",
    "its capacity is not written on it, and differs from one to the next": "kapasitesi üzerinde yazmıyor ve pilden pile değişir",
    "what it gives {net} and {ma} mA of its own": "{net} netine verdiği ve kendi çektiği {ma} mA",
    "what it gives {net}": "{net} netine verdiği",
    "written on {ref}: {value}": "{ref} üzerinde yazan: {value}",
    "written on {net}": "{net} üzerinde yazan",
    "{value}: what it is made for": "{value}: verebileceği en yüksek akım",
    # -- the circuit's findings, said where they are shown (ui/engine_text.FINDING_TEMPLATES)
    "Coil with no diode": "Diyotsuz bobin",
    "Add a Diode": "Diyot Ekle",
    "Put a 1N4007 across the coil, its banded end on the supply. Without it the transistor takes the kick each time it lets go. An ULN2003 has the diodes inside, with COM as their banded end.": "Bobinin iki ucuna bir 1N4007 bağlayın, çizgili ucu beslemeye gelsin. O olmadan transistör her bıraktığında bobinin tepmesini yer. ULN2003 bu diyotları içinde taşır; çizgili uçları COM bacağıdır.",
    "{ref} is the wrong way round: its - is on {net} and its + on {chip}.": "{ref} ters bağlı: eksi ucu {net} netinde, artı ucu {chip} parçasında.",
    "{ref} is the wrong way round: whenever {chip} is on, it is a short circuit. Its banded end belongs on {net}.": "{ref} ters bağlı: {chip} her açıldığında kısa devre olur. Çizgili ucu {net} netine gelmeli.",
    "{ref} is the wrong way round: current goes through it past {ref_b}, which then cannot hold its voltage. Its banded end belongs on {net}.": "{ref} ters bağlı: akım onun üzerinden {ref_b} parçasını atlayıp geçer ve regülatör gerilimini tutamaz. Çizgili ucu {net} netine gelmeli.",
    "{ref} is the wrong way round: like this it joins {net} to {net_b}, a short circuit. Its banded end belongs on {net_c}.": "{ref} ters bağlı: böyle {net} ile {net_b} netlerini birleştirir, yani kısa devre olur. Çizgili ucu {net_c} netine gelmeli.",
    "{ref} is the wrong way round: current from {net} goes straight through it as through an ordinary diode, so it holds no voltage. Its banded end belongs on {net_b}.": "{ref} ters bağlı: {net} netinden gelen akım içinden sıradan bir diyottaki gibi geçip gider, bu yüzden gerilimi tutmaz. Çizgili ucu {net_b} netine gelmeli.",
    "{ref} stays on whatever the program does: its {lead} is on {volts} V, and {name} of {chip} goes up to {limit} V only, which does not switch it off.": "{ref} program ne yaparsa yapsın açık kalır: {lead} bacağı {volts} V üzerinde, {chip} parçasının {name} pini ise en çok {limit} V verir; bu onu kapatmaya yetmez.",
    "Let the pin drive a small NPN, such as a BC547, that pulls the base or gate down, and bring that up to the supply with 10k. The load is then on while the pin is HIGH.": "Pine BC547 gibi küçük bir NPN sürdürün; beyzi ya da geyti o aşağı çeksin, 10k direnç de beslemeye geri çeksin. O zaman yük, pin HIGH iken çalışır.",
    "{chip}'s {name} only pulls down and never gives power: {ref}, which goes from it to ground, gets nothing.": "{chip} parçasının {name} çıkışı yalnızca toprağa çeker, hiç güç vermez; {ref} ise ondan toprağa gittiği için hiçbir şey almaz.",
    "{chip}'s {name} only pulls down, and nothing brings {net} up, so {ref} is never switched on.": "{chip} parçasının {name} çıkışı yalnızca toprağa çeker ve {net} netini yukarı çeken bir şey yok; bu yüzden {ref} hiç açılmaz.",
    "{chip} is made for a display with a common cathode, and {ref} has a common anode: it stays dark or lights the wrong segments.": "{chip} ortak katotlu göstergeler içindir, {ref} ise ortak anotlu: gösterge karanlık kalır ya da yanlış çizgileri yakar.",
    "{chip} is made for a display with a common anode, and {ref} has a common cathode: it stays dark or lights the wrong segments.": "{chip} ortak anotlu göstergeler içindir, {ref} ise ortak katotlu: gösterge karanlık kalır ya da yanlış çizgileri yakar.",
    "{refs} in a row need about {volts} V to light, and {net} has {limit} V.": "Art arda bağlı {refs} yanmak için yaklaşık {volts} V ister, {net} netinde ise {limit} V var.",
    "{ref} needs about {volts} V to light, and {net} has {limit} V.": "{ref} yanmak için yaklaşık {volts} V ister, {net} netinde ise {limit} V var.",
    "Put the load between the supply and that output. A transistor behind it needs a resistor of 10k from its base or gate to the supply.": "Yükü besleme ile o çıkışın arasına bağlayın. Arkasında bir transistör varsa beyzinden ya da geytinden beslemeye 10k bir direnç gerekir.",
    "Take the other kind of the same display. Its common pins then go to ground for a common cathode, and to the supply for a common anode.": "Aynı göstergenin öteki türünü alın. Ortak bacakları ortak katotluda toprağa, ortak anotluda beslemeye gider.",
    "Put fewer LEDs in one row and give each row its own resistor, or feed them from a higher supply.": "Bir sıraya daha az LED koyup her sıraya kendi direncini verin ya da onları daha yüksek bir beslemeden besleyin.",
    "Output never gives power": "Çıkış hiç güç vermiyor",
    "Wrong kind of display": "Yanlış türde gösterge",
    "Too few volts for the LED": "LED için voltaj yetersiz",
    "Move It to the Supply": "Beslemeye Taşı",
    "{chip} lets go of the coil of {ref} with its COM on nothing: the voltage then jumps and can kill the chip. Join COM to {net}.": "{chip}, {ref} bobinini COM bacağı boştayken bırakıyor: o anda voltaj sıçrar ve entegreyi bozabilir. COM bacağını {net} netine bağlayın.",
    "{chip}'s {name} is straight on {net}: a short circuit whenever it goes low.": "{chip} parçasının {name} çıkışı doğrudan {net} netinde: çıkış her düştüğünde kısa devre olur.",
    "{chip}'s {name} is straight on {net}: a short circuit whenever it goes high.": "{chip} parçasının {name} çıkışı doğrudan {net} netinde: çıkış her yükseldiğinde kısa devre olur.",
    "Take that wire off, and put what the output works for between the two. A timer's DIS has its resistor to the supply, and is not on it.": "O kabloyu sökün ve çıkışın çalıştıracağı şeyi ikisinin arasına bağlayın. Zamanlayıcının DIS bacağı beslemeye doğrudan değil, bir dirençle gider.",
    "Output straight on a supply": "Çıkış doğrudan beslemede",
    "Join COM to the Supply": "COM Bacağını Beslemeye Bağla",
    "{ref} makes {volts} V, and {net} brings {limit} V to its OUT: that belongs on its IN.": "{ref} {volts} V üretir, {net} ise onun OUT bacağına {limit} V getiriyor: bu besleme IN bacağına gelmeli.",
    "{ref}'s {lead} goes to {name} of {chip} and its {first} to {net}: the two are the wrong way round.": "{ref} parçasının {lead} bacağı {chip} parçasının {name} pinine, {first} bacağı ise {net} netine gidiyor: ikisi yer değiştirmiş.",
    "{ref}'s ADJ is straight on {net}: it belongs between two resistors, and the supply on IN.": "{ref} parçasının ADJ bacağı doğrudan {net} netinde: o bacak iki direncin arasına, besleme ise IN bacağına gelmeli.",
    "{ref}'s {name} is on nothing, so nothing empties its capacitor: its output changes once and stays so.": "{ref} parçasının {name} bacağı boşta, bu yüzden kondansatörünü boşaltan bir şey yok: çıkışı bir kez değişir ve öyle kalır.",
    "{ref}'s {name} is on nothing, so once started it never knows when to stop.": "{ref} parçasının {name} bacağı boşta, bu yüzden bir kez başlayınca ne zaman duracağını bilmez.",
    "{ref}'s {name} is on nothing, so it starts by chance or never.": "{ref} parçasının {name} bacağı boşta, bu yüzden ya rastgele başlar ya da hiç başlamaz.",
    "{name} of {chip} reads nothing useful from {ref} alone: it takes a resistor from that pin to {net} to make a voltage of it.": "{chip} parçasının {name} pini yalnızca {ref} ile işe yarar bir şey okumaz: voltaj oluşması için o pinden {net} netine bir direnç gerekir.",
    "{ref} has no capacitors to ground: without them the chip may not start, or not each time.": "{ref} kristalinden toprağa giden kondansatör yok: onlar olmadan entegre çalışmaya başlamayabilir ya da her seferinde başlamaz.",
    "{netlist} all draw from {name} of {ref}, which has about half an ampere to give, and one servo that is held takes more.": "{netlist} hepsi {ref} parçasının {name} pininden besleniyor. O pin yaklaşık yarım amper verebilir, zorlanan tek bir servo ise daha fazlasını çeker.",
    "Hold the part the way its data sheet draws it before you count its legs: an LM317, a 7905 and an LD1117 each have them in another order than a 7805.": "Bacakları saymadan önce parçayı veri sayfasındaki çizimdeki gibi tutun: LM317, 7905 ve LD1117'nin bacak sırası 7805'inkinden farklıdır.",
    "In a timer that flashes, DIS goes between the two resistors on the way to the capacitor, and TRIG is joined to THR. In one that runs once, DIS is joined to the capacitor, and TRIG goes to the button.": "Yanıp söndüren zamanlayıcıda DIS, kondansatöre giden iki direncin arasına gelir, TRIG de THR ile birleştirilir. Bir kez çalışanda DIS kondansatöre, TRIG butona bağlanır.",
    "The sensor is one half of a voltage divider, and 10k is a good other half.": "Sensör bir voltaj bölücünün yarısıdır; öteki yarısı için 10k uygundur.",
    "Put 22 pF from each leg of the crystal to ground, as close to the chip as they go.": "Kristalin her bacağından toprağa, entegreye olabildiğince yakın 22 pF bağlayın.",
    "Give the servos 5 V of their own that can bring 1 A for each two of them, and join its - to the ground of the controller.": "Servolara, her iki servo için 1 A verebilen ayrı bir 5 V besleme bağlayın ve bu beslemenin - ucunu denetleyicinin toprağıyla birleştirin.",
    "Regulator's legs mixed up": "Regülatörün bacakları karışmış",
    "Timer with a pin left open": "Zamanlayıcının bir bacağı boşta",
    "Sensor with no resistor beside it": "Yanında direnci olmayan sensör",
    "{ref} needs at least {cap} µF from its OUT to ground: without it the voltage it makes is not steady.": "{ref} regülatörünün OUT bacağından toprağa en az {cap} µF gerekir: o olmadan verdiği gerilim sabit durmaz.",
    "Regulator with no capacitor on its output": "Çıkışında kondansatör olmayan regülatör",
    "Add a Capacitor": "Kondansatör Ekle",
    "Put it close to the regulator, its + on OUT. An electrolytic does it, and a larger one does no harm.": "Regülatöre yakın bağlayın, artı ucu OUT'a gelsin. Elektrolitik kondansatör yeterlidir, daha büyüğü zarar vermez.",
    "Crystal with no capacitors": "Kondansatörsüz kristal",
    "Too many servos on one pin": "Bir pinde fazla servo",
    "Join It to Ground": "Toprağa Bağla",
    "Add Two Capacitors": "İki Kondansatör Ekle",
    "It is not in the Library, and these do the same job. If you have that one itself, compare its pins with the ones drawn here first.": "Kütüphanede yok, ama bunlar aynı işi görür. Elinizde o parçanın kendisi varsa önce bacaklarını burada çizilenlerle karşılaştırın.",
    "It is made for more current than a board like this one carries. These do its job for less.": "Bu parça, böyle bir kartın taşıyabileceğinden fazla akım için yapılmış. Bunlar onun işini daha az akımla görür.",
    "It has the same pins with a larger glass. Draw one of these: the program is told the size, 20 letters in 4 rows.": "Bacakları aynıdır, yalnızca camı daha büyüktür. Bunlardan birini çizin: ekranın boyu programda söylenir, 4 satırda 20 harf.",
    "It is a surface-mount part, too small for this board's holes. These do its job.": "Bu, yüzeye lehimlenen bir parça ve kartın delikleri için çok küçük. Bunlar onun işini görür.",
    "It works on mains voltage, and that does not belong on a perfboard. A ready-made relay module keeps it away from your circuit.": "Bu parça şebeke gerilimiyle çalışır ve şebeke gerilimi delikli karta bağlanmaz. Hazır bir röle modülü onu devrenizden uzak tutar.",
    "A transformer stays off the board: its low voltage side comes in on a terminal. One of the ready circuits makes 5 V of it.": "Trafo kartın dışında durur: alçak gerilimli tarafı bir klemensle karta gelir. Hazır devrelerden biri ondan 5 V yapar.",
    "An Arduino Uno does not go into a board's holes. A Nano has the same chip and runs the same program.": "Arduino Uno kartın deliklerine oturmaz. Nano'da aynı entegre vardır ve aynı programı çalıştırır.",
    "This motor stays off the board. One of these drivers turns it, and its wires go to the driver's pins.": "Bu motor kartın dışında durur. Onu bu sürücülerden biri döndürür, kabloları da sürücünün pinlerine gider.",
    "{ref}'s leg {lead} is on nothing, and with only one leg joined no current goes through it.": "{ref} parçasının {lead} bacağı boşta. Yalnızca bir bacağı bağlıyken içinden akım geçmez.",
    "{ref}'s leg {lead} is on nothing: it switches only with all three of them joined.": "{ref} transistörünün {lead} bacağı boşta: ancak üç bacağı da bağlıyken anahtarlar.",
    "{ref}'s {lead} is on nothing: it is read over SDA and SCL together.": "{ref} parçasının {lead} bacağı boşta: SDA ve SCL'nin ikisi de gerekir.",
    "{ref}'s leg {lead} is on nothing, so turning it changes nothing: one end goes to the supply, the other to ground.": "{ref} potansiyometresinin {lead} bacağı boşta, bu yüzden çevirmek bir şey değiştirmez: bir ucu beslemeye, öteki toprağa gider.",
    "{ref}'s {lead} is on nothing, so nobody tells it what to play.": "{ref} parçasının {lead} bacağı boşta, bu yüzden ona ne çalacağını söyleyen yok.",
    "so it has no supply": "bu yüzden beslemesi yok",
    "A leg is on nothing": "Bir bacak boşta",
    "Click a pin that is joined and then this leg, or let the two share the name of a net.": "Önce bağlı olan bir pine, sonra bu bacağa tıklayın ya da ikisine aynı net adını verin.",
    "Transistor never switches off": "Transistör hiç kapanmıyor",
    "Add a Driver Transistor": "Sürücü Transistör Ekle",
    "{ref} is across the coil of {ref_b} the wrong way round: whenever {chip} is on, it is a short circuit. Its banded end belongs on {net}.": "{ref}, {ref_b} bobininin uçlarına ters bağlı: {chip} her açıldığında kısa devre olur. Çizgili ucu {net} netine gelmeli.",
    "{ref_b} switches the coil of {ref} with no diode across it: when it lets go, the voltage jumps and can kill the transistor. Put a diode across the coil, its banded end on {net}.": "{ref_b}, {ref} bobinini açıp kapatıyor ama bobinin iki ucunda diyot yok: transistör bıraktığı anda gerilim fırlar ve onu yakabilir. Bobinin iki ucuna bir diyot koyun, çizgili ucu {net} netine gelsin.",
    "{ref} has no value, so nothing says which one to fit.": "{ref} parçasının değeri yok; hangisinin takılacağı hiçbir yerde yazmıyor.",
    "{ref} is between {net} and {net_b} with no resistor: nothing limits its current, so it or the pin that feeds it can burn out.": "{ref}, {net} ile {net_b} arasında dirençsiz: akımını sınırlayan bir şey yok; kendisi ya da onu besleyen pin yanabilir.",
    "{ref} has roles for {covered} of {count} pins, so it is drawn as a numbered box.": "{ref} parçasının {count} pininden yalnızca {covered} tanesinin görevi var; bu yüzden numaralı bir kutu olarak çiziliyor.",
    "{ref} has a role for pin {pin_no}, which the package does not have, so it is drawn as a numbered box.": "{ref} parçasının {pin_no}. pinine görev verilmiş, ama kılıfında böyle bir pin yok; bu yüzden numaralı bir kutu olarak çiziliyor.",
    "{ref} has a role for pins {pinlist}, which the package does not have, so it is drawn as a numbered box.": "{ref} parçasının {pinlist} pinlerine görev verilmiş, ama kılıfında bu pinler yok; bu yüzden numaralı bir kutu olarak çiziliyor.",
    "{ref} is connected to nothing: no pin of it is on a net with another pin.": "{ref} hiçbir yere bağlı değil: hiçbir pini başka bir pinle aynı nette değil.",
    "Nothing brings {net} onto the board: all that is on it takes power. Wire a connector, a battery or a regulator to it and to ground.": "{net} hattını karta getiren bir şey yok: üzerindeki her şey güç alıyor. Ona ve toprağa bir konnektör, pil ya da regülatör bağlayın.",
    "Nothing brings power onto the board: no connector, terminal, battery clip or module is wired to {netlist}. Wire one to the supply and to ground.": "Karta güç getiren bir şey yok: {netlist} için hiçbir konnektör, klemens, pil klipsi ya da modül bağlı değil. Birini beslemeye ve toprağa bağlayın.",
    "{cable} lands on {ref} pin {pin_no}, which {footprint_id} does not have.": "{cable}, {ref} parçasının {pin_no}. pinine iniyor, ama {footprint_id} kılıfında böyle bir pin yok.",
    "{net} names {ref}, which is neither on the board nor in the design.": "{net} neti {ref} parçasına bağlanıyor, ama bu parça ne kartta ne de tasarımda yer alıyor.",
    "{net} names {ref} pin {pin_no}, which {footprint_id} does not have.": "{net} neti {ref} parçasının {pin_no}. pinine bağlanıyor, ama {footprint_id} kılıfında böyle bir pin yok.",
    "{net} reaches no pin at all.": "{net} neti hiçbir pine ulaşmıyor.",
    "{net} reaches only {ref} pin {pin_no}, so nothing switches {part} yet. Wire a controller's pin or a connector to it.": "{net} neti yalnızca {ref} parçasının {pin_no}. pinine ulaşıyor, yani {part} parçasını henüz açıp kapatan bir şey yok. Bir denetleyicinin pinini ya da bir konnektörü bağlayın.",
    "{net} reaches only {ref} pin {pin_no}, a supply with nothing else on it yet. Wire what gives it or what takes it; where that is there already, its label is spelled differently.": "{net} hattında şimdilik yalnızca {ref} parçasının {pin_no}. pini var. Bu hattı besleyen ya da ondan beslenen parçayı bağlayın; o parça zaten devredeyse etiketi farklı yazılmıştır.",
    "{net} comes out of {ref} pin {pin_no} and leads nowhere yet.": "{net} hattı {ref} parçasının {pin_no}. pininden çıkıyor ve henüz hiçbir yere gitmiyor.",
    "{net} is held up by {ref} and nothing else is on it yet.": "{net} hattını {ref} yukarı çekiyor ve hatta henüz başka bir şey yok.",
    "{net} comes from {ref} pin {pin_no} and nothing runs on it yet.": "{net} hattı {ref} parçasının {pin_no}. pininden geliyor ve henüz ondan beslenen bir şey yok.",
    "{net} reaches only {ref} pin {pin_no}, so it connects nothing. A label spelled differently on the pin it was meant for is the usual cause.": "{net} neti yalnızca {ref} parçasının {pin_no}. pinine ulaşıyor, bu yüzden hiçbir şeyi bağlamıyor. Sebebi genellikle asıl pindeki etiketin farklı yazılmış olmasıdır.",
    "{ref} pin {pin_no} ({pinname}) is connected to nothing, so the module shares no ground with the rest of the circuit.": "{ref} parçasının {pin_no}. pini ({pinname}) hiçbir yere bağlı değil, bu yüzden modül devrenin geri kalanıyla ortak bir toprak paylaşmıyor.",
    "{ref} pins {pinlist} ({pinname}) are connected to nothing, so the module shares no ground with the rest of the circuit.": "{ref} parçasının {pinlist} numaralı pinleri ({pinname}) hiçbir yere bağlı değil, bu yüzden modül devrenin geri kalanıyla ortak bir toprak paylaşmıyor.",
    "{ref} pin {pin_no} ({pinname}) is connected to nothing, {consequence}.": "{ref} parçasının {pin_no}. pini ({pinname}) hiçbir yere bağlı değil; {consequence}.",
    "{ref} pins {pinlist} ({pinname}) are connected to nothing, {consequence}.": "{ref} parçasının {pinlist} numaralı pinleri ({pinname}) hiçbir yere bağlı değil; {consequence}.",
    "{ref} pin {pin_no} ({pinname}) is connected to nothing, while pin {pin_b} ({pinname_b}) is. Every supply pin of a chip is meant to be connected.": "{ref} parçasının {pin_no}. pini ({pinname}) hiçbir yere bağlı değil, oysa {pin_b}. pini ({pinname_b}) bağlı. Bir entegrenin her besleme pini bağlanmalıdır.",
    "{ref} pin {pin_no} ({pinname}) is connected to nothing, while pins {pinlist} ({pinname_b}) are. Every supply pin of a chip is meant to be connected.": "{ref} parçasının {pin_no}. pini ({pinname}) hiçbir yere bağlı değil, oysa {pinlist} numaralı pinleri ({pinname_b}) bağlı. Bir entegrenin her besleme pini bağlanmalıdır.",
    "{ref} pin {pin_no} ({pinname}) is on {net}, a ground net: its supply is connected to ground.": "{ref} parçasının {pin_no}. pini ({pinname}) bir toprak neti olan {net} üzerinde: beslemesi toprağa bağlanmış.",
    "{ref} pin {pin_no} ({pinname}) is on {net}, a power net: its ground is connected to a supply.": "{ref} parçasının {pin_no}. pini ({pinname}) bir güç neti olan {net} üzerinde: toprağı bir beslemeye bağlanmış.",
    "{ref}'s + lead (pin {pin_no}) is on {net}, a ground net, and its - lead (pin {pin_b}) on {net_b}, a supply: it is drawn the wrong way round.": "{ref} parçasının + bacağı ({pin_no}. pin) bir toprak neti olan {net} üzerinde, - bacağı ({pin_b}. pin) ise bir besleme olan {net_b} üzerinde: ters çizilmiş.",
    "{ref}'s anode (pin {pin_no}) is on {net}, a ground net, and its cathode (pin {pin_b}) on {net_b}, a supply: it is drawn the wrong way round and will never light.": "{ref} parçasının anodu ({pin_no}. pin) bir toprak neti olan {net} üzerinde, katodu ({pin_b}. pin) ise bir besleme olan {net_b} üzerinde: ters çizilmiş ve hiç yanmaz.",
    "{ref} pin {pin_no} ({pinname}) is on {net}, but the part has nothing inside on that pin. Check whether the wire was meant for a pin beside it.": "{ref} parçasının {pin_no}. pini ({pinname}) {net} üzerinde, ama parçanın içinde bu pine bağlı hiçbir şey yok. Telin yanındaki bir pine mi gitmesi gerektiğine bakın.",
    "so the chip is not powered": "bu yüzden entegre beslenmiyor",
    "so the chip has no ground": "bu yüzden entegrenin toprağı yok",
    "so the chip has no supply": "bu yüzden entegrenin beslemesi yok",
    "so what it drives has no supply": "bu yüzden sürdüğü motorun ya da servonun beslemesi yok",
    "so its output is not regulated": "bu yüzden çıkışı ayarlanmıyor",
    "so the regulator has no input": "bu yüzden regülatörün girişi yok",
    "{names} and {count} more": "{names} ve {count} tane daha",
    "Set the Values": "Değerleri Gir",
    "Still without a value: {parts}. Select each and type its value in Properties: 470, 10k, 100nF.": "Henüz değeri olmayanlar: {parts}. Her birini seçip değerini Özellikler'e yazın: 470, 10k, 100nF.",
    "{count} without a value": "{count} değer eksik",
    "Type the value of {ref} and press Enter: 470, 10k, 100nF.": "{ref} için değeri yazıp Enter'a basın: 470, 10k, 100nF.",
    "{refs} and {count} more": "{refs} ve {count} tane daha",
    "Still connected to nothing: {parts}. Show Problems says which pins; join them on the sheet before the board.": "Hâlâ hiçbir yere bağlı değil: {parts}. Hangi pinler olduğunu Sorunları Göster söyler; karta geçmeden önce onları şemada bağlayın.",
    "Still to join: {parts}. Press C, then click a pin and the pin it connects to.": (
        "Bağlanacaklar: {parts}. C'ye basın, sonra bir pine ve bağlandığı pine tıklayın."
    ),
    "Still to join: {parts}. Press C, then click a pin on the board and the pin it "
    "connects to.": (
        "Bağlanacaklar: {parts}. C'ye basın, sonra karttaki bir pine ve bağlandığı pine "
        "tıklayın."
    ),
    "{count} still to join": "{count} bağlanacak",
    "Still connected to nothing: {parts}. Show Problems says which pins.": "Hâlâ hiçbir yere bağlı değil: {parts}. Hangi pinler olduğunu Sorunları Göster söyler.",
    "{count} still to do": "{count} yapılacak",
    "still to do": "yapılacak",
    "Redo Wiring of {net}": "{net} Kablolamasını Yeniden Yap",
    "{count} net kept its face": "{count} net yüzünde kaldı",
    "{count} nets kept their face": "{count} net yüzünde kaldı",
    "{count} net kept the face it prefers: how is in Problems": "{count} net tercih ettiği yüzde kablolandı: nasıl olduğu Sorunlar'da",
    "{count} nets kept the face they prefer: how is in Problems": "{count} net tercih ettiği yüzde kablolandı: nasıl olduğu Sorunlar'da",
    "Wired {face} on {kept} of its {total} connections.": "{total} bağlantısından {kept} tanesi {face} kablolandı.",
    "Wired {face}, as set.": "Ayarlandığı gibi {face} kablolandı.",
    "This board has no pads {face}, so all of it is wired {other}.": "Bu kartın {face} pedi yok; bu yüzden tamamı {other} kablolandı.",
    "All {total} of its connections are wired {other}: {covered} because a pin is under {parts} there, {open} because no clear way was found there.": "{total} bağlantısının tamamı {other} kablolandı: {covered} tanesi oradaki bir pini {parts} altında olduğu için, {open} tanesi orada açık bir yol bulunamadığı için.",
    "{off} of its {total} connections are wired {other}: {covered} because a pin is under {parts} there, {open} because no clear way was found there.": "{total} bağlantısından {off} tanesi {other} kablolandı: {covered} tanesi oradaki bir pini {parts} altında olduğu için, {open} tanesi orada açık bir yol bulunamadığı için.",
    "All of it is wired {other}: its pins {face} are under {parts}.": "Tamamı {other} kablolandı: {face} pinleri {parts} altında.",
    "{off} of its {total} connections are wired {other}: their pins {face} are under {parts}.": "{total} bağlantısından {off} tanesi {other} kablolandı: {face} pinleri {parts} altında.",
    "All of it is wired {other}: no clear way was found {face}.": "Tamamı {other} kablolandı: {face} açık bir yol bulunamadı.",
    "{off} of its {total} connections are wired {other}: no clear way was found for them {face}.": "{total} bağlantısından {off} tanesi {other} kablolandı: onlar için {face} açık bir yol bulunamadı.",
    "{net} prefers the component side.": "{net} parça yüzünü tercih ediyor.",
    "{net} prefers the solder side.": "{net} lehim yüzünü tercih ediyor.",
    "All of its copper is {other}. Copper already laid stays where it is until the net is wired again.": "Bakırının tamamı {other}. Döşenmiş bakır, net yeniden kablolanana kadar yerinde kalır.",
    "{count} nets are already wired off their face: Redo Wiring moves them": "{count} net zaten başka yüzde kablolu: Kablolamayı Yeniden Yap onları taşır",
    "{net} is already wired {other}: Redo Wiring of {net} moves it": "{net} zaten {other} kablolu: {net} Kablolamasını Yeniden Yap onu taşır",
    "Takes up this net's copper and wires it again with its Face as it is set. Asked first; one Ctrl+Z puts it back.": "Bu netin bakırını kaldırır ve Yüz ayarına göre yeniden kablolar. Önce sorulur; tek bir Ctrl+Z geri alır.",
    "Remove Wiring of {net}": "{net} Kablolamasını Kaldır",
    "Remove Wiring of {count} Nets": "{count} Netin Kablolamasını Kaldır",
    "{net} has no wiring to remove.": "{net} için kaldırılacak kablolama yok.",
    "Removed the wiring of {net} · Ctrl+Z brings it back": "{net} kablolaması kaldırıldı · Ctrl+Z ile geri getirebilirsiniz",
    "Conductors to remove: {removed}; to plan in their place: {planned}. Copper with no net "
    "assigned is left alone.": (
        "Kaldırılacak iletken: {removed}; yerlerine planlanacak: {planned}. Neti atanmamış "
        "bakıra dokunulmaz."
    ),
    "One Ctrl+Z puts it all back.": "Tek bir Ctrl+Z hepsini geri getirir.",
    "Placement refused": "Yerleşim reddedildi",
    "Wiring refused": "Kablolama reddedildi",
    "Redoing the wiring was refused": "Kablolamayı yeniden yapma reddedildi",
    "The guide has gaps": "Rehberde eksikler var",
    "About Perfboard Studio": "Perfboard Studio Hakkında",
    "Open www.medinstech.com": "www.medinstech.com adresini açar",
    # -- status bar ----------------------------------------------------------
    "hole": "delik",
    "component side": "parça yüzü",
    "solder side": "lehim yüzü",
    "mirrored": "aynalanmış",
    # -- a part's own properties ----------------------------------------------
    "Proper&ties…": "Ö&zellikler…",
    "Note": "Not",
    "Why this part is here, for whoever builds or mends it later": (
        "Neden burada? Kuracak ya da onaracak kişi için."
    ),
    "Saved with the board, shown when the pointer rests on the part, and printed at its "
    "step in the build guide.": (
        "Kartla birlikte kaydedilir; imleç parçanın üzerinde durunca görünür ve montaj "
        "rehberinde o parçanın adımına yazılır."
    ),
    "Reference": "Referans",
    "Value": "Değer",
    "Position": "Konum",
    "State": "Durum",
    "Pin 1 at": "1. pin",
    "Change…": "Değiştir…",
    "Rotation": "Dönüş",
    "Mirrored": "Aynalanmış",
    "Face": "Yüz",
    "Step {n} of {total}": "Adım {n} / {total}",
    "◀  Back": "◀  Geri",
    "Done, next  ▶": "Yapıldı, sıradaki  ▶",
    "Done  ✓": "Yapıldı  ✓",
    "1 step is not ticked yet": "1 adım henüz işaretlenmedi",
    "{n} steps are not ticked yet": "{n} adım henüz işaretlenmedi",
    "Go to Step {n}": "{n}. Adıma Git",
    "Every check is ticked too.": "Bütün ölçümler de işaretlendi.",
    "Checks not ticked yet. Measure each with the board in front of you, and tick it when it reads what it should.": (
        "Henüz işaretlenmemiş ölçümler. Her birini kart önünüzdeyken ölçün ve beklenen değeri "
        "okuyunca işaretleyin."
    ),
    "Save": "Kaydet",
    "Checks for this phase": "Bu aşamanın ölçümleri",
    "Cut list": "Kesim listesi",
    "Track cuts": "Şerit kesimleri",
    "Overview": "Genel bakış",
    "Wire to cut": "Kesilecek tel",
    "◀  Step by step": "◀  Adım adım",
    # The bench's assembly mode (ui/benchguide.py): the instruction, said from the step's facts.
    "Which way round": "Takma yönü",
    "Measure before power": "Güç vermeden önce ölçün",
    "With no power on the board, measure each pair on the list and tick it when it reads what it should.": (
        "Kartta güç yokken listedeki her çifti ölçün ve beklenen değeri okuyunca işaretleyin."
    ),
    "Do not power the board until this is right.": "Bu doğru olmadan karta güç vermeyin.",
    "What you should see": "Görmeniz gereken",
    "Space: done  ·  ← →: steps": "Boşluk: yapıldı  ·  ← →: adımlar",
    "Read aloud": "Sesli oku",
    "Read every step out loud as it comes. R reads this one again.": (
        "Her adımı sırası gelince sesli okur. R tuşu bu adımı yeniden okur."
    ),
    "Press it in with pin {pin} in {hole}, {count} pins in all.": "{pin}. pini {hole} deliğine gelecek şekilde takın; toplam {count} pin.",
    "Fit it from the solder side with pin {pin} in {hole}, {count} pins in all.": "Lehim yüzünden, {pin}. pini {hole} deliğine gelecek şekilde takın; toplam {count} pin.",
    "Fit it from the component side with pin {pin} in {hole}, {count} pins in all.": "Parça yüzünden, {pin}. pini {hole} deliğine gelecek şekilde takın; toplam {count} pin.",
    "{n} megohm": "{n} mega ohm",
    "{n} kilohm": "{n} kilo ohm",
    "{n} microhenries": "{n} mikro henri",
    "{n} millihenries": "{n} mili henri",
    "left edge": "sol kenar",
    "right edge": "sağ kenar",
    "top edge": "üst kenar",
    "bottom edge": "alt kenar",
    "plus": "artı",
    "minus": "eksi",
    "{part} pin {pin}": "{part}, {pin}. pin",
    "{n} megohms": "{n} mega ohm",
    "{n} kilohms": "{n} kilo ohm",
    "{n} ohms": "{n} ohm",
    "{n} picofarads": "{n} piko farad",
    "{n} nanofarads": "{n} nano farad",
    "{n} microfarads": "{n} mikro farad",
    "{n} millimetres": "{n} milimetre",
    "by": "çarpı",
    "Bands: {colours}": "Bantları: {colours}",
    "This computer has no voice for this language. On Windows, add one under Settings, Time and language, Speech.": (
        "Bu bilgisayarda Türkçe ses yok. Windows'ta Ayarlar, Zaman ve dil, Konuşma bölümünden ekleyebilirsiniz."
    ),
    "Solder side — turn the board over": "Lehim yüzü — kartı çevirin",
    "Bend the legs to {mm} mm apart.": "Bacakları {mm} mm aralıkla bükün.",
    "Fit it from the component side into {holes}.": "Parça yüzünden {holes} deliklerine takın.",
    "Fit it from the solder side into {holes}.": "Lehim yüzünden {holes} deliklerine takın.",
    "Turn the board over, solder each leg and trim it.": (
        "Kartı çevirin, her bacağı lehimleyin ve artığını kesin."
    ),
    "Solder each leg on the component side and trim it.": (
        "Her bacağı parça yüzünde lehimleyin ve artığını kesin."
    ),
    "Press it into {holes}.": "{holes} deliklerine bastırarak takın.",
    "Put its wires into {holes}, each in its own.": "Tellerini {holes} deliklerine, her birini kendi deliğine takın.",
    "Solder each wire on the other side and trim it.": "Her teli öbür yüzden lehimleyin ve artığını kesin.",
    "Cut {length} mm of AWG {awg} wire, {colour}, and strip {strip} mm off each end.": (
        "{length} mm AWG {awg} tel kesin ({colour}) ve iki ucundan {strip} mm soyun."
    ),
    "Cut {length} mm of bare AWG {awg} wire.": "{length} mm çıplak AWG {awg} tel kesin.",
    "Lay it from {a} to {b}, along the path in the picture.": (
        "{a} deliğinden {b} deliğine, resimdeki yoldan döşeyin."
    ),
    "Solder both ends.": "İki ucunu lehimleyin.",
    "Press both ends in.": "İki ucunu da bastırarak takın.",
    "Tin the pads from {a} to {b}.": "{a} deliğinden {b} deliğine kadar pedleri kalaylayın.",
    "Run solder along them into one unbroken line.": (
        "Lehimi pedler boyunca kesintisiz tek bir çizgi olacak şekilde yürütün."
    ),
    "Lay a bare wire along the pads from {a} to {b}.": (
        "{a} deliğinden {b} deliğine kadar pedlerin üzerine çıplak bir tel yatırın."
    ),
    "Solder it down at every pad it crosses.": "Üzerinden geçtiği her pede lehimleyin.",
    "Bend the leg along the pads from {a} to {b}.": (
        "Bacağı {a} deliğinden {b} deliğine kadar pedler boyunca bükün."
    ),
    "Drill out the copper at {hole}, turning the bit by hand.": (
        "{hole} deliğindeki bakırı, matkap ucunu elle çevirerek kazıyın."
    ),
    "Check with the meter that the strip is open across it.": (
        "Ölçü aletiyle şeridin orada kesildiğini kontrol edin."
    ),
    "Cut": "Kes",
    "Colour": "Renk",
    "Yellow": "Sarı",
    "Orange": "Turuncu",
    "Violet": "Mor",
    "Grey": "Gri",
    "Brown": "Kahverengi",
    "Custom…": "Özel…",
    "By net": "Nete göre",
    "Choose a wire colour": "Tel rengi seçin",
    "Applies to {count} wire; solder traces keep their copper colour.": (
        "{count} tele uygulanır; lehim yolları bakır rengini korur."
    ),
    "Applies to {count} wires; solder traces keep their copper colour.": (
        "{count} tele uygulanır; lehim yolları bakır rengini korur."
    ),
    "Pick any wire colour": "İstediğiniz bir tel rengini seçin",
    "Use the net's own wire colour": "Netin kendi tel rengini kullanır",
    "Strip": "Şerit",
    "A new design. Draw the circuit; the board it goes on is the next step, tried with the circuit on it.": (
        "Yeni bir tasarım. Devreyi çizin; gideceği kart bir sonraki adımda, devre üzerindeyken denenir."
    ),
    "{count} conductor on them goes and is planned again; copper with no net assigned is left alone. One Ctrl+Z puts it all back.": "Üzerlerindeki {count} iletken kaldırılıp yeniden planlanır; neti olmayan bakıra dokunulmaz. Tek Ctrl+Z hepsini geri alır.",
    "{count} conductors on them go and are planned again; copper with no net assigned is left alone. One Ctrl+Z puts it all back.": "Üzerlerindeki {count} iletken kaldırılıp yeniden planlanır; neti olmayan bakıra dokunulmaz. Tek Ctrl+Z hepsini geri alır.",
    "Locked": "Kilitli",
    "Kind": "Tür",
    "Type what the part is; Enter puts it on the sheet.": (
        "Parçanın ne olduğunu yazın; Enter onu şemaya koyar."
    ),
    "Holes": "Delikler",
    "Lies across": "Üzerinden geçtiği",
    "Bent lead": "Bükülmüş bacak",
    "Copper strip": "Bakır şerit",
    "{start} → {end}, {count} holes": "{start} → {end}, {count} delik",
    "Mixed": "Karışık",
    "Typed once, given to every part selected, as one step to undo.": (
        "Bir kez yazılır, seçili her parçaya verilir; tek adımda geri alınır."
    ),
    "{hole} is not a hole on this board.": "{hole} bu kartta bir delik değil.",
    "The hole pin 1 is in. Type another to move the part there.": (
        "1. pinin girdiği delik. Parçayı oraya taşımak için başka bir delik yazın."
    ),
    "Height": "Yükseklik",
    "locked — Rearrange leaves it where it is": (
        "kilitli — Yeniden Diz onu yerinde bırakır"
    ),
    "Every part is identified by its reference, so it cannot be blank.": (
        "Her parça referansıyla tanınır, dolayısıyla boş bırakılamaz."
    ),
    # -- changing a placed part's package ---------------------------------------------
    "C&hange Part…": "&Farklı Parça Seç…",
    "Another package or another part from the library, on the same holes and the same "
    "nets.": "Kütüphaneden başka bir gövde ya da parça; aynı deliklerde, aynı netlerde.",
    "Another package or another part from the library on the same holes: a 3 mm LED for "
    "a 5 mm one, a resistor on a wider span. Its nets stay.": (
        "Aynı deliklere kütüphaneden başka bir gövde ya da parça: 5 mm LED yerine 3 mm, "
        "daha geniş açıklıklı bir direnç. Netleri kalır."
    ),
    "Locked: a new package would move its pins. Unlock it first.": (
        "Kilitli: yeni bir gövde pinlerini kaydırır. Önce kilidini açın."
    ),
    "{ref} is locked, and a new package would move its pins. Unlock it first (Toggle "
    "Lock).": (
        "{ref} kilitli ve yeni bir gövde pinlerini kaydırır. Önce kilidini açın (Kilidi "
        "Aç/Kapat)."
    ),
    "Pin 1 stays in {hole}, and every net it is on stays.": (
        "1. pin {hole} deliğinde kalır; bağlı olduğu bütün netler de kalır."
    ),
    "Pin {pin} lands in {hole}.": "{pin} pini {hole} deliğine gelir.",
    "Pin {pin} would land off the board.": "{pin} pini kartın dışına düşer.",
    "The wiring is checked again after the change.": (
        "Değişiklikten sonra bağlantılar yeniden denetlenir."
    ),
    "Its {count} lead bend was bent to this package's pins and goes with it.": "{count} bacak bükümü bu gövdenin pinlerine göre bükülmüştü; onunla birlikte kalkar.",
    "Its {count} lead bends were bent to this package's pins and go with it.": "{count} bacak bükümü bu gövdenin pinlerine göre bükülmüştü; onunla birlikte kalkar.",
    "{ref} is a {part} now.": "{ref} artık bir {part}.",
    "Properties edits one part at a time — select a single part.": (
        "Özellikler tek seferde tek parçayı düzenler — tek bir parça seçin."
    ),
    "The part's reference and value. The value is what the build guide's bill "
    "of materials groups on, and nothing else in the window can set it.": (
        "Parçanın referansı ve değeri. Montaj rehberinin malzeme listesi değere göre "
        "gruplanır ve bu değeri pencerede başka hiçbir şey belirleyemez."
    ),
    "The designator the schematic uses. Every net this part is wired into "
    "follows the new name, so a rename is safe at any point.": (
        "Şemanın kullandığı tanımlayıcı. Parçanın bağlı olduğu her net yeni adı takip "
        "eder, bu yüzden yeniden adlandırmak her an güvenlidir."
    ),
    "What the part actually is. This is the column the build guide's bill of "
    "materials groups on, so a blank one becomes a line you cannot order.": (
        "Parçanın gerçekte ne olduğu. Montaj rehberinin malzeme listesi bu sütuna göre "
        "gruplanır; boş bırakılırsa sipariş edilemeyecek bir satır olur."
    ),
    "Given to each part as it is placed. Leave it blank and the part is placed "
    "without one; F2 sets it afterwards either way.": (
        "Yerleştirilen her parçaya verilir. Boş bırakılırsa parça değeri olmadan yerleştirilir; "
        "her hâlükârda F2 ile sonradan da girilebilir."
    ),
    "<b>{ref}</b> is on the sheet. Press C to join its pins. To place it on the board, open Board and click a hole.": "<b>{ref}</b> şemada. Pinlerini bağlamak için C'ye basın. Karta yerleştirmek için Kart'ı açıp bir deliğe tıklayın.",
    "Press Enter to put <b>{ref}</b> ({part}) on the sheet, or drag it there.": "<b>{ref}</b> ({part}) parçasını şemaya koymak için Enter'a basın ya da oraya sürükleyin.",
    "Click a hole to place": "Yerleştirmek için bir deliğe tıklayın:",
    "Esc cancels.": "Esc iptal eder.",
    # -- panel headings --------------------------------------------------------
    "Part": "Parça",
    "Pins": "Pin",
    "Problem": "Sorun",
    "Move one of the parts until their bodies no longer meet.": "Gövdeleri birbirine değmeyene kadar parçalardan birini taşıyın.",
    'Move the part back onto the board, or make the board bigger under Properties.': "Parçayı karta geri taşıyın ya da Özellikler'den kartı büyütün.",
    "Move or turn the part so its body stays over the board, or make sure the case has room for it.": "Gövdesi kartın üstünde kalacak şekilde parçayı taşıyın ya da döndürün; ya da kutuda ona yer olduğundan emin olun.",
    "Lay the part down, choose a lower package, or use a taller case.": "Parçayı yatırın, daha alçak bir kılıf seçin ya da daha yüksek bir kutu kullanın.",
    "Redraw one of them, or make it an insulated wire so it can pass over the other.": "Birini yeniden çizin ya da ötekinin üstünden geçebilmesi için izoleli tel yapın.",
    "Delete the copper past the edge and draw it again on the board.": "Kenarın dışındaki bakırı silip kartın üstüne yeniden çizin.",
    "Lay the copper on the other face, where the pin's pad can be soldered.": 'Bakırı, pinin pedinin lehimlenebildiği öteki yüze çizin.',
    "Lay the copper before fitting the part, or move it out from under the part.": "Bakırı parçayı takmadan önce döşeyin ya da parçanın altından çıkarın.",
    "Move the high-voltage copper at least one hole further from the other net.": "Yüksek gerilimli bakırı öteki netten en az bir delik daha uzaklaştırın.",
    "Redraw one of them to go round the hole, or join the two nets if they are meant to be one.": "Birini deliğin etrafından dolaşacak şekilde yeniden çizin ya da tek net olmaları gerekiyorsa iki neti birleştirin.",
    "Use a thicker wire, or put a wire under the solder; if the net's current was set too high, lower it.": 'Daha kalın tel kullanın ya da lehimin altına tel koyun; netin akımı fazla girildiyse düşürün.',
    "Move the part, or the cut, so that no pin lands where the strip is cut.": "Hiçbir pin şeridin kesildiği yere düşmeyecek şekilde parçayı ya da kesimi taşıyın.",
    "Move one of the parts: a hole takes one pin.": "Parçalardan birini taşıyın: bir deliğe tek pin girer.",
    "Move the part off the edge finger, onto holes with pads.": "Parçayı kenar parmağından alıp pedli deliklere taşıyın.",
    "Move the part further from the hot one, or move the hot one to the edge.": "Parçayı ısınan parçadan uzaklaştırın ya da ısınan parçayı kenara alın.",
    "Move the part back to the component side, where its joints can be reached.": "Lehim noktalarına erişilebilmesi için parçayı parça yüzüne geri alın.",
    'Fit the jumper before the part, or take it round the part.': "Jumper'ı parçadan önce takın ya da parçanın etrafından dolaştırın.",
    "Bend the leg across fewer holes, and use a wire for the rest of the way.": "Bacağı daha az deliğe bükün, yolun kalanında tel kullanın.",
    "Move the part or the wire out from under the screw head.": "Parçayı ya da teli vida başının altından çıkarın.",
    "Move the hole in from the edge, or make the board bigger under Properties.": "Deliği kenardan içeri alın ya da Özellikler’den kartı büyütün.",
    "Move the part so that no pin lands on the mounting hole.": "Hiçbir pin montaj deliğine düşmeyecek şekilde parçayı taşıyın.",
    "Lay it on the solder side, where the pads are.": "Pedlerin olduğu lehim yüzüne çizin.",
    "Move the part onto the breadboard's holes.": "Parçayı breadboard'un deliklerine taşıyın.",
    'Use a jumper wire on top instead: nothing is soldered on a breadboard.': "Bunun yerine üstten jumper kullanın: breadboard'da hiçbir şey lehimlenmez.",
    "Put a wire under the solder, or use a wire for the long stretch.": "Lehimin altına tel koyun ya da uzun kısım için tel kullanın.",
    "Wire the pin to its net, by hand or with Auto-wire.": "Pini netine elle ya da Otomatik Kablola ile bağlayın.",
    "Bridge a finger to a hole of the board, or delete the solder on the fingers.": "Bir parmağı kartın bir deliğine köprüleyin ya da parmaklardaki lehimi silin.",
    "Put a wire under the solder across the gap, or use a wire.": "Boşluk boyunca lehimin altına tel koyun ya da tel kullanın.",
    "Redraw the trace one hole at a time, with no diagonal step.": "Lehim yolunu çapraz adım atmadan, delik delik yeniden çizin.",
    "Leave an empty hole between the solder and the other net, or solder it with care and look for a bridge afterwards.": "Lehimle öteki net arasında boş bir delik bırakın ya da dikkatle lehimleyip ardından köprü olup olmadığına bakın.",
    "Use a wire for part of the run, or put a wire under the solder.": "Yolun bir kısmı için tel kullanın ya da lehimin altına tel koyun.",
    "Choose the part again under Properties ▸ Change…, and draw its wires again if the finding says so.": "Parçayı Özellikler ▸ Değiştir… ile yeniden seçin; bulgu öyle diyorsa tellerini de yeniden çizin.",
    "Turn the terminal, or move what stands in front of its wire entries.": "Klemensi döndürün ya da kablo girişlerinin önündekini taşıyın.",
    "Turn the terminal so that its wire entries face the edge of the board.": "Klemensi, kablo girişleri kartın kenarına bakacak şekilde döndürün.",
    "Fit this part before the module, or move it out from under it.": "Bu parçayı modülden önce takın ya da modülün altından çıkarın.",
    "Choose a package for the part under Properties ▸ Change….": "Özellikler ▸ Değiştir… ile parçaya bir kılıf seçin.",
    "Use an insulated wire there, or take the bare wire round the joint.": "Orada izoleli tel kullanın ya da çıplak teli lehim noktasının etrafından dolaştırın.",
    "Use a thinner wire, or share the current between two wires.": "Daha ince tel kullanın ya da akımı iki tele bölün.",
    "Move the pin to the rail its net belongs on.": "Pini, netinin ait olduğu raya taşıyın.",
    'Join the pieces: draw the copper that is missing, or Redo Wiring on the net.': "Parçaları birleştirin: eksik bakırı çizin ya da net için Kablolamayı Yeniden Yap'ı kullanın.",
    "Find the copper that joins the two nets, and delete or move it.": "İki neti birleştiren bakırı bulun; silin ya da taşıyın.",
    "Delete the copper, or carry it on to the pin it was meant for.": "Bakırı silin ya da ait olduğu pine kadar uzatın.",
    "Place the part on the board from the Parts list.": "Parçayı Parçalar listesinden karta yerleştirin.",
    "Wire it, by hand or with Auto-wire.": "Elle ya da Otomatik Kablola ile kablolayın.",
    "Connect the power pin to its supply net on the sheet.": "Güç pinini şemada besleme netine bağlayın.",
    "Move the power pin to the right supply net.": "Güç pinini doğru besleme netine taşıyın.",
    "Turn the part round on the sheet, or swap its two nets.": "Parçayı şemada ters çevirin ya da iki netinin yerini değiştirin.",
    "Take the pin off the net, or choose the package that has it.": "Pini netten çıkarın ya da o pini olan kılıfı seçin.",
    "Add the connector, battery or supply that brings power in.": "Gücü içeri getiren konnektörü, pili ya da beslemeyi ekleyin.",
    "Connect the other power pin as well.": "Öteki güç pinini de bağlayın.",
    "Take the “no connect” pin off its net.": "“Bağlanmaz” (NC) pini netinden çıkarın.",
    "Connect the net to a second pin, or delete it.": "Neti ikinci bir pine bağlayın ya da silin.",
    "Wire the part into the circuit, or delete it.": "Parçayı devreye bağlayın ya da silin.",
    "Add the part, or take its pins off the net.": "Parçayı ekleyin ya da pinlerini netten çıkarın.",
    'Give the part a value under Properties.': "Özellikler'den parçaya bir değer verin.",
    "Put a resistor in line with the LED, on either leg: about 330 Ω on 5 V, 1k on 12 V.": "LED'in bacaklarından birine seri bir direnç koyun: 5 V için yaklaşık 330 Ω, 12 V için 1k.",
    "These pin roles don't match this package. Give every pin of this package a role, and only those pins, or put the part back on the package they were written for. Until then it is drawn as a plain numbered box; nothing else about the part changes.": "Bu pin görevleri bu kılıfa uymuyor. Bu kılıfın her pinine, yalnızca onlara, bir görev verin ya da parçayı görevlerin yazıldığı kılıfa geri alın. O zamana kadar parça düz, numaralı bir kutu olarak çizilir; parçanın başka hiçbir şeyi değişmez.",
    "What to do:": "Ne yapmalı:",
    "Point at a problem, or pick one: it is said here in full, with what to do about it.": (
        "Bir sorunun üzerine gelin ya da birini seçin: tamamı ve ne yapılacağı burada yazar."
    ),
    "Details": "Ayrıntı",
    "Filter problems…  (error, short, C7)": "Sorunları süz…  (hata, kısa devre, C7)",
    "pads": "ped",
    "a pin has no pad there — see Problems": "orada bir pinin pedi yok — Sorunlar'a bakın",
    "it overlaps an existing pin — see Problems": "mevcut bir pinle çakışıyor — Sorunlar'a bakın",
    # "To route", not "Left": the board edge in Board Features is already called Left,
    # and one English key cannot carry two meanings in a catalogue whose keys ARE the
    # English strings. Saying what the number counts is better English anyway.
    "To wire": "Kalan",
    # -- the schematic, in the window ------------------------------------------
    "Schematic": "Şema",
    "Show &Schematic": "&Şemayı Göster",
    "The circuit (Ctrl+2). Clicking a symbol selects that part on the board; "
    "clicking a wire highlights its net.": (
        "Devre (Ctrl+2). Bir sembole tıklamak o parçayı kart üzerinde seçer, bir hatta "
        "tıklamak ait olduğu neti vurgular."
    ),
    "Show &Board": "&Kartı Göster",
    "The board itself (Ctrl+1). A panel like every other one: drag it beside "
    "the schematic, or out of the window altogether.": (
        "Kartın kendisi (Ctrl+1). Diğer her panel gibi bir panel: şemayla yan yana "
        "sürükleyin ya da tamamen pencerenin dışına çıkarın."
    ),
    "&Reset the Panel Layout": "Panel Düzenini Sıfı&rla",
    "Panels": "Paneller",
    "Put every panel back where it opens on a new installation. A window "
    "rearranged into a corner has no other way back.": (
        "Her paneli yeni bir kurulumda açıldığı yere geri koyar. Bir köşeye sıkıştırılmış "
        "bir pencerenin başka dönüş yolu yoktur."
    ),
    "Panels put back where they started.": "Paneller başlangıç yerlerine kondu.",
    "Every view is closed. Ctrl+1 brings the board back and Ctrl+2 the "
    "schematic, and View \u25b8 Panels opens any of them.": (
        "Bütün görünümler kapalı. Ctrl+1 kartı, Ctrl+2 şemayı geri getirir; "
        "Görünüm \u25b8 Paneller hepsini açar."
    ),
    # The strip the update check puts across the top. Its title is never drawn -- the panel
    # has no title bar -- but it is what Qt calls the dock, so it is named like one.
    "Update": "Güncelleme",
    "Put a part in the design without deciding where it goes on the board yet.": (
        "Kart üzerinde nereye geleceğine karar vermeden tasarıma bir parça ekler."
    ),
    "Click a pin or a wire, then wherever the wire turns, then the pin or wire it ends "
    "on; a wire at either end makes a T. Neither on a net yet? One gets made, exactly "
    "as the board's connect tool makes it.": (
        "Bir pine ya da tele tıklayın, sonra telin döndüğü her yere, sonra bittiği pine ya "
        "da tele; iki uçtan birinde tel varsa T oluşur. İkisi de bir nette değilse yeni bir "
        "net oluşur, tıpkı kartın bağlama aracının yaptığı gibi."
    ),
    "Take the selected part out of the design, along with its connections. A "
    "part that is on the board comes off it and stays in the design instead.": (
        "Seçili parçayı bağlantılarıyla birlikte tasarımdan çıkarır. Kart üzerindeki bir "
        "parça ise karttan alınır ve tasarımda kalır."
    ),
    "Place on the Board": "Karta Yerleştir",
    "Put the whole design on the board, arranged: connectors on the edge, the "
    "rest lined up by what they connect to. Suggests a stock board size first, "
    "while the board is still empty. One undo step for the lot.": (
        "Tasarımın tamamını yerleşimi yapılmış hâlde kart üzerine koyar: konnektörler "
        "kenara, geri kalanı bağlantılarına göre hizalı. Kart boşken önce hazır satılan "
        "bir kart boyutu önerir. Tamamı tek geri alma adımı."
    ),
    # -- the sheet's own tools -------------------------------------------------
    # "Perfboard Studio" is the product's name and stays out of the catalogue, as the
    # welcome dialog's own note says. "Net" is the Nets panel's column heading and reads
    # the same in Turkish.
    "Select": "Seç",
    "Pick symbols up, move them, rubber-band several at once. Drag a wire to reshape "
    "it, or the selected wire's end onto another pin. Delete takes the selection out "
    "of the design.": (
        "Sembolleri tutar, taşır, kementle birden çoğunu seçer. Bir teli sürükleyerek "
        "biçimini, seçili telin ucunu başka bir pine sürükleyerek bağlantısını değiştirin. "
        "Delete seçili olanı tasarımdan çıkarır."
    ),
    "Label": "Etiket",
    "Join a pin to a net by NAME instead of drawing a line to it. Two pins "
    "carrying one name are one net — which here is simply true, because "
    "the name is printed from the net.": (
        "Bir pini çizgi çekmek yerine ADINA göre bir nete bağlar. Aynı adı taşıyan iki pin "
        "tek nettir — burada bu zaten doğrudur, çünkü ad net'in kendisinden basılır."
    ),
    "Text": "Metin",
    "Write on the drawing. Nothing derives anything from it.": (
        "Çizimin üzerine yazı yazar. Hiçbir şey bundan bir şey türetmez."
    ),
    "Box": "Kutu",
    "Draw a box round a block of the circuit. Drag for a line or a circle.": (
        "Devrenin bir bölümünün etrafına kutu çizer. Çizgi ya da daire için sürükleyin."
    ),
    "Line": "Çizgi",
    "Circle": "Daire",
    "Rotate the selected symbols a quarter turn clockwise. R does the same.": (
        "Seçili sembolleri saat yönünde çeyrek tur döndürür. R tuşu da aynısını yapar."
    ),
    "Flip the selected symbols about their own centre, so their pins swap sides.": (
        "Seçili sembolleri kendi merkezlerine göre aynalar; pinleri taraf değiştirir."
    ),
    "Select a symbol on the sheet first.": "Önce sayfada bir sembol seçin.",
    "Click a pin or a wire, then wherever the wire turns, then the pin or wire it "
    "ends on. Backspace takes back a corner; Esc drops the wire.": (
        "Bir pine ya da tele tıklayın, sonra telin döndüğü her yere, sonra bittiği pine ya "
        "da tele. Backspace son köşeyi geri alır; Esc teli bırakır."
    ),
    "Click a pin or a wire and name its net. Two pins with one name are one net. "
    "Esc cancels.": (
        "Bir pine ya da tele tıklayın ve netinin adını yazın. Aynı ada sahip iki pin tek "
        "nettir. Esc iptal eder."
    ),
    "Click where the text goes. Esc cancels.": (
        "Metnin geleceği yere tıklayın. Esc iptal eder."
    ),
    "Drag out the shape. Esc cancels.": "Şekli sürükleyerek çizin. Esc iptal eder.",
    "Put a ground, a supply or a net's name on the sheet. Click a pin to hang "
    "it there, or empty sheet to put it down and wire pins to it after. The "
    "menu on the button picks which.": (
        "Şemaya bir toprak, bir besleme ya da bir netin adını koyar. Bir pine tıklayın, "
        "ona asılsın; ya da boş şemaya tıklayın, orada dursun ve pinleri sonra ona "
        "bağlayın. Hangisi olacağını düğmenin menüsü seçer."
    ),
    "Click a pin to put {name} on it, or empty sheet to put it down and wire "
    "pins to it with Connect. Esc puts the tool down.": (
        "{name} koymak için bir pine tıklayın, ya da boş şemaya tıklayıp bırakın ve "
        "pinleri Bağla ile ona bağlayın. Esc aracı bırakır."
    ),
    "Other Supply…": "Başka Besleme…",
    "Other Supply": "Başka Besleme",
    "Name of the supply, as +3V3 or VBAT:": "Beslemenin adı (+3V3 ya da VBAT gibi):",
    "Net Name…": "Net Adı…",
    "Net Name": "Net Adı",
    "Name of the net:": "Netin adı:",
    "Connect by Name": "Ada Göre Bağla",
    "Net for {pin}:": "{pin} için net:",
    "No package called {id}.": "{id} adında bir kılıf yok.",
    "Keep the symbols where they are": "Sembolleri yerlerinde tut",
    "Double-click a part, or press Enter, to put it on the sheet. On the board: pick one, "
    "then click a hole. Esc cancels.": (
        "Şemaya koymak için parçaya çift tıklayın ya da Enter'a basın. Kartta ise birini "
        "seçin, sonra bir deliğe tıklayın. Esc iptal eder."
    ),
    # -- the welcome dialog, and autosave that writes the file itself ----------
    # "Perfboard Studio" is deliberately absent: it is the product's name, and a name is
    # the one string that must read the same in every language.
    "Autosave to the &File": "&Dosyaya Otomatik Kaydet",
    "Write the board to its own file every half minute, keeping the last save "
    "you made yourself as a .bak beside it. Off, autosave still writes a "
    "crash-recovery copy elsewhere, and nothing reaches your file until Ctrl+S.": (
        "Kartı yarım dakikada bir kendi dosyasına yazar; kendi elinizle yaptığınız son "
        "kaydı yanında .bak olarak saklar. Kapalıyken otomatik kaydetme yalnızca başka "
        "bir yere çökme kurtarma kopyası yazar ve Ctrl+S'e basana dek dosyanıza hiçbir "
        "şey yazılmaz."
    ),
    "Autosave writes the file itself every half minute; the previous save is kept as .bak.": (
        "Otomatik kaydetme yarım dakikada bir dosyanın kendisine yazıyor; önceki kayıt "
        ".bak olarak saklanıyor."
    ),
    "Autosave now only writes a crash-recovery copy; Ctrl+S saves the file.": (
        "Otomatik kaydetme artık yalnızca çökme kurtarma kopyası yazıyor; dosyayı Ctrl+S "
        "kaydeder."
    ),
    # -- the schematic as a view of its own, not a panel down the side ---------
    # "Board" is already in this catalogue, as the Board Setup dialog's own label.
    "Arrange the selected symbols — or the whole sheet when fewer than two are selected — "
    "into a clean layout. What is connected is not touched.": (
        "Seçili sembolleri — ya da ikiden az seçiliyse sayfanın tamamını — temiz bir düzene "
        "yerleştirir. Neyin bağlı olduğuna dokunulmaz."
    ),
    "Put the sheet in a window of its own, so it and the board can sit side by "
    "side. Dragging its title bar does the same, and so does dropping it back.": (
        "Sayfayı kendi penceresine alır, böylece kartla yan yana durabilirler. Başlık "
        "çubuğundan sürüklemek de aynı işi yapar, geri bırakmak da."
    ),
    # -- editing the circuit from the sheet, by right-clicking the thing that is wrong -
    # Three menus, chosen by what the pointer is over. The accelerators are checked as
    # three groups in tests/test_i18n.py, since the pin entry shares the symbol's menu.
    "&Properties…": "Ö&zellikler…",
    "What this part is, what it is called and what it is worth — including swapping its "
    "package for a different one.": (
        "Bu parçanın ne olduğu, adı ve değeri — kılıfını bir başkasıyla değiştirmek de "
        "dahil."
    ),
    "Re&name…": "Yeniden Adlandı&r…",
    "A new designator. Every net it is wired into comes with it.": (
        "Yeni bir etiket. Bağlı olduğu her net onunla birlikte gelir."
    ),
    "D&uplicate": "&Çoğalt",
    "Another part of the same kind and value, with the next free designator "
    "and no connections of its own.": (
        "Aynı türden ve aynı değerde bir parça daha; sıradaki boş etiketleyin ve kendine "
        "ait hiçbir bağlantı olmadan."
    ),
    "&Arrange This Symbol": "Bu Sembolü &Düzenle",
    "Arrange this symbol around its connections, leaving the rest where you put them.": (
        "Bu sembolü bağlantılarına göre düzenler, diğerlerini koyduğunuz yerde bırakır."
    ),
    "Take &off the Board": "Karttan &Al",
    "Back into the design, with its wiring intact.": (
        "Bağlantıları bozulmadan tasarıma geri döner."
    ),
    "&Remove from the Design": "Tasarımdan Çı&kar",
    "Remo&ve from the Design": "Tasarımdan Çı&kar",
    "Out of the design, along with its connections.": (
        "Bağlantılarıyla birlikte tasarımın dışına."
    ),
    "&Disconnect {pin} from {net}": "{pin} pinini {net} netinden A&yır",
    "Remove &Line Only": "Yalnızca Çizgiyi &Kaldır",
    "{pin} left {net}": "{pin}, {net} netinden ayrıldı",
    "{net} is gone: {pins} are on no net now": "{net} kalktı: {pins} artık hiçbir nette değil",
    "The branch from {pins} went with it.": "{pins} pininden çıkan dal da onunla gitti.",
    "The branches from {pins} went with it.": "{pins} pinlerinden çıkan dallar da onunla gitti.",
    "The pins stay joined by other wires": "Pinler başka tellerle bağlı kalır",
    "{net} split in two: {pins} is now {new}": "{net} ikiye bölündü: {pins} artık {new}",
    "{net} split in two: {pins} are now {new}": "{net} ikiye bölündü: {pins} artık {new}",
    "{said}. Ctrl+Z brings the wire back.": "{said}. Ctrl+Z teli geri getirir.",
    "{said}. Ctrl+Z brings the port back.": "{said}. Ctrl+Z sembolü geri getirir.",
    "The sheet is drawn by hand from now on.": "Şema bundan sonra elle çiziliyor.",
    "The sheet is drawn by hand from now on; Ctrl+Z takes it back.": (
        "Şema bundan sonra elle çiziliyor; Ctrl+Z bunu geri alır."
    ),
    "Wire rubbed out. The pins stay connected, by name; Ctrl+Z brings it back.": (
        "Tel silindi. Pinler adla bağlı kalır; Ctrl+Z teli geri getirir."
    ),
    "Take the line off the sheet. The pins stay connected — the net says so by "
    "name instead.": (
        "Çizgiyi sayfadan kaldırır. Pinler bağlı kalır — net bunu artık adıyla söyler."
    ),
    "Re&name Net…": "Neti Yeniden Adlandı&r…",
    "A new name. The pins on it, and any copper laid for it, stay.": (
        "Yeni bir ad. Üzerindeki pinler ve onun için döşenmiş bakır yerinde kalır."
    ),
    "Net &Class": "Net &Sınıfı",
    "Net &Face": "Net &Yüzü",
    "Either": "Fark Etmez",
    "&Either": "&Fark Etmez",
    "Component Side": "Parça Yüzü",
    "&Component Side": "&Parça Yüzü",
    "Solder Side": "Lehim Yüzü",
    "&Solder Side": "&Lehim Yüzü",
    "Draw on:": "Çizilen yüz:",
    "Make This Strip a Rail": "Bu Şeridi Ray Yap",
    "Make This Strip a Rail…": "Bu Şeridi Ray Yap…",
    "Solder along these fingers, bridged to the holes beside them: one net down the side of the board, the way ground and power are run.": (
        "Bu parmaklar boyunca lehim; yanlarındaki deliklere köprülerle bağlanır: kartın "
        "kenarı boyunca tek bir net, toprak ve beslemenin döşendiği gibi."
    ),
    "Solder along the outside fingers, joined to the holes beside them by bridges: how ground and power are run on a stock board.": (
        "Dıştaki parmaklar boyunca lehim, yanlarındaki deliklere köprülerle bağlanır: hazır "
        "kartlarda toprak ve besleme böyle döşenir."
    ),
    "No net": "Net yok",
    "Bridges": "Köprüler",
    "Each bridge is laid over a wire: the gap to the finger is wider than solder spans.": (
        "Her köprü bir telin üzerine döşenir: parmağa olan boşluk, lehimin aşabileceğinden "
        "geniştir."
    ),
    "A rail with no bridge carries nothing: tick at least one bridge to lay it.": (
        "Köprüsü olmayan ray hiçbir şey taşımaz: döşemek için en az bir köprü işaretleyin."
    ),
    "Lay the Rail": "Rayı Döşe",
    "{hole} to {finger}": "{hole} deliğinden {finger} parmağına",
    "Lay a rail {start}–{end}": "{start}–{end} rayını döşe",
    "A rail needs two fingers, or at least one bridge.": (
        "Bir ray için iki parmak ya da en az bir köprü gerekir."
    ),
    "The rail was not laid: {why}": "Ray döşenmedi: {why}",
    "The rail {span} is laid. One Ctrl+Z takes it up.": (
        "{span} rayı döşendi. Tek bir Ctrl+Z ile geri alabilirsiniz."
    ),
    "What you draw goes on the solder side, under the board. Turning the board over (Ctrl+F) chooses the face again.": (
        "Çizdiğiniz bakır, kartın altındaki lehim yüzüne gider. Kartı çevirdiğinizde "
        "(Ctrl+F) yüz yeniden seçilir."
    ),
    "What you draw goes on the component side, among the parts' pins, and an insulated wire is laid as a jumper over the parts. Turning the board over (Ctrl+F) chooses the face again.": (
        "Çizdiğiniz bakır, parçaların bacakları arasındaki parça yüzüne gider; yalıtımlı "
        "tel, parçaların üstünden geçen bir jumper olarak döşenir. Kartı çevirdiğinizde "
        "(Ctrl+F) yüz yeniden seçilir."
    ),
    "on the component side": "parça yüzünde",
    "on the solder side": "lehim yüzünde",
    "a bare wire goes under the board only: an insulated wire goes over the parts": (
        "çıplak tel yalnızca kartın altına döşenir: parçaların üstünden yalıtımlı tel geçer"
    ),
    "the copper goes on the far face: Ctrl+F turns the board over": (
        "bakır arka yüze döşenir: kartı Ctrl+F ile çevirebilirsiniz"
    ),
    "Auto-wire decides: the solder side, or either face when Wiring ▸ Wire on Both Faces is on.": (
        "Otomatik Kablolama karar verir: lehim yüzü ya da Kablolama ▸ İki Yüzde Kablola "
        "açıksa iki yüzden biri."
    ),
    "Auto-wire lays this net on the component side where it can, changing face through a pad with no pin where it must. It does not need Wire on Both Faces.": (
        "Otomatik Kablolama bu neti olabildiğince parça yüzüne döşer; gerektiğinde pimsiz "
        "bir pedden yüz değiştirir. İki Yüzde Kablola'nın açık olması gerekmez."
    ),
    "Auto-wire keeps this net underneath where it can, even with Wire on Both Faces on.": (
        "Otomatik Kablolama, İki Yüzde Kablola açıkken bile bu neti olabildiğince altta tutar."
    ),
    "&Signal": "&Sinyal",
    "&Ground": "&Toprak",
    "&Power": "&Güç",
    "The name, the class, and what it carries — which is the only way to state a current.": (
        "Adı, sınıfı ve ne taşıdığı — bir akım belirtmenin tek yolu burası."
    ),
    "{ref} is named by a net and is not in the design.": (
        "{ref} bir netin adıyla anılıyor ama tasarımda değil."
    ),
    "&Add Part…": "Parça &Ekle…",
    "Add Pa&rt…": "Parça &Ekle…",
    "Arran&ge the Sheet": "Say&fayı Düzenle",
    "Arrange": "Düzenle",
    "Arrange redraws this sheet tidily, with power and ground as rail symbols. Symbols move; every connection stays. One undo step.": (
        "Düzenle, bu sayfayı derli toplu yeniden çizer; güç ve toprak ray simgesi olur. Semboller yer değiştirir, her bağlantı yerinde kalır. Tek adımda geri alınır."
    ),
    "Fit the S&heet": "Sayfayı &Sığdır",
    # -- projects: the folder a board and everything made from it live in ------
    "New &Project…": "Yeni &Proje…",
    "Name the board and start in the schematic; which board it goes on is the "
    "next step. Makes a folder to keep the board and everything generated from "
    "it.": (
        "Karta bir ad verin ve şemadan başlayın; hangi karta gideceği sonraki adımdır. "
        "Kartı ve ondan üretilen her şeyi bir arada tutacak bir klasör oluşturur."
    ),
    "A blank board with no home on disk yet.": "Diskte henüz bir yeri olmayan boş kart.",
    "Open P&roject…": "P&roje Aç…",
    "Open the board inside a project folder. A folder with two boards in it is not one.": (
        "Bir proje klasöründeki kartı açar. İçinde iki kart olan klasör proje değildir."
    ),
    "Save Pro&ject": "Pro&jeyi Kaydet",
    "Save the board and rewrite everything generated from it — the 1:1 sheets, "
    "the schematic, the build guide, the bill of materials — into outputs/ "
    "beside it.": (
        "Kartı kaydeder ve ondan üretilen her şeyi — 1:1 baskıları, şemayı, montaj "
        "rehberini, malzeme listesini — yanındaki outputs/ klasörüne yeniden yazar."
    ),
    "New Project": "Yeni Proje",
    "What is this board called?": "Bu kartın adı ne?",
    "My Board": "Kartım",
    "Where should the project go?": "Proje nereye kurulsun?",
    "That folder is not empty": "O klasör boş değil",
    "{path} already has something in it. Pick another place, or another name.": (
        "{path} içinde zaten bir şeyler var. Başka bir yer ya da başka bir ad seçin."
    ),
    "Could not make the folder": "Klasör oluşturulamadı",
    "New project in {path}. Draw the circuit; the board it goes on is the next "
    "step, tried with the circuit on it.": (
        "{path} içinde yeni proje. Devreyi çizin; gideceği kart sonraki adımdır ve devre "
        "üzerine yerleştirilerek denenir."
    ),
    "Other Board…": "Başka Kart…",
    "Stopping…": "Durduruluyor…",
    "A breadboard, a stripboard, or a board of any size: Design the Board.": (
        "Breadboard, şeritli kart ya da istenen boyutta bir kart: Kartı Tasarla."
    ),
    "Open a project": "Bir proje aç",
    "Could not open the project": "Proje açılamadı",
    "Not a project": "Proje değil",
    "A project is a folder built around exactly one board. {path} has {count} of them.": (
        "Proje, tam olarak bir kartın etrafında kurulmuş bir klasördür. {path} içinde "
        "{count} tane var."
    ),
    "Could not save the project": "Proje kaydedilemedi",
    "The board itself: {err}": "Kartın kendisi: {err}",
    "{count} not written": "{count} tanesi yazılmadı",
    "Project saved to {path}: the board and {count} generated file{note}": "Proje {path} konumuna kaydedildi: kart ve {count} üretilmiş dosya{note}",
    "Project saved to {path}: the board and {count} generated files{note}": "Proje {path} konumuna kaydedildi: kart ve {count} üretilmiş dosya{note}",
    "Some files were not written": "Bazı dosyalar yazılmadı",
    "no board view to print from": "basılacak bir kart görünümü yok",
    "the design has no parts to draw yet": "tasarımda henüz çizilecek parça yok",
    "Could not write the download: {error}": "İndirilen dosya yazılamadı: {error}",
    "50 mm — measure this with a ruler to confirm 1:1": "50 mm — 1:1 olduğunu cetvelle ölçerek "
                                                        "doğrulayın",
    "SOLDER SIDE (mirrored)": "LEHİM YÜZÜ (aynalı)",
    "COMPONENT SIDE": "PARÇA YÜZÜ",
    "printed 1:1": "1:1 basıldı",
    "Everything else is saved. These had nothing to write:\n\n{lines}": (
        "Diğer her şey kaydedildi. Bunların yazacak bir şeyi yoktu:\n\n{lines}"
    ),
    # -- choosing the board the circuit goes on --------------------------------
    "Which board is this going on?": "Bu devre hangi karta girecek?",
    "Your circuit was placed, wired and checked on a big board and on each "
    "smaller size. The suggested one is the smallest that builds just as well: "
    "every part fits, every connection is made, nothing new to warn about, and "
    "at most {percent}% more wiring work.": (
        "Devreniz büyük bir kartta ve daha küçük her boyda yerleştirildi, kablolandı ve "
        "denetlendi. Önerilen, aynı iyilikte kurulan en küçük boy: her parça sığıyor, "
        "her bağlantı yapılıyor, yeni bir uyarı yok ve kablolama işi en fazla %{percent} "
        "daha fazla."
    ),
    "Stopped before every board was tried; the suggestion is the smallest tried.": (
        "Her kart denenmeden durduruldu; öneri, denenenler arasındaki en küçük kart."
    ),
    "Trying your circuit on smaller boards…": "Devreniz daha küçük kartlarda deneniyor…",
    "Trying your circuit on a {board} board…": "Devreniz {board} kartta deneniyor…",
    "the big board the smaller sizes are compared with": (
        "küçük boyların kıyaslandığı büyük kart"
    ),
    "builds just as well, with no more wiring work": (
        "aynı iyilikte kuruluyor, kablolama işi artmıyor"
    ),
    "builds just as well, with {percent}% more wiring work": (
        "aynı iyilikte kuruluyor, kablolama işi %{percent} daha fazla"
    ),
    "harder to wire: {percent}% more wiring work": (
        "kablolaması daha zor: %{percent} daha fazla kablolama işi"
    ),
    "warns: {rules}": "uyarı veriyor: {rules}",
    "{count} connection would not wire": "{count} bağlantı kablolanamıyor",
    "{count} connections would not wire": "{count} bağlantı kablolanamıyor",
    "{count} board-check error once wired": "kablolanınca {count} kart denetimi hatası",
    "{count} board-check errors once wired": "kablolanınca {count} kart denetimi hatası",
    "not tried · a quick layout had no room for {count} part": (
        "denenmedi · hızlı yerleşimde {count} parçaya yer çıkmadı"
    ),
    "not tried · a quick layout had no room for {count} parts": (
        "denenmedi · hızlı yerleşimde {count} parçaya yer çıkmadı"
    ),
    "Keep the board I have  ·  {size}": "Mevcut kartım kalsın  ·  {size}",
    "fits, {percent}% full": "sığıyor, %{percent} dolu",
    "too small — {count} part will not fit": "çok küçük — {count} parça sığmıyor",
    "too small — {count} parts will not fit": "çok küçük — {count} parça sığmıyor",
    "Suggested:  ": "Önerilen:  ",
    "Arranging the circuit on the board…": "Devre kart üzerine yerleştiriliyor…",
    "Board refused": "Kart reddedildi",
    "{count} conductor: a wire or a solder run": "{count} iletken: tel ya da lehim yolu",
    "{count} conductors: wires and solder runs": "{count} iletken: teller ve lehim yolları",
    "{count} track cut": "{count} yol kesiği",
    "{count} track cuts": "{count} yol kesiği",
    "{count} label": "{count} etiket",
    "{count} labels": "{count} etiket",
    "The new board has no room for these, so they are taken up with it:": (
        "Yeni kartta bunlara yer yok, bu yüzden kartla birlikte kaldırılırlar:"
    ),
    "One Ctrl+Z puts the board and all of it back.": (
        "Tek bir Ctrl+Z kartı da bunların hepsini de geri getirir."
    ),
    "Take up what does not fit?": "Sığmayanlar kaldırılsın mı?",
    "Not applied: the board on the document is as it was.": (
        "Uygulanmadı: belgedeki kart olduğu gibi kaldı."
    ),
    "Every part in the design is already on the board.": (
        "Tasarımdaki her parça zaten kart üzerinde."
    ),
    "No room on this board for the parts in the design. Make it bigger, or "
    "place them one at a time.": (
        "Bu kartta tasarımdaki parçalar için yer yok. Kartı büyütün ya da parçaları "
        "teker teker yerleştirin."
    ),
    "From {pin} — click where it turns, then the pin or the wire it joins.": (
        "{pin} pininden — telin döndüğü yerlere, sonra birleşeceği pine ya da tele "
        "tıklayın."
    ),
    "On the wire {wire} — click where it turns, then the pin that branches off it.": (
        "{wire} teli üzerinde — telin döndüğü yerlere, sonra ondan dallanacak pine "
        "tıklayın."
    ),
    "Cancelled.": "İptal edildi.",
    "Filter parts…  (555, BC547, resistor, dip-8)": "Parçaları süz…  (555, BC547, direnç, dip-8)",
    "Put the whole schematic back in the view. The sheet is not re-fitted "
    "when the board changes, so an edit cannot move what you were looking at.": (
        "Şemanın tamamını panele geri sığdırır. Kart değiştiğinde sayfa yeniden "
        "sığdırılmaz; böylece bir düzenleme baktığınız yeri kaydıramaz."
    ),
    # -- the build guide, in the window ----------------------------------------
    "Build Guide": "Montaj Rehberi",
    # M&ontaj, not &Montaj: "&Mesafe Ölç" is in the same menu.
    "Show B&uild Guide": "M&ontaj Rehberini Göster",
    "The soldering order, in the window: shortest part first, jumpers before "
    "whatever stands on them, ICs last. Picking a step shows it on the board.": (
        "Lehimleme sırası, pencerenin içinde: önce en alçak parça, üzerinde bir şey duran "
        "jumperlar ondan önce, entegreler en sonda. Bir adımı seçmek onu kart üzerinde gösterir."
    ),
    "Export the Guide…": "Rehberi Dışa Aktar…",
    "Next Step to Do": "Sıradaki Adım",
    "The first step not ticked off yet, shown on the board and in 3D.": (
        "Henüz işaretlenmemiş ilk adım; kartta ve 3D'de gösterilir."
    ),
    "Clear Progress": "İlerlemeyi Temizle",
    "Solder flowed pad to pad, joined at every pad": "Pedden pede akıtılan lehim; her pede bağlanır",
    "Solder over a tinned wire, for current": "Kalaylı tel üstünde lehim; akım taşıyan hatlar için",
    "Tinned wire on the solder side; cannot cross copper": "Lehim yüzünde kalaylı tel; bakırın üstünden geçemez",
    "Sleeved wire; may cross other copper": "Kılıfıyla başka bakırın üstünden geçebilir",
    "On the component side, over the parts": "Parça yüzünde, parçaların üstünden",
    "A solder trace is solder flowed from pad to pad, joined at every pad it crosses": (
        "Lehim yolu, pedden pede akıtılan lehimdir; üstünden geçtiği her pede bağlanır"
    ),
    "A reinforced solder trace is solder flowed over a tinned wire, for a line that carries current": (
        "Telli lehim yolu, kalaylı bir telin üstüne akıtılan lehimdir; akım taşıyan hatlar içindir"
    ),
    "A bare wire is soldered at its two ends on the solder side, and cannot cross other copper": (
        "Çıplak tel, lehim yüzünde iki ucundan lehimlenir ve başka bakırın üstünden geçemez"
    ),
    "An insulated wire is soldered only at its two ends, and its sleeve lets it cross other copper": (
        "İzoleli tel yalnızca iki ucundan lehimlenir; kılıfı sayesinde başka bakırın üstünden geçebilir"
    ),
    "A jumper is an insulated wire on the component side, over the parts": (
        "Jumper, parça yüzünde parçaların üstünden geçen izoleli bir teldir"
    ),
    "Connect puts two pins on one net and lays no copper: wiring them comes later": (
        "Bağla, iki pini aynı nete koyar ve bakır döşemez; kablolama sonra gelir"
    ),
    "Clear": "Temizle",
    "Untick every step of this board.": "Bu kartın bütün adımlarının işaretini kaldırır.",
    "{done} of {total} steps done": "{total} adımın {done} tanesi yapıldı",
    "Every step is done.": "Bütün adımlar yapıldı.",
    "Untick all {count} steps done on this board?": (
        "Bu kartta yapılmış {count} adımın işareti kaldırılsın mı?"
    ),
    "Build guide written": "Montaj rehberi yazıldı",
    "Written to {folder}.": "{folder} klasörüne yazıldı.",
    "Written to {folder}, with one other file.": (
        "Bir başka dosyayla birlikte {folder} klasörüne yazıldı."
    ),
    "Written to {folder}, with {count} other files.": (
        "{count} başka dosyayla birlikte {folder} klasörüne yazıldı."
    ),
    "Open the Guide": "Rehberi Aç",
    "Schematic written": "Şema yazıldı",
    "Open the Sheet": "Sayfayı Aç",
    "Nothing to export": "Dışa aktarılacak bir şey yok",
    "This document has no parts to draw yet.": "Bu belgede henüz çizilecek parça yok.",
    "Show the Folder": "Klasörü Göster",
    "Close": "Kapat",
    # -- a part's pinout card (pinoutview) -------------------------------------------------
    "Show Pinout…": "Pin Haritasını Göster…",
    "Pinout card…": "Pin haritası…",
    "Pinout of {part}": "{part} pin haritası",
    "Save SVG…": "SVG Kaydet…",
    "Saves the card on a white background, ready to print.": (
        "Kartı yazdırmaya hazır, beyaz zeminde kaydeder."
    ),
    "SVG pictures (*.svg)": "SVG resimleri (*.svg)",
    "Could not save the card": "Kart kaydedilemedi",
    "Every pin of this part where its pad is, with what it can do.": (
        "Bu parçanın her pini, pedinin olduğu yerde ve neler yapabildiğiyle."
    ),
    # -- right-click -----------------------------------------------------------
    "&Copy This Problem": "Bu Sorunu &Kopyala",
    "Copy &All Problems": "&Tüm Sorunları Kopyala",
    "problems copied to the clipboard": "sorun panoya kopyalandı",
    # -- crash recovery ---------------------------------------------------------
    "Unsaved work was found": "Kaydedilmemiş çalışma bulundu",
    "Perfboard Studio stopped without saving this board. A copy from {when} is "
    "still here. Opening it does not touch the file on disk — you decide "
    "whether to save over it.": (
        "Perfboard Studio bu kartı kaydetmeden durdu. {when} tarihli bir kopyası hâlâ burada. "
        "Onu açmak diskteki dosyaya dokunmaz — üzerine yazıp yazmayacağınıza siz "
        "karar verirsiniz."
    ),
    "Open the Recovered Board": "Kurtarılan Kartı Aç",
    "Discard It": "Kopyayı At",
    "Decide Later": "Sonra Karar Ver",
    "Recovered {name}. It has not been saved yet.": (
        "{name} kurtarıldı. Henüz kaydedilmedi."
    ),
    "Could not write the recovery file — save your work yourself.": (
        "Kurtarma dosyası yazılamadı — çalışmanızı kendiniz kaydedin."
    ),
    # -- a part the library does not have --------------------------------------
    #
    # The families and their measurements. Not identifiers: the IDENTIFIER a custom part
    # gets (`box-4x2-p1-r3-15x10x8`) is engine text and stays untranslated, like a hole
    # address or a DRC rule name, because it is what goes into the file.
    "Custom Part": "Özel Parça",
    "No part matches “{query}”. Try a shorter word, or describe the part with Custom Part…": (
        "“{query}” ile eşleşen bir parça yok. Daha kısa bir kelime deneyin ya da parçayı Özel Parça… ile tanımlayın."
    ),
    # -- what moved in 0.23 (ui/whatsnew.py) -------------------------------------------
    "What moved in 0.23": "0.23'te yeri değişenler",
    "The window is new. Click a line to see where it went.": (
        "Pencere yenilendi. Bir satıra tıklayın; yeni yeri gösterilir."
    ),
    "Board Setup… → Board ▸ Design the Board…": "Kart Ayarları… → Kart ▸ Kartı Tasarla…",
    "Part Properties → Properties, always open on the right": (
        "Parça Özellikleri → Özellikler, sağda hep açık"
    ),
    "The toolbar → tools inside the Board panel": "Araç çubuğu → Kart panelinin içindeki araçlar",
    "Route ▸ Autoroute All Nets → Wiring ▸ Auto-wire Everything": (
        "Yönlendir ▸ Tüm Netleri Otomatik Yönlendir → Kablolama ▸ Hepsini Otomatik Kablola"
    ),
    "The menu bar → ☰ at the top left, or Alt": "Menü çubuğu → sol üstte ☰ ya da Alt",
    "A command you can't find → Ctrl+K, by its name": (
        "Bulamadığınız bir komut → Ctrl+K, adını yazarak"
    ),
    "Got It": "Tamam",
    "What &Moved in 0.23": "0.23'te Ye&ri Değişenler",
    "Where Board Setup, Part Properties, the toolbar and the menus went.": (
        "Kart Ayarları, Parça Özellikleri, araç çubuğu ve menülerin yeni yerleri."
    ),
    "1 part in this group": "Bu grupta 1 parça",
    "{count} parts in this group": "Bu grupta {count} parça",
    "Offered instead": "Bunun yerine önerilenler",
    "Custom Part…": "Özel Parça…",
    "Describe a part the library does not have. It is stored as an identifier "
    "that carries its own dimensions, so it travels with the board.": (
        "Kütüphanede olmayan bir parçayı tarif edin. Ölçülerini kendi taşıyan bir kimlik "
        "olarak saklanır, böylece kartla birlikte gider."
    ),
    "The identifier this part is stored under. It carries the dimensions, so "
    "the part travels with the board rather than living in a library the next "
    "person has to have.": (
        "Bu parçanın saklandığı kimlik. Ölçüleri kendisi taşıdığı için parça, bir sonraki "
        "kişinin kurması gereken bir kütüphanede değil, kartın kendisiyle birlikte gider."
    ),
    "Those measurements do not make a part.": "Bu ölçüler bir parça etmiyor.",
    "{name} — {count} pin, {height} mm tall": "{name} — {count} pin, {height} mm yükseklik",
    "{name} — {count} pins, {height} mm tall": "{name} — {count} pin, {height} mm yükseklik",
    # -- the Parts panel's package families (main._archetype_headings) -------------------
    "Axial resistors and diodes": "Eksenel dirençler ve diyotlar",
    "Resistors and diodes stood on end": "Dik takılan dirençler ve diyotlar",
    "Ceramic disc capacitors": "Seramik disk kondansatörler",
    "Film capacitors": "Film kondansatörler",
    "Electrolytic capacitors": "Elektrolitik kondansatörler",
    "LEDs": "LED'ler",
    "LED packages": "LED kılıfları",
    "Packages: any part of this shape; you give it its value and pin names.": (
        "Kılıflar: bu biçimdeki herhangi bir parça; değerini ve pin adlarını siz verirsiniz."
    ),
    "Crystals": "Kristaller",
    "TO-92 packages": "TO-92 kılıfları",
    "TO-220 packages": "TO-220 kılıfları",
    "DIP packages": "DIP kılıfları",
    "Pin headers": "Pin başlıkları",
    "Female headers": "Dişi pin başlıkları",
    "Right-angle pin headers": "90° pin başlıkları",
    "Right-angle female headers": "90° dişi pin başlıkları",
    "Wire-to-board connectors": "Kablo-kart konnektörleri",
    "IDC box headers": "IDC kutu başlıklar",
    "Screw terminals": "Vidalı klemensler",
    "Screw terminals, wires from above": "Dik klemensler, tel yukarıdan",
    "Potentiometers": "Potansiyometreler",
    "Tactile switches": "Tact butonlar",
    "Relays": "Röleler",
    "Relay packages": "Röle kılıfları",
    "Module packages": "Modül kılıfları",
    "SMD chips on DIP adapters": "DIP adaptöründe SMD çipler",
    "Boxes of any size": "Her boyutta kutular",
    "Any rectangular part": "Herhangi bir dikdörtgen parça",
    "DIP (dual in-line)": "DIP (çift sıra)",
    "Pin header": "Pin başlığı",
    "Screw terminal": "Vidalı klemens",
    "Axial part (resistor, diode, choke)": "Eksenel parça (direnç, diyot, bobin)",
    "Electrolytic capacitor": "Elektrolitik kondansatör",
    "Disc ceramic capacitor": "Disk seramik kondansatör",
    "Film capacitor": "Film kondansatör",
    "LED": "LED",
    "Pins across": "Yatay pin sayısı",
    "Rows of pins": "Pin sırası sayısı",
    "Holes between pins": "Pinler arası delik",
    "Holes between rows": "Sıralar arası delik",
    "Pins per row": "Sıra başına pin",
    "Ways": "Yol sayısı",
    "Wide body (0.6 in)": "Geniş gövde (0,6 inç)",
    "Polarised (banded end)": "Kutuplu (çizgili uç)",
    "Mounted": "Takılışı",
    "Lying flat": "Yatık",
    "Standing on pin 1": "1. pinin üstünde dik",
    "Standing on pin 2": "2. pinin üstünde dik",
    "Lead span (holes)": "Bacak açıklığı (delik)",
    "Lead pitch (holes)": "Bacak aralığı (delik)",
    "Body width (mm)": "Gövde genişliği (mm)",
    "Body depth (mm)": "Gövde derinliği (mm)",
    "Body height (mm)": "Gövde yüksekliği (mm)",
    "Body length (mm)": "Gövde uzunluğu (mm)",
    "Body diameter (mm)": "Gövde çapı (mm)",
    "Can diameter (mm)": "Kutu çapı (mm)",
    "Can height (mm)": "Kutu yüksekliği (mm)",
    "Disc diameter (mm)": "Disk çapı (mm)",
    "Disc thickness (mm)": "Disk kalınlığı (mm)",
    "LED diameter (mm)": "LED çapı (mm)",
    # -- the language of the interface itself ----------------------------------
    "Lan&guage": "&Dil",
    "Language changed": "Dil değişti",
    # -- the theme: dark or light, also from the next start ----------------------
    "&Theme": "&Tema",
    "R&educe Motion": "Hareketi A&zalt",
    "Dismiss": "Kapat",
    "Reduce Motion turned on.": "Hareketi Azalt açıldı.",
    "Reduce Motion turned off.": "Hareketi Azalt kapatıldı.",
    "Turn off interface animations so changes land immediately.": (
        "Arayüz animasyonlarını kapatarak değişikliklerin anında görünmesini sağlar."
    ),
    "&Dark": "&Koyu",
    "&Light": "&Açık",
    "The interface is built in one language when the window opens, so the new "
    "one appears the next time Perfboard Studio starts.": (
        "Arayüz, pencere açılırken tek bir dilde kurulur; yeni dil Perfboard Studio'nun "
        "bir sonraki açılışında görünür."
    ),
    # -- tooltips: what each command actually does -----------------------------
    # Every one of these was English in a Turkish interface, which is the half that
    # matters: a menu item names a command, and the tooltip is where it is explained.
    "Load the file again, discarding what is in this window. The board reloads "
    "itself automatically when it changes on disk and there is nothing unsaved.": (
        "Dosyayı yeniden yükler, bu penceredekini atar. Kaydedilmemiş bir şey yoksa kart, "
        "diskte değiştiğinde kendini zaten otomatik yeniler."
    ),
    "Grid size and substrate. The material is not cosmetic: it decides the iron "
    "temperature the build guide gives and whether the pad-lifting rule applies.": (
        "Izgara ölçüsü ve taban malzemesi. Malzeme süs değildir: montaj rehberindeki havya "
        "sıcaklığını ve ped kalkması kuralının geçerli olup olmadığını belirler."
    ),
    "Mounting holes and edge-connector fingers. A mounting bore takes the copper off the "
    "pads around it, so the board check (DRC) treats a pin left there as an error.": (
        "Montaj delikleri ve kenar konnektörü parmakları. Montaj deliği çevresindeki "
        "pedlerin bakırını alır; bu yüzden kart denetimi (DRC) orada kalan bir pini hata "
        "sayar."
    ),
    "Write the step-by-step soldering guide: one offline HTML file, the wire cut "
    "list and BOM as CSV, and the whole thing as JSON.": (
        "Adım adım lehimleme rehberini yazar: çevrimdışı tek bir HTML dosyası, tel "
        "kesim listesi ve malzeme listesi CSV olarak, tamamı da JSON olarak."
    ),
    "Put the selected parts and copper on the clipboard as text, so a block can "
    "be pasted into another board, another window, or a bug report.": (
        "Seçili parçaları ve bakırı metin olarak panoya koyar; böylece bir blok başka bir "
        "karta, başka bir pencereye ya da bir hata bildirimine yapıştırılabilir."
    ),
    "Place the clipboard's block under the pointer. New references, no net "
    "claim: a copy of R1 is not R1, and its copper is not on R1's net.": (
        "Panodaki bloğu imlecin altına yerleştirir. Yeni referanslar, net iddiası yok: "
        "R1'in kopyası R1 değildir ve bakırı da R1'in netinde değildir."
    ),
    "Copy and paste the selection in one step, beside itself and without "
    "touching the clipboard.": (
        "Seçimi tek adımda kopyalayıp yanına yapıştırır, panoya dokunmadan."
    ),
    "Break the strip at a hole. The cut is drilled through the pad, so that hole "
    "has nothing to solder to afterwards — click a cut again to take it back.": (
        "Şeridi bir delikte koparır. Kesik pedin içinden delinir, dolayısıyla o deliğin "
        "ardından lehimlenecek bir şeyi kalmaz — kesiği geri almak için tekrar tıklayın."
    ),
    "Leave any board mode: placing a part, drawing a conductor, connecting pins.": (
        "Hangi kart kipindeyseniz bırakır: parça yerleştirme, iletken çizme, pin bağlama."
    ),
    "Rearrange the unlocked parts to shorten the connections and make them "
    "solderable as traces rather than wires. Shows the result before applying it.": (
        "Kilitli olmayan parçaları, bağlantıları kısaltmak ve telle değil lehim yoluyla "
        "yapılabilir kılmak için yeniden düzenler. Sonucu uygulamadan önce gösterir."
    ),
    "Search again from a different seed. Annealing is a random walk, so this is "
    "a real second answer rather than the same one twice.": (
        "Farklı bir tohumdan yeniden arar. Tavlama rastgele bir yürüyüştür; bu yüzden bu, "
        "aynı cevabın tekrarı değil gerçek bir ikinci cevaptır."
    ),
    "Click one pin, then another. They end up on the same net: an existing one if "
    "either pin is already on it, or a new one named for you if neither is.": (
        "Bir pine, sonra bir başkasına tıklayın. İkisi aynı nete girer: pinlerden biri "
        "zaten bir netteyse o net, hiçbiri değilse sizin için adlandırılan yeni bir net."
    ),
    "Name a net, then click its pins on the board. Nothing here needs KiCad.": (
        "Bir nete ad verin, sonra pinlerine kart üzerinde tıklayın. Burada KiCad gerekmez."
    ),
    "Click each pin that belongs to the selected net. Right-click or Enter "
    "finishes, and the whole session goes on the history as one step.": (
        "Seçili nete ait her pine tıklayın. Sağ tık veya Enter bitirir ve oturumun tamamı "
        "geçmişe tek adım olarak geçer."
    ),
    "Name, class, and the current and voltage it carries — which nothing else in "
    "the application can set, and which DRC's capacity and creepage rules need.": (
        "Ad, sınıf ve taşıdığı akım ile gerilim — bunları uygulamada başka hiçbir şey "
        "belirleyemez ve DRC'nin kapasite ile yüzeysel kaçak kuralları bunlara ihtiyaç duyar."
    ),
    "Take the pins selected in the Nets panel off their net. Expand a net to "
    "see them.": (
        "Netler panelinde seçili pinleri netlerinden çıkarır. Görmek için neti genişletin."
    ),
    "Forget what the net was for. Copper already laid for it stays on the board, and Redo "
    "Wiring and Remove Out-of-Date Wiring leave it alone from then on.": (
        "Netin ne için olduğunu unutur. Onun için döşenmiş bakır kartta kalır; Kablolamayı "
        "Yeniden Yap ve Eskimiş Kablolamayı Kaldır artık ona dokunmaz."
    ),
    "Remove the wiring and lay it again from nothing. Use this after moving parts: "
    "Auto-wire only adds, so it leaves the copper laid out for where things used to be. "
    "Hand-drawn copper with no net is never touched.": (
        "Kablolamayı söküp sıfırdan yeniden döşer. Parçaları taşıdıktan sonra kullanın: "
        "Otomatik Kablola yalnızca ekler, dolayısıyla eski konumlar için döşenmiş bakırı "
        "yerinde bırakır. Neti olmayan elle çizilmiş bakıra asla dokunulmaz."
    ),
    "Draw the copper on the face you are NOT looking at through the board, dimmed. "
    "Turned off, only a selected wire or a lit net's shows.": (
        "Bakmadığınız yüzdeki bakırı kartın içinden, soluk olarak çizer. Kapatıldığında "
        "yalnızca seçili bir tel ya da vurgulanan bir netinki görünür."
    ),
    "Click two holes. Says how many holes across they are, how far apart in mm, "
    "and how many steps of solder trace it would take to join them — three "
    "different numbers that answer three different questions.": (
        "İki deliğe tıklayın. Kaç delik ötede olduklarını, mm cinsinden aralarındaki "
        "mesafeyi ve birleştirmek için kaç adım lehim yolu gerektiğini söyler — üç ayrı "
        "soruyu yanıtlayan üç ayrı sayı."
    ),
    "Find a part by reference, value or package and centre the view on it. On a dense "
    "board there is otherwise no way to answer “where is R37”.": (
        "Bir parçayı referansından, değerinden ya da kılıfından bulur ve görünümü ona "
        "ortalar. Kalabalık bir kartta “R37 nerede” sorusunun başka yanıtı yoktur."
    ),
    "The board in 3D (Ctrl+3). It is drawn only while its tab is in front: it is the most "
    "expensive view in the window to keep up to date.": (
        "Kart 3D olarak (Ctrl+3). Yalnızca sekmesi öndeyken çizilir: pencerede güncel "
        "tutulması en pahalı görünüm odur."
    ),
    "The mask and finish the board says it has. One that says nothing is drawn "
    "as its material is sold: green and tinned for FR-4, bare copper on phenolic.": (
        "Kartın söylediği maske ve kaplama. Bir şey söylemeyen kart, malzemesinin satıldığı "
        "gibi çizilir: FR-4 yeşil ve kalaylı, pertinaks çıplak bakır."
    ),
    "Every binding, read off this menu bar — plus the board gestures, which are "
    "on no menu and were previously only in the source.": (
        "Her kısayol, bu menü çubuğundan okunarak — artı hiçbir menüde olmayan ve daha "
        "önce yalnızca kaynak kodda bulunan kart hareketleri."
    ),
    "Wakes DRC's current-capacity rule and picks the wire gauge on the build "
    "guide's cut list. Nothing else in the application can set it.": (
        "DRC'nin akım kapasitesi kuralını uyandırır ve montaj rehberinin kesim listesindeki "
        "tel kalınlığını seçer. Uygulamada bunu başka hiçbir şey belirleyemez."
    ),
    "Wakes DRC's creepage rule above the mains threshold. A -12 V rail is an "
    "ordinary value here, which is why it needs its own tick rather than a zero.": (
        "Şebeke eşiğinin üstünde DRC'nin yüzeysel kaçak kuralını uyandırır. -12 V'luk bir "
        "ray burada sıradan bir değerdir; bu yüzden sıfır yerine kendi kutucuğu gerekir."
    ),
    "This board prints its own addresses, so the editor's ruler would repeat them.": (
        "Bu kart kendi adreslerini basıyor, düzenleyicinin cetveli onları tekrarlar."
    ),
    "Column letters and row numbers along the edges of the view.": (
        "Görünümün kenarları boyunca sütun harfleri ve satır numaraları."
    ),
    "Only stripboard has tracks to cut. Board ▸ Design the Board ▸ Kind.": (
        "Yalnızca şeritli kartta kesilecek şerit vardır. Kart ▸ Kartı Tasarla ▸ Tür."
    ),
    # -- the status bar's fixed sentences --------------------------------------
    "Nothing to place: the board is empty.": "Yerleştirilecek bir şey yok: kart boş.",
    "Cancelled before an arrangement was finished; the board is as it was.": (
        "Bir yerleşim tamamlanmadan iptal edildi; kart olduğu gibi kaldı."
    ),
    "Cancelled before a board was tried; nothing changed.": "Hiçbir kart denenmeden iptal edildi; hiçbir şey değişmedi.",
    "Trying boards was cancelled after {count} board.": "Kart denemesi {count} karttan sonra iptal edildi.",
    "Trying boards was cancelled after {count} boards.": "Kart denemesi {count} karttan sonra iptal edildi.",
    "Select a net in the Nets panel, or a part on the board, then auto-wire.": (
        "Netler panelinden bir net ya da kart üzerinden bir parça seçin, sonra otomatik "
        "kablolayın."
    ),
    "Select a net in the Nets panel, or a part on the board, then redo its wiring.": (
        "Netler panelinden bir net ya da kart üzerinden bir parça seçin, sonra "
        "kablolamasını yeniden yapın."
    ),
    "There is no circuit yet, so there is nothing to wire.": (
        "Henüz devre yok, dolayısıyla kablolanacak bir şey de yok."
    ),
    "No out-of-date wiring: every piece still connects the net it claims.": (
        "Eskimiş kablolama yok: her parçası hâlâ iddia ettiği neti bağlıyor."
    ),
    "Select a part or a conductor on the board first, then copy it.": (
        "Önce kart üzerinden bir parça ya da iletken seçin, sonra kopyalayın."
    ),
    "Select a part or a conductor on the board first, then duplicate it.": (
        "Önce kart üzerinden bir parça ya da iletken seçin, sonra çoğaltın."
    ),
    "There is no block on the clipboard. Copy a part or some copper first.": (
        "Panoda blok yok. Önce bir parça ya da biraz bakır kopyalayın."
    ),
    "That block does not fit on this board.": "O blok bu karta sığmıyor.",
    "There are no parts on this board yet.": "Bu kartta henüz parça yok.",
    "Click a hole to cut the strip there; click a cut again to take it back. "
    "Esc ends.": (
        "Şeridi kesmek için bir deliğe tıklayın; kesiği geri almak için tekrar tıklayın. "
        "Esc bitirir."
    ),
    "This board has never been saved, so there is nothing on disk to reload.": (
        "Bu kart hiç kaydedilmedi, dolayısıyla diskte yeniden yüklenecek bir şey yok."
    ),
    "Click a pin, then the pin it joins. Neither on a net yet? One gets made. "
    "Esc cancels.": (
        "Bir pine, sonra birleşeceği pine tıklayın. Hiçbiri bir nette değilse yeni bir net "
        "oluşturulur. Esc iptal eder."
    ),
    "Select the pins to disconnect in the Nets panel — expand a net to see "
    "them.": (
        "Ayrılacak pinleri Netler panelinden seçin — görmek için bir neti genişletin."
    ),
    "Select one net in the Nets panel first.": "Önce Netler panelinden tek bir net seçin.",
    "Opening the 3D view builds it — this takes a moment.": (
        "3D görünümü açmak onu kurar — bu biraz sürer."
    ),
    # -- dialog titles ---------------------------------------------------------
    "Redo the wiring of the nets whose parts moved?": (
        "Parçaları taşınan netlerin kablolaması yeniden yapılsın mı?"
    ),
    "<b>{names}</b> still carry the copper laid out before a part moved.<p>Auto-wire only "
    "adds, so wiring now leaves that copper in place and puts more beside it. Redoing "
    "their wiring removes it and plans again.</p>": (
        "<b>{names}</b> hâlâ bir parça taşınmadan önce döşenen bakırı taşıyor.<p>Otomatik "
        "Kablola yalnızca ekler; şimdi kablolamak o bakırı yerinde bırakıp yanına yenisini "
        "koyar. Kablolamayı yeniden yapmak onu söküp yeniden planlar.</p>"
    ),
    "Imported with warnings": "Uyarılarla içe aktarıldı",
    "Imported {count} net from {name}": "{name} dosyasından {count} net içe aktarıldı",
    "Imported {count} nets from {name}": "{name} dosyasından {count} net içe aktarıldı",
    "with warnings:": "uyarılar:",
    "… and {count} more": "… ve {count} tane daha",
    # -- the status bar and the panels' summaries ---------------------------------
    # These were the last English left on a Turkish screen: the menus were translated
    # and the numbers under them were not.
    "done": "bitti",
    "Not on the board: {pins}": "Kartta değil: {pins}",
    "not on the board": "kartta değil",
    "{matched} of {total} nets match · {opens} broken · {shorts} shorted": (
        "{total} netin {matched} tanesi uyuşuyor · {opens} kopuk · {shorts} kısa devre"
    ),
    "{count} not on the board yet": "{count} tanesi henüz kartta değil",
    "…and {count} more": "…ve {count} tane daha",
    "3D view unavailable:": "3D görünüm kullanılamıyor:",
    "locked": "kilitli",
    # -- the selection verbs, spliced into one sentence -----------------------------
    "Select a part on the board first, then {what}.": "Önce kartta bir parça seçin, sonra "
                                                      "{what}.",
    "rotate it": "döndürün",
    "mirror it": "aynalayın",
    "delete it": "silin",
    "lock or unlock it": "kilitleyin ya da kilidini açın",
    "edit its properties": "özelliklerini düzenleyin",
    "change it": "değiştirin",
    "{count} refused: {reasons}": "{count} reddedildi: {reasons}",
    "Rotated {count} part": "{count} parça döndürüldü",
    "Rotated {count} parts": "{count} parça döndürüldü",
    "Mirrored {count} part": "{count} parça aynalandı",
    "Mirrored {count} parts": "{count} parça aynalandı",
    "Move to &Solder Side": "&Lehim Yüzüne Al",
    "A part on the solder side is put in from underneath, turned over, so it is mirrored; "
    "its leads are soldered on the component side.": (
        "Lehim yüzündeki bir parça alttan, ters çevrilerek takılır; bu yüzden aynalıdır. "
        "Bacakları parça yüzünde lehimlenir."
    ),
    "Move to Component &Side": "Parça Yüzüne A&l",
    "move it to the other side": "öbür yüze alın",
    "Moved {count} part to the solder side: Ctrl+F turns the board over": "{count} parça lehim yüzüne alındı: Ctrl+F kartı çevirir",
    "Moved {count} parts to the solder side: Ctrl+F turns the board over": "{count} parça lehim yüzüne alındı: Ctrl+F kartı çevirir",
    "Moved {count} part to the component side": "{count} parça, parça yüzüne alındı",
    "Moved {count} parts to the component side": "{count} parça, parça yüzüne alındı",
    "{count} of {total} parts changed holes: its wiring needs redoing": (
        "{total} parçadan {count} tanesi başka deliklere geçti: kablolaması yeniden yapılmalı"
    ),
    "{count} of {total} parts changed holes: their wiring needs redoing": (
        "{total} parçadan {count} tanesi başka deliklere geçti: kablolaması yeniden yapılmalı"
    ),
    "{ref} is on the solder side, turned over, so it is mirrored already. Shift+M brings it "
    "back to the component side.": (
        "{ref} lehim yüzünde, ters çevrilmiş olduğu için zaten aynalı. Shift+M onu parça "
        "yüzüne geri getirir."
    ),
    "Locked {count} part": "{count} parça kilitlendi",
    "Locked {count} parts": "{count} parça kilitlendi",
    "Unlocked {count} part": "{count} parçanın kilidi açıldı",
    "Unlocked {count} parts": "{count} parçanın kilidi açıldı",
    "Deleted {count} part": "{count} parça silindi",
    "Deleted {count} parts": "{count} parça silindi",
    "Disconnected {count} pin": "{count} pin ayrıldı",
    "Disconnected {count} pins": "{count} pin ayrıldı",
    # -- confirmations, with the verb on the button ------------------------------------
    "Delete {refs}?": "{refs} silinsin mi?",
    "The selected conductor goes with them.": "Seçili iletken de onlarla birlikte silinir.",
    "The {count} selected conductors go with them.": (
        "Seçili {count} iletken de onlarla birlikte silinir."
    ),
    "Other wires and traces are left in place — the checks will point at anything left "
    "dangling.": (
        "Diğer teller ve lehim yolları yerinde kalır — boşta kalan ne varsa denetimler gösterir."
    ),
    "Delete net {name}?": "{name} neti silinsin mi?",
    "{count} conductor already laid for it stays on the board, and Redo Wiring and Remove Out-of-Date Wiring leave it alone from then on.": "Onun için döşenmiş {count} iletken kartta kalır; Kablolamayı Yeniden Yap ve Eskimiş Kablolamayı Kaldır artık ona dokunmaz.",
    "{count} conductors already laid for it stay on the board, and Redo Wiring and Remove Out-of-Date Wiring leave them alone from then on.": "Onun için döşenmiş {count} iletken kartta kalır; Kablolamayı Yeniden Yap ve Eskimiş Kablolamayı Kaldır artık onlara dokunmaz.",
    "{name} has changes that are not saved.": "{name} üzerinde kaydedilmemiş değişiklikler var.",
    "This board has changes that are not saved.": "Bu kartta kaydedilmemiş değişiklikler var.",
    "Don't Save": "Kaydetme",
    "Saving keeps them; discarding loses them for good.": (
        "Kaydederseniz korunurlar; kaydetmezseniz temelli kaybolurlar."
    ),
    "Discard the unsaved changes in this window and load {name} as it is "
    "on disk?": "Bu penceredeki kaydedilmemiş değişiklikler atılıp {name} diskteki haliyle yüklensin mi?",
    "This cannot be undone: reloading replaces the document, and the undo "
    "history with it.": (
        "Bu geri alınamaz: yeniden yüklemek belgeyi ve onunla birlikte geri alma geçmişini "
        "değiştirir."
    ),
    "Reload": "Yeniden Yükle",
    "Reloaded {name}": "{name} yeniden yüklendi",
    # -- files -------------------------------------------------------------------------
    "Open a board": "Kart aç",
    "Save As": "Farklı Kaydet",
    "Perfboard Studio documents (*.perf)": "Perfboard Studio belgeleri (*.perf)",
    "Loaded {name}": "{name} yüklendi",
    "({count} warning)": "({count} uyarı)",
    "({count} warnings)": "({count} uyarı)",
    "Opened with warnings": "Uyarılarla açıldı",
    "{name} loaded, but not all of it was understood:": "{name} yüklendi, ama tamamı anlaşılamadı:",
    "Save failed": "Kaydedilemedi",
    "Could not write {path}: {reason}": "{path} yazılamadı: {reason}",
    "Saved {path}": "Kaydedildi: {path}",
    "Exported {path}": "Dışa aktarıldı: {path}",
    "Exported {first} and {second}": "{first} ve {second} dışa aktarıldı",
    "Could not write the PDF: {reason}": "PDF yazılamadı: {reason}",
    "Could not write {path}. Is the folder writable?": "{path} yazılamadı. Klasör yazılabilir mi?",
    "PDF written": "PDF yazıldı",
    "This machine cannot render 3D off screen, so no PNG was written.": (
        "Bu makine 3D'yi ekran dışında çizemiyor, o yüzden PNG yazılmadı."
    ),
    # -- the progress dialog --------------------------------------------------------------
    "Removing the wiring and laying it again…": "Kablolama sökülüp yeniden döşeniyor…",
    "Wiring with every style…": "Her tarzla kablolanıyor…",
    "Wiring…": "Kablolanıyor…",
    "Planning cuts and links…": "Kesikler ve bağlantılar planlanıyor…",
    "Planning jumpers…": "Jumper'lar planlanıyor…",
    "Border, left and right": "Kenar payı, sağ ve sol",
    "Border, top and bottom": "Kenar payı, üst ve alt",
    "Full size · 830 points · 63 columns": "Tam boy · 830 nokta · 63 sütun",
    "Half size · 400 points · 30 columns": "Yarım boy · 400 nokta · 30 sütun",
    "Mini · 170 points · 17 columns, no rails": "Mini · 170 nokta · 17 sütun, raysız",
    "Channel": "Oluk",
    "Narrow part": "Dar kısım",
    "300 mil · standard, a DIP straddles it": "300 mil · standart, DIP üstüne oturur",
    "600 mil · Arduino Nano": "600 mil · Arduino Nano için",
    "700 mil · Raspberry Pi Pico": "700 mil · Raspberry Pi Pico için",
    "900 mil · narrow ESP32 devkit": "900 mil · dar ESP32 geliştirme kartı",
    "1000 mil · ESP32 devkit": "1000 mil · ESP32 geliştirme kartı",
    "900 mil flex · 300 mil for columns 1–39": "900 mil esnek · 1–39. sütunlarda 300 mil",
    "1000 mil flex · 300 mil for columns 1–39": "1000 mil esnek · 1–39. sütunlarda 300 mil",
    "Wide all the way": "Baştan sona geniş",
    " columns": " sütun",
    "How many columns, from column 1, keep the ordinary 0.3 inch channel with their strips moved in to it, so a DIP still fits beside the module.": "1. sütundan başlayarak kaç sütunun, şeritleri ona doğru kaydırılmış olarak olağan 0,3 inçlik oluğu koruduğu; böylece modülün yanına hâlâ bir DIP sığar.",
    "Nothing is soldered on a breadboard: use a jumper or an insulated wire.": "Breadboard'da lehim yapılmaz: jumper ya da izoleli tel kullanın.",
    "Stopping, and keeping the best found so far…": (
        "Durduruluyor; şimdiye kadar bulunan en iyisi tutuluyor…"
    ),
    # -- the board materials, as Board Setup lists them --------------------------------
    "FR-4 — glass epoxy, the green kind. Tolerates heat well.": (
        "FR-4 — cam epoksi, yeşil olan. Isıya iyi dayanır."
    ),
    "FR-2 — phenolic paper (\"pertinaks\"), the brown kind. Pads lift easily.": (
        "FR-2 — fenolik kâğıt (\"pertinaks\"), kahverengi olan. Pedler kolay kalkar."
    ),
    "FR-1 — phenolic paper, as FR-2.": "FR-1 — fenolik kâğıt, FR-2 gibi.",
    # -- the file watcher, the planner and the nets ------------------------------------
    "Still planning — cancel it or wait for it before closing.": (
        "Planlama sürüyor — kapatmadan önce iptal edin ya da bitmesini bekleyin."
    ),
    "{name} changed on disk but could not be read: {problem}": (
        "{name} diskte değişti ama okunamadı: {problem}"
    ),
    "{name} changed on disk, and this window has unsaved edits. "
    "File ▸ Reload from Disk to take the file's version.": (
        "{name} diskte değişti ve bu pencerede kaydedilmemiş düzenlemeler var. "
        "Dosyanın sürümünü almak için Dosya ▸ Diskten Yeniden Yükle."
    ),
    "Reloaded {name}: it changed on disk, and the undo history went with it": (
        "{name} yeniden yüklendi: diskte değişmişti, geri alma geçmişi de onunla gitti"
    ),
    # -- the board's own prose: measuring, picking pins, joining them -----------------
    "{hole} — the same hole.": "{hole} — aynı delik.",
    "holes": "delik",
    "{mm:.2f} mm apart": "{mm:.2f} mm arayla",
    "{count} step by trace": "lehim yoluyla {count} adım",
    "{count} steps by trace": "lehim yoluyla {count} adım",
    "Click the first hole.": "İlk deliğe tıklayın.",
    "From {hole} — click the second hole.": "{hole} deliğinden — ikinci deliğe tıklayın.",
    "No component pin at {hole}.": "{hole} deliğinde parça pini yok.",
    "{pin} is already on the list.": "{pin} zaten listede.",
    "{pin} is already on {net}.": "{pin} zaten {net} üzerinde.",
    "{pin} belongs to {net}. Disconnect it there first — a pin can only "
    "be on one net.": (
        "{pin} {net} netine ait. Önce oradan ayırın — bir pin yalnızca bir nette olabilir."
    ),
    "{pin} is already the pin you started from.": "{pin} zaten başladığınız pin.",
    "{a} and {b} are both already on {net}.": "{a} ve {b} zaten {net} üzerinde.",
    "{a} is on {net_a} and {b} is on {net_b}. Joining two nets is a change to "
    "the circuit — disconnect one of the pins first.": (
        "{a} {net_a} üzerinde, {b} ise {net_b} üzerinde. İki neti birleştirmek devreyi "
        "değiştirmektir — önce pinlerden birini ayırın."
    ),
    # -- the sheet -----------------------------------------------------------------------
    "not in the design": "tasarımda yok",
    "not placed yet": "henüz yerleştirilmedi",
    # -- custom part: a body off its pins, and the IDC box header ------------------------
    "Body offset along the pins (mm)": "Gövde kayması, pin sırası boyunca (mm)",
    "Body offset across the pins (mm)": "Gövde kayması, pin sırasına dik (mm)",
    "IDC box header (ribbon cable)": "IDC kutu başlık (şerit kablo)",
    # -- custom part: a surface-mount chip on a DIP adapter --------------------------------
    "Surface-mount chip on a DIP adapter": "DIP adaptöründe yüzey montaj çip",
    "Package": "Kılıf",
    "Holes between rows (0 for the usual)": "Sıralar arası delik (olağanı için 0)",
    # -- what a part says about itself (PinoutEditor) -------------------------------------
    "From the package": "Gövdeden",
    "NPN transistor (names B, C, E)": "NPN transistör (adlar B, C, E)",
    "PNP transistor (names B, C, E)": "PNP transistör (adlar B, C, E)",
    "N-channel MOSFET (names G, D, S)": "N kanallı MOSFET (adlar G, D, S)",
    "P-channel MOSFET (names G, D, S)": "P kanallı MOSFET (adlar G, D, S)",
    "Zener diode": "Zener diyot",
    "Fuse or PTC": "Sigorta ya da PTC",
    "Battery (names + and -)": "Pil (adlar + ve -)",
    "DC jack (names + and -)": "DC jak (adlar + ve -)",
    "Voltage regulator (names IN and OUT)": "Voltaj regülatörü (adlar IN ve OUT)",
    "Relay (names COIL, COIL, COM, NO, NC)": "Röle (adlar COIL, COIL, COM, NO, NC)",
    "Switch (two leads, three with a COM, or A1, COM1, B1, A2…)": "Anahtar (iki bacak, COM'lu üç, ya da A1, COM1, B1, A2…)",
    "Pushbutton": "Basmalı buton",
    "Buzzer (names + and -)": "Buzzer (adlar + ve -)",
    "Inductor": "Bobin",
    "Motor (two leads)": "Motor (iki bacak)",
    "Optocoupler (names A, K, C, E)": "Optokuplör (adlar A, K, C, E)",
    "CR2032 coin cell holder, Keystone 1067 (vertical)": (
        "CR2032 düğme pil yuvası, Keystone 1067 (dikey)"
    ),
    "Stands one 20 mm coin cell on edge: CR2032, CR2016, CL2025, DL2020": (
        "Bir adet 20 mm düğme pili ayakta tutar: CR2032, CR2016, CL2025, DL2020"
    ),
    "The mounting leg sits 7.1 mm to one side of the pins and wants a hole of its own, "
    "which the 2.54 mm grid does not have (the drawing gives 2.4 mm for the pad and "
    "1.57 mm for the leg): drill it. Match + and - to the marks on the holder before "
    "soldering, not to the order here.": (
        "Montaj bacağı pinlerin 7,1 mm yanında durur ve kendi deliğini ister; 2,54 mm'lik "
        "ızgarada böyle bir delik yoktur (çizim ped için 2,4 mm, bacak için 1,57 mm verir): "
        "kendiniz delin. + ve - uçlarını buradaki sıraya göre değil, yuvanın üzerindeki "
        "işaretlere göre bağlayın."
    ),
    "What this part is, when its package cannot say. A transistor symbol is "
    "drawn only once its leads are named below, because which leg is the gate "
    "is a fact about the part, not the package.": (
        "Gövdesinin söyleyemediği durumda bu parçanın ne olduğu. Transistör sembolü ancak "
        "bacakları aşağıda adlandırılınca çizilir, çünkü hangi bacağın geyt olduğu gövdenin "
        "değil parçanın bilgisidir."
    ),
    "Pin": "Pin no",
    "What the datasheet calls each lead. Printed on the schematic and in the "
    "soldering guide, so a module's pin reads as GPIO21 rather than 21.": (
        "Veri sayfasının her bacağa verdiği ad. Şemada ve lehim rehberinde basılır; böylece "
        "bir modülün pini 21 değil GPIO21 diye okunur."
    ),
    "Symbol": "Sembol",
    "Pin names": "Pin adları",
    "The package calls this pin {name}.": "Kılıf bu pini {name} olarak adlandırıyor.",
    "Pin names from the catalog's {part}.": "Pin adları katalogdaki {part} parçasından.",
    "These names were typed here and are kept. The catalog's {part} is {pins}.": (
        "Bu adlar burada yazıldı ve korunuyor. Katalogdaki {part}: {pins}."
    ),
    # -- naming the board ------------------------------------------------------------
    "Rena&me Board…": "Kar&tı Yeniden Adlandır…",
    "The board's title, printed on the build guide, on the schematic and on "
    "the project folder. A board is named after its file when first saved.": (
        "Kartın başlığı: montaj rehberine, şemaya ve proje klasörüne basılır. Kart ilk "
        "kaydedildiğinde dosyasının adını alır."
    ),
    "Screw terminal, wires from above (vertical)": "Klemens, tel yukarıdan (dik)",
    # -- parts off the board -------------------------------------------------
    "Wires to a part off the board (panel pot, jack, switch)": (
        "Kart dışındaki parçaya giden teller (panel potu, jak, anahtar)"
    ),
    "Wires": "Tel sayısı",
    "Holes between pads": "Pedler arası delik",
    "Wire length (mm, 0 to cut to fit)": "Tel boyu (mm; ölçüye göre kesmek için 0)",
    "Parts off the board": "Kart dışındaki parçalar",
    "&Mount on the Panel": "&Panele Monte Et",
    "Off the board and wired to it instead — a pot on the panel, a jack in the enclosure. "
    "Its pins become the pads its wires land in.": (
        "Kartın dışına alınır ve karta tellerle bağlanır — paneldeki bir pot, kutudaki bir "
        "jak gibi. Pinleri, tellerinin geldiği pedlere dönüşür."
    ),
    "{ref} has no package this program can build.": (
        "{ref} için bu programın oluşturabileceği bir kılıf yok."
    ),
    "{ref} is off the board now, wired to it. Its wires land where its pins were; the build "
    "guide says where each one goes.": (
        "{ref} artık kartın dışında, karta tellerle bağlı. Telleri pinlerinin olduğu yere "
        "geliyor; hangisinin nereye gittiğini montaj rehberi söylüyor."
    ),
    "Potentiometer (three leads, the middle one the wiper)": (
        "Potansiyometre (üç uç, ortadaki sürgü)"
    ),
    "LED (names A, K)": "LED (adlar A, K)",
    # -- the catalog and modules ---------------------------------------------
    "Transistors": "Transistörler",
    "MOSFETs": "MOSFET'ler",
    "Regulators and references": "Regülatörler ve referanslar",
    "Diodes": "Diyotlar",
    "Protection": "Koruma",
    "Sensors": "Sensörler",
    "ICs": "Entegreler",
    "Modules": "Modüller",
    "Check": "Kontrol et",
    "Source": "Kaynak",
    "Module on header pins (dev board, breakout)": "Pin başlıklı modül (geliştirme kartı, breakout)",
    "Pin columns": "Pin sütunu",
    "Pins per column": "Sütun başına pin",
    "Holes between columns": "Sütunlar arası delik",
    "Holes between pins in a column": "Sütundaki pinler arası delik",
    "Module board width (mm)": "Modül kartının genişliği (mm)",
    "Module board length (mm)": "Modül kartının boyu (mm)",
    "Tallest part on it (mm)": "Üstündeki en uzun parça (mm)",
    "Plugged into female headers": "Dişi başlığa takılı",
    "Board offset across the columns (mm)": "Kartın sütunlara dik kayması (mm)",
    "Board offset along the columns (mm)": "Kartın sütun boyunca kayması (mm)",
    "Pin names, in pin order:": "Pin adları, pin sırasıyla:",
    "One per line, or separated by commas or spaces: 3V3 GND TX RX…": (
        "Her satıra bir tane, ya da virgül veya boşlukla ayrılmış: 3V3 GND TX RX…"
    ),
    "Pin 1 first, then row by row: left to right across the columns, then the "
    "next row down. Leave it empty to number the pins only.": (
        "Önce pin 1, sonra satır satır: sütunlar boyunca soldan sağa, sonra bir alttaki "
        "satır. Boş bırakılırsa pinler yalnız numaralanır."
    ),
    "{names} for {pins}.": "{pins} için {names}.",
    "{count} name": "{count} ad",
    "{count} names": "{count} ad",
    "Sho&w Pin Names": "P&in Adlarını Göster",
    "No room to print:": "Basacak yer yok:",
    "Show Problem Mar&ks": "So&run İşaretlerini Göster",
    "A small mark on each part, or beside each hole, the board check finds fault with. Rest the pointer on one to read what is wrong; click it to go to its row.": (
        "Kart denetiminin kusur bulduğu her parçanın üstünde ya da deliğin yanında küçük bir işaret. Ne olduğunu okumak için üzerine gelin, satırına gitmek için tıklayın."
    ),
    "Show Labels on &the Board": "Karttaki &Etiketleri Göster",
    "Show the labels written on the board, on the board and in 3D.": (
        "Karta yazılmış etiketleri kartta ve 3D'de gösterir."
    ),
    "Add La&bel…": "&Etiket Ekle…",
    "Write something on the board — \"MOTOR 24V\" beside the terminal that "
    "takes it. Printed on the 1:1 sheet and in the guide's pictures; drag it "
    "into place, double-click it to change it.": (
        "Karta bir şey yazar — onu alan klemensin yanına \"MOTOR 24V\" gibi. 1:1 çıktıda "
        "ve rehberin resimlerinde basılır; sürükleyerek yerleştirin, değiştirmek için çift "
        "tıklayın."
    ),
    "Board Label": "Kart Etiketi",
    "What to write on the board: MOTOR 24V, CAN →…": "Karta ne yazılacak: MOTOR 24V, CAN →…",
    "Component": "Parça",
    "Solder": "Lehim",
    "A label on the solder side is written where the wiring is checked, and reads "
    "the right way round from underneath.": (
        "Lehim yüzündeki etiket, bağlantıların kontrol edildiği yere yazılır ve alttan "
        "bakınca düz okunur."
    ),
    "Edit Label…": "Etiketi Düzenle…",
    "Add Label Here…": "Buraya Etiket Ekle…",
    "Print each part's pin names beside its pins, on the board and in 3D. Turn it off "
    "while placing or wiring a crowded board.": (
        "Her parçanın pin adlarını pinlerinin yanına yazar, kartta ve 3D'de. Kalabalık bir "
        "kartı yerleştirirken ya da kablolarken kapatın."
    ),
    # -- the parts catalog -------------------------------------------------------------
    # What each part is and what to check on the one in hand: ``catalog.CATALOG``'s
    # summaries and checks, shown in the parts list's tooltips. Reached through t() by
    # variable, so ``tests/test_i18n.py`` reads them out of the catalog itself. The
    # datasheet a pinout comes from is a citation and stays as it is written. Four
    # summaries read the same in Turkish ("NPN Darlington, 60 V, 5 A") and are not here.
    "NPN, 45 V, 100 mA, general purpose": "NPN, 45 V, 100 mA, genel amaçlı",
    "NPN, 30 V, 100 mA, general purpose": "NPN, 30 V, 100 mA, genel amaçlı",
    "PNP, 45 V, 100 mA, general purpose": "PNP, 45 V, 100 mA, genel amaçlı",
    "PNP, 30 V, 100 mA, general purpose": "PNP, 30 V, 100 mA, genel amaçlı",
    "NPN, 40 V, 200 mA, general purpose": "NPN, 40 V, 200 mA, genel amaçlı",
    "NPN, 30 V, 50 mA, low noise, high gain": "NPN, 30 V, 50 mA, düşük gürültülü, yüksek kazançlı",
    "PNP, 40 V, 200 mA, general purpose": "PNP, 40 V, 200 mA, genel amaçlı",
    "NPN, 40 V, 600 mA, switching (plastic TO-92, sold as PN2222A)": (
        "NPN, 40 V, 600 mA, anahtarlama (plastik TO-92, PN2222A adıyla satılır)"
    ),
    "Check the legs against the datasheet of the part you have before soldering.": (
        "Lehimlemeden önce elinizdeki parçanın bacaklarını veri sayfasıyla karşılaştırın."
    ),
    "The metal-can (TO-18) 2N2222 is pinned differently. Check the legs against the "
    "datasheet of the part you have before soldering.": (
        "Metal kılıflı (TO-18) 2N2222'nin bacak dizilişi farklıdır. Lehimlemeden önce "
        "elinizdeki parçanın bacaklarını veri sayfasıyla karşılaştırın."
    ),
    "The tab is the collector. Check the legs against the datasheet of the part you "
    "have before soldering.": (
        "Tırnak kolektöre bağlıdır. Lehimlemeden önce elinizdeki parçanın bacaklarını veri "
        "sayfasıyla karşılaştırın."
    ),
    "NPN power, 100 V, 3 A": "NPN güç, 100 V, 3 A",
    "NPN power, 100 V, 6 A": "NPN güç, 100 V, 6 A",
    "N-channel, 60 V, 200 mA, small signal": "N kanal, 60 V, 200 mA, küçük sinyal",
    "N-channel, 60 V, 500 mA, small signal": "N kanal, 60 V, 500 mA, küçük sinyal",
    "Pinned the other way round from the 2N7000. Check the legs against the datasheet "
    "of the part you have before soldering.": (
        "Bacak dizilişi 2N7000'in tersidir. Lehimlemeden önce elinizdeki parçanın "
        "bacaklarını veri sayfasıyla karşılaştırın."
    ),
    "N-channel, 100 V, 33 A, 10 V gate": "N kanal, 100 V, 33 A, 10 V geyt",
    "N-channel, 55 V, 49 A, 10 V gate": "N kanal, 55 V, 49 A, 10 V geyt",
    "N-channel, 55 V, 47 A, logic-level gate (on from 5 V)": (
        "N kanal, 55 V, 47 A, lojik seviye geyt (5 V ile iletime geçer)"
    ),
    "N-channel, 100 V, 9.7 A, 10 V gate": "N kanal, 100 V, 9,7 A, 10 V geyt",
    "N-channel, 55 V, 110 A, 10 V gate": "N kanal, 55 V, 110 A, 10 V geyt",
    "P-channel, -100 V, -23 A": "P kanal, -100 V, -23 A",
    "P-channel, -55 V, -74 A": "P kanal, -55 V, -74 A",
    "P-channel, -55 V, -19 A": "P kanal, -55 V, -19 A",
    "The tab is the drain.": "Tırnak drain'e bağlıdır.",
    "The tab is the drain. Not fully on from a 3.3 V or 5 V pin.": (
        "Tırnak drain'e bağlıdır. 3,3 V ya da 5 V'luk bir pinden tam iletime geçmez."
    ),
    "The tab is the drain. As a high-side switch: source to the supply. As reverse-polarity protection: drain to the input, source to the load.": (
        "Tırnak drain'e bağlıdır. Üst taraf anahtarı olarak: source beslemeye bağlanır. "
        "Ters kutup koruması olarak: drain girişe, source yüke bağlanır."
    ),
    "Linear regulator, +5 V, 1.5 A": "Lineer regülatör, +5 V, 1,5 A",
    "Linear regulator, +9 V, 1.5 A": "Lineer regülatör, +9 V, 1,5 A",
    "Linear regulator, +12 V, 1.5 A": "Lineer regülatör, +12 V, 1,5 A",
    "Linear regulator, -5 V, 1.5 A": "Lineer regülatör, -5 V, 1,5 A",
    "Linear regulator, +5 V, 100 mA": "Lineer regülatör, +5 V, 100 mA",
    "The tab is ground.": "Tırnak toprağa bağlıdır.",
    "The tab is ground. Needs 0.33 uF on the input and 0.1 uF on the output.": (
        "Tırnak toprağa bağlıdır. Girişte 0,33 µF, çıkışta 0,1 µF ister."
    ),
    "NOT pinned like a 7805: the tab is the INPUT.": (
        "Bacak dizilişi 7805 gibi DEĞİL: tırnak GİRİŞE bağlıdır."
    ),
    "Adjustable regulator, +1.25 to +37 V, 1.5 A": (
        "Ayarlı regülatör, +1,25 ile +37 V arası, 1,5 A"
    ),
    "Adjustable regulator, -1.25 to -37 V, 1.5 A": (
        "Ayarlı regülatör, -1,25 ile -37 V arası, 1,5 A"
    ),
    "The tab is the output.": "Tırnak çıkışa bağlıdır.",
    "NOT pinned like an LM317: the tab is the INPUT.": (
        "Bacak dizilişi LM317 gibi DEĞİL: tırnak GİRİŞE bağlıdır."
    ),
    "Adjustable shunt reference, 2.5 to 36 V": "Ayarlı şönt referans, 2,5 ile 36 V arası",
    "Small-signal diode, 100 V, 200 mA": "Küçük sinyal diyodu, 100 V, 200 mA",
    "DB107 bridge rectifier": "DB107 köprü diyot",
    "2W10 round bridge rectifier": "2W10 yuvarlak köprü diyot",
    "Four diodes in one part: AC in, DC out, 1000 V, 1 A": "Tek parçada dört diyot: AC girer, DC çıkar, 1000 V, 1 A",
    "Four diodes in one round part: AC in, DC out, 1000 V, 2 A": "Tek yuvarlak parçada dört diyot: AC girer, DC çıkar, 1000 V, 2 A",
    "+, - and two ~ are moulded on its top: + and - are on the same side. For the low voltage side of a transformer or adapter only, never mains on a perfboard.": "Üstünde +, - ve iki ~ yazar: + ve - aynı kenardadır. Yalnızca bir trafonun ya da adaptörün düşük gerilim tarafı içindir; delikli karta asla şebeke gerilimi vermeyin.",
    "Its longer leg is +, and - is straight across from it. For the low voltage side of a transformer or adapter only, never mains on a perfboard.": "Uzun bacağı +'dır, - ise tam karşısındadır. Yalnızca bir trafonun ya da adaptörün düşük gerilim tarafı içindir; delikli karta asla şebeke gerilimi vermeyin.",
    "5 V Supply from a Transformer (DB107 + 7805)": "Trafodan 5 V Güç Kaynağı (DB107 + 7805)",
    "A 9 V AC transformer or adapter on the terminal becomes a steady 5 V, with an LED that says it is on. Only the low voltage side comes onto the board, never mains.": "Klemense bağlanan 9 V AC trafo ya da adaptör sabit 5 V'a dönüşür, bir LED açık olduğunu gösterir. Karta yalnızca düşük gerilim tarafı gelir, asla şebeke gerilimi değil.",
    "NPN, 30 V, 100 mA, low noise":
        "NPN, 30 V, 100 mA, düşük gürültülü",
    "PNP, 60 V, 600 mA, switching (plastic TO-92, sold as PN2907A or MPS2907A)":
        "PNP, 60 V, 600 mA, anahtarlama (plastik TO-92, PN2907A ya da MPS2907A adıyla satılır)",
    "The P2N2907A and the metal-can (TO-18) 2N2907 are pinned differently. Check the legs against the datasheet of the part you have before soldering.":
        "P2N2907A'nın ve metal kılıflı (TO-18) 2N2907'nin bacak dizilişi farklıdır. 焊接前请对照您手上元件的数据手册核对其引脚。",
    "NPN, 25 V, 1.5 A, switching":
        "NPN, 25 V, 1,5 A, anahtarlama",
    "PNP, 25 V, 1.5 A, switching":
        "PNP, 25 V, 1,5 A, anahtarlama",
    "Sold by many makers, and some give only 500 mA. Check the legs against the datasheet of the part you have before soldering.":
        "Pek çok üretici satar; bazıları yalnızca 500 mA verir. 焊接前请对照您手上元件的数据手册核对其引脚。",
    "NPN, 50 V, 150 mA, general purpose":
        "NPN, 50 V, 150 mA, genel amaçlı",
    "PNP, 50 V, 150 mA, general purpose":
        "PNP, 50 V, 150 mA, genel amaçlı",
    "The middle leg is the collector, and some makers' have the base there. Check the legs against the datasheet of the part you have before soldering.":
        "Ortadaki bacak kolektördür; bazı üreticilerinkinde orada beyz vardır. 焊接前请对照您手上元件的数据手册核对其引脚。",
    "NPN, 160 V, 600 mA, high voltage":
        "NPN, 160 V, 600 mA, yüksek gerilim",
    "PNP, 150 V, 600 mA, high voltage":
        "PNP, 150 V, 600 mA, yüksek gerilim",
    "PNP power, 100 V, 3 A":
        "PNP güç, 100 V, 3 A",
    "PNP power, 100 V, 6 A":
        "PNP güç, 100 V, 6 A",
    "NPN, 80 V, 1.5 A, medium power":
        "NPN, 80 V, 1,5 A, orta güç",
    "PNP, 80 V, 1.5 A, medium power":
        "PNP, 80 V, 1,5 A, orta güç",
    "A metal back is the collector: whatever it is screwed to is joined to it. Check the legs against the datasheet of the part you have before soldering.":
        "Arkasındaki metal kolektördür: neye vidalanırsa ona bağlanmış olur. 焊接前请对照您手上元件的数据手册核对其引脚。",
    "Linear regulator, +8 V, 1.5 A":
        "Lineer regülatör, +8 V, 1,5 A",
    "Linear regulator, -12 V, 1.5 A":
        "Lineer regülatör, -12 V, 1,5 A",
    "Low-dropout regulator, +5 V, 1 A, from 6 V up":
        "Düşük gerilim düşümlü regülatör, +5 V, 1 A, 6 V'tan başlar",
    "The tab is ground. It needs 22 uF or more on its output to stay stable, close to the legs.":
        "Tırnak toprağa bağlıdır. Kararlı kalması için çıkışında, bacaklara yakın 22 µF ya da daha büyük bir kondansatör ister.",
    "Rectifier, 50 V, 1 A":
        "Doğrultucu, 50 V, 1 A",
    "Rectifier, 400 V, 1 A":
        "Doğrultucu, 400 V, 1 A",
    "Rectifier, 1000 V, 3 A":
        "Doğrultucu, 1000 V, 3 A",
    "Fast rectifier, 1000 V, 1 A":
        "Hızlı doğrultucu, 1000 V, 1 A",
    "Its leads are 1.3 mm thick and do not go through a 1 mm hole: drill two holes out.":
        "Bacakları 1,3 mm kalınlığındadır, 1 mm'lik delikten geçmez: iki deliği matkapla büyütün.",
    "Small-signal Schottky, 30 V, 200 mA":
        "Küçük sinyal Schottky diyodu, 30 V, 200 mA",
    "Zener, 5.1 V, 1 W":
        "Zener, 5,1 V, 1 W",
    "Optocoupler with the transistor's base brought out, CTR over 20 %, 5000 V isolation":
        "Transistörün beyzi dışarı çıkarılmış optokuplör, akım aktarım oranı %20'nin üzerinde, 5000 V yalıtım",
    "8-channel analogue multiplexer, 3 to 18 V: one common pin to any of eight":
        "8 kanallı analog çoklayıcı, 3-18 V: ortak bir bacak sekiz bacaktan herhangi birine bağlanır",
    "VEE (pin 7) goes to GND unless the signals swing below ground, and INH (pin 6) low turns the switch on. The channels are not in order round the package: A0 is pin 13.":
        "Sinyaller toprağın altına inmiyorsa VEE (7. pin) GND'ye gider; INH (6. pin) düşükken anahtar iletime geçer. Kanallar kılıfın çevresinde sırayla dizilmez: A0 13. pindir.",
    "Octal buffer, inputs down one side and outputs down the other":
        "Sekizli tampon, girişler bir yanda, çıkışlar öbür yanda",
    "It is on while both OE pins are low: tie them to ground for buffers that are always on. The 74HCT541 takes 3.3 V in and gives 5 V out.":
        "İki OE bacağı da düşükken açıktır: hep açık tamponlar için ikisini de toprağa bağlayın. 74HCT541, 3,3 V giriş alıp 5 V çıkış verir.",
    "JFET-input op-amp for a split supply":
        "JFET girişli op-amp, çift besleme için",
    "Dual JFET-input op-amp for a split supply":
        "JFET girişli çift op-amp, çift besleme için",
    "Rectifier, 1000 V, 1 A": "Doğrultucu, 1000 V, 1 A",
    "Zener, 3.3 V, 0.5 W": "Zener, 3,3 V, 0,5 W",
    "Zener, 5.1 V, 0.5 W": "Zener, 5,1 V, 0,5 W",
    "Zener, 12 V, 0.5 W (a MOSFET gate clamp)": "Zener, 12 V, 0,5 W (MOSFET geyt kırpıcısı)",
    "Zener, 15 V, 0.5 W (a MOSFET gate clamp)": "Zener, 15 V, 0,5 W (MOSFET geyt kırpıcısı)",
    "Polymer PTC (polyfuse), radial, leads 5 mm apart": (
        "Polimer PTC (polyfuse), radyal, bacaklar arası 5 mm"
    ),
    "Its size grows with its hold current: if yours is larger than 8 mm, describe it "
    "as a disc capacitor of its real size and mark it a fuse.": (
        "Boyu tutma akımıyla büyür: sizinki 8 mm'den büyükse gerçek boyunda bir disk "
        "kondansatör olarak tanımlayın ve sigorta olarak işaretleyin."
    ),
    "Temperature sensor, 10 mV per degree C": "Sıcaklık sensörü, derece başına 10 mV",
    "Temperature sensor, 750 mV at 25 degrees C and 10 mV for each degree, from 2.7 V": (
        "Sıcaklık sensörü, 25 derecede 750 mV ve her derece için 10 mV, 2,7 V'tan itibaren"
    ),
    "It reads 500 mV at 0 degrees C and rises 10 mV a degree, so subtract the 500 mV before "
    "dividing by 10. Its datasheet draws the legs from below, so from the left with the flat "
    "face towards you they are +VS, VOUT, GND. Check the legs against the datasheet of the "
    "part you have before soldering.": (
        "0 derecede 500 mV okur ve derece başına 10 mV yükselir; bu yüzden 10'a bölmeden "
        "önce 500 mV'u çıkarın. Veri sayfası bacakları alttan çizer; yani düz yüz size "
        "dönükken soldan +VS, VOUT, GND'dir. Lehimlemeden önce bacakları elinizdeki "
        "parçanın veri sayfasıyla karşılaştırın."
    ),
    "HC-SR501 PIR motion sensor": "HC-SR501 PIR hareket sensörü",
    "Passive infrared motion sensor: OUT goes to 3.3 V when something warm moves, for 5 s to "
    "5 minutes": (
        "Pasif kızılötesi hareket sensörü: sıcak bir şey kıpırdayınca OUT 5 saniye ile 5 dakika "
        "arası 3,3 V'a çıkar"
    ),
    "Feed it 5 to 20 V: below 5 V it does not work. Its two trimmers set how long OUT stays high "
    "and how far it sees, 3 to 7 m, and its jumper whether a new movement starts that time "
    "again (H) or not (L).": (
        "5 ile 20 V arasıyla besleyin: 5 V'un altında çalışmaz. İki trimpotu OUT'un ne kadar "
        "yüksek kalacağını ve ne kadar uzağı gördüğünü (3-7 m), jumper'ı ise yeni bir hareketin "
        "bu süreyi yeniden başlatıp (H) başlatmayacağını (L) ayarlar."
    ),
    "Reflective IR sensor: an IR LED and a phototransistor side by side, seeing 0.2 to "
    "15 mm, best at 2.5": (
        "Yansımalı kızılötesi sensör: yan yana bir IR LED ve bir fototransistör; 0,2 ile 15 "
        "mm arasını görür, en iyi 2,5 mm'de"
    ),
    "Its legs are 5.5 mm apart across and the holes 5.08: bend them in a little. Its "
    "two snap-in clips are for 2.5 mm holes, so cut them off or let it stand on them. "
    "The blue dome is the LED (A, K), which needs its series resistor; the black one is "
    "the phototransistor (C, E).": (
        "Bacakları enine 5,5 mm, delikler 5,08 mm arayla: bacakları biraz içe bükün. İki "
        "geçmeli tırnağı 2,5 mm'lik delikler içindir; kesin ya da parçayı üzerlerinde "
        "durdurun. Mavi kubbe LED'dir (A, K) ve seri direnç ister; siyah olan "
        "fototransistördür (C, E)."
    ),
    "Temperature sensor, 1-Wire, needs a 4.7k pull-up on DQ": (
        "Sıcaklık sensörü, 1-Wire, DQ hattında 4,7k pull-up ister"
    ),
    "Hall-effect switch: its open-collector output pulls low when a magnet comes close": (
        "Hall etkili anahtar: açık kollektörlü çıkışı bir mıknatıs yaklaşınca düşük seviyeye "
        "çeker"
    ),
    "Its output only pulls low: give OUT a pull-up resistor to VCC. Only one pole of a magnet "
    "switches it: if nothing happens, turn the magnet round. Check the legs against the "
    "datasheet of the part you have before soldering.": (
        "Çıkışı yalnızca düşük seviyeye çeker: OUT ile VCC arasına bir pull-up direnci koyun. "
        "Onu mıknatısın yalnızca bir kutbu tetikler: hiçbir şey olmazsa mıknatısı çevirin. "
        "Lehimlemeden önce bacakları elinizdeki parçanın datasheet'iyle karşılaştırın."
    ),
    "Linear Hall-effect sensor: about 2.5 V with no field, about 1.8 mV per gauss at 5 V": (
        "Doğrusal Hall etkili sensör: alan yokken yaklaşık 2,5 V, 5 V'ta gauss başına yaklaşık "
        "1,8 mV"
    ),
    "Timer": "Zamanlayıcı",
    "Switches": "Anahtarlar",
    # Catalog names that describe the part; a part NUMBER has no entry and stays as printed.
    "Tactile switch 6x6 mm": "Tact buton 6×6 mm",
    "Tactile switch 12x12 mm": "Tact buton 12×12 mm",
    "PTC resettable fuse": "PTC kendini sıfırlayan sigorta",
    "Pololu A4988 carrier": "Pololu A4988 taşıyıcı kartı",
    "Pololu DRV8825 carrier": "Pololu DRV8825 taşıyıcı kartı",
    "DFPlayer Mini MP3 player": "DFPlayer Mini MP3 çalar",
    "MP3 and WAV player from a micro SD card, 16 pins, rows 17.78 mm apart: serial "
    "control, a 3 W speaker output and a line output": (
        "Mikro SD karttan MP3 ve WAV çalar, 16 pin, sıralar 17,78 mm arayla: seri "
        "kontrol, 3 W'lık hoparlör çıkışı ve hat çıkışı"
    ),
    "VCC takes 3.2 to 5 V. RX and TX are 3.3 V logic at 9600 baud: from a 5 V "
    "board's TX, put a 1k resistor in series with RX. SPK1 and SPK2 are the two "
    "ends of a bridge-tied amplifier for a 4 or 8 ohm speaker under 3 W: join "
    "neither to ground, and the speaker has no polarity. DAC_R and DAC_L are the "
    "line output for an external amplifier or headphones, not for a speaker. BUSY "
    "is low while a track plays and high when idle. IO1 and IO2 play the previous "
    "and next track when pulled to ground through a button, and ADKEY1 and ADKEY2 "
    "do the same through a resistor ladder; the module has two GND pins and uses "
    "either. DFRobot's board drawing v1.1 prints pin 12 as IO3 and pin 16 as GPIOA1"
    " where the datasheet has ADKEY1 and BUSY, and the datasheet's own picture "
    "swaps SPK1 with SPK2 and the ADKEYs and the USB pair against its table: the "
    "names here follow the table. A serial player needs only VCC, GND, RX, TX and "
    "the speaker. The micro SD socket is the tallest part and the maker gives no "
    "height: it is taken as 2 mm. The height of what is on the board is an "
    "estimate, and so is its colour; the pins, the rows and the board outline are "
    "measured.": (
        "VCC 3,2 ile 5 V alır. RX ve TX 9600 baud'da 3,3 V mantıktır: 5 V'luk bir "
        "kartın TX'inden RX'e 1k'lık bir direnç seri koyun. SPK1 ve SPK2, 3 W altı 4 "
        "ya da 8 ohm'luk bir hoparlör için köprü bağlı yükselticinin iki ucudur: "
        "ikisini de toprağa bağlamayın, hoparlörün kutbu yoktur. DAC_R ve DAC_L "
        "harici bir yükseltici ya da kulaklık için hat çıkışıdır, hoparlör için "
        "değil. BUSY parça çalarken düşük, boştayken yüksektir. IO1 ve IO2 bir buton "
        "üzerinden toprağa çekilince önceki ve sonraki parçayı çalar, ADKEY1 ve "
        "ADKEY2 aynısını direnç merdiveniyle yapar; modülde iki GND pini vardır ve "
        "ikisi de kullanılabilir. DFRobot'un v1.1 kart çizimi 12. pini IO3, 16. pini "
        "GPIOA1 yazar; datasheet'te bunlar ADKEY1 ve BUSY'dir, datasheet'in kendi "
        "resmi de SPK1 ile SPK2'yi, ADKEY'leri ve USB çiftini tablosuna göre ters "
        "yazar: buradaki adlar tabloyu izler. Seri bir çalar için yalnızca VCC, GND, "
        "RX, TX ve hoparlör gerekir. Mikro SD yuvası en yüksek parçadır ve yapımcı "
        "bir yükseklik vermez: 2 mm alındı. Kartın üzerindekilerin yüksekliği bir "
        "tahmindir, rengi de öyle; pinler, sıralar ve kart ana hattı ölçülmüştür."
    ),
    "Power in": "Güç girişi",
    "Connectors": "Konnektörler",
    "Sound": "Ses",
    "Trimmers and inductors": "Trimpotlar ve bobinler",
    "Bourns 3296W trimmer": "Bourns 3296W trimpot",
    "LED 5 mm, infrared (940 nm)": "LED 5 mm, kızılötesi (940 nm)",
    "The LED of a remote control: its light is not seen; legs 2.54 mm apart": "Uzaktan kumandaların LED'i: ışığı görünmez; bacaklar 2.54 mm arayla",
    "The longer leg is the anode. It drops about 1.3 V, so from 5 V a 220 ohm resistor gives it 17 mA. A phone's camera shows it lit; an eye does not.": "Uzun bacak anottur. Üzerinde yaklaşık 1,3 V düşer; 5 V'tan 220 ohm'luk bir direnç 17 mA verir. Yandığını telefon kamerası gösterir, göz görmez.",
    "Push button, panel mount": "Basmalı buton, panele takılan",
    "A round push button in the panel on its two wires: they are joined while it is held down": "Panelde duran, iki teliyle bağlanan yuvarlak buton: basılı tutulduğu sürece iki teli birleşir",
    "Some of these are closed until they are pressed, and look the same: measure yours before you wire it. Either wire goes to either side.": "Bazıları basılana kadar kapalıdır ve dışarıdan aynı görünür: bağlamadan önce sizinkini ölçün. Hangi telin hangi tarafa gittiği fark etmez.",
    "Limit switch, lever type, on three wires": "Kollu limit anahtarı, üç telli",
    "A microswitch a moving thing runs into: its lever moves COM from NC to NO": "Hareket eden bir şeyin çarptığı mikro anahtar: kolu COM'u NC'den NO'ya geçirir",
    "Its three terminals are marked on the case. COM and NC are joined until something pushes the lever, COM and NO while it does; leave the one you do not need.": "Üç ucu gövdesinde yazar. Kola basılana kadar COM ile NC, basılıyken COM ile NO birleşiktir; gerekmeyen ucu boş bırakın.",
    "Magnetic door contact, on two wires": "Manyetik kapı kontağı, iki telli",
    "A reed switch on the frame and a magnet on the door: its two wires are joined while the door is shut": "Kasada bir reed anahtar, kapıda bir mıknatıs: kapı kapalıyken iki teli birleşiktir",
    "It is sold in two kinds that look the same, one closed and one open while the magnet is near, and sellers mix their names up: hold the magnet to yours and measure it. It carries a signal, not a lamp or a lock.": "Aynı görünen iki türü satılır, mıknatıs yakınken biri kapalı biri açıktır ve satıcılar adlarını karıştırır: mıknatısı sizinkine tutup ölçün. Sinyal taşır; lamba ya da kilit beslemez.",
    "Solenoid door lock, 12 V, on two wires": "Solenoid kapı kilidi, 12 V, iki telli",
    "Its bolt goes in while it has 12 V, and is out the rest of the time; made for 1 to 10 seconds at a time": "12 V verilince dili içeri çekilir, geri kalan zamanda dışarıdadır; bir seferde 1 ile 10 saniye arası çalışmak için yapılmıştır",
    "Solenoid water valve, 12 V, on two wires": "Solenoid su vanası, 12 V, iki telli",
    "Shut until it has 12 V; for water only, which goes through it one way and has to push at 0.02 MPa": "12 V verilene kadar kapalıdır; yalnızca su içindir, su tek yönde geçer ve en az 0,02 MPa basınç ister",
    "It takes 650 mA at 12 V, so not from a pin and not from a 9 V battery: put a MOSFET between them, and a diode across it with its banded end on the 12 V side. Do not leave it on: it is made for 10 seconds at most.": "12 V'ta 650 mA çeker; bu yüzden ne bir pinden ne de 9 V pilden beslenir: araya bir MOSFET, iki ucuna da çizgili ucu 12 V tarafına gelecek bir diyot koyun. Açık bırakmayın: en fazla 10 saniye çalışmak için yapılmıştır.",
    "It takes 320 mA at 12 V, so not from a pin: put a MOSFET between them, and a diode across it with its banded end on the 12 V side. It needs some pressure to open: water from a tank a metre up does not have it.": "12 V'ta 320 mA çeker, bu yüzden pinden beslenmez: araya bir MOSFET, iki ucuna da çizgili ucu 12 V tarafına gelecek bir diyot koyun. Açılmak için biraz basınç ister: bir metre yukarıdaki depodan gelen suda bu basınç yoktur.",
    "Float switch for a tank, on two wires": "Depo için şamandıra anahtarı, iki telli",
    "A float on a stem in the tank: its two wires are joined once the water lifts it": "Depodaki bir çubuğun üstünde yüzen şamandıra: su onu kaldırınca iki teli birleşir",
    "Turn the float over on its stem and it opens where it closed before, so lift it by hand and measure it first. It carries a signal: a pump needs a transistor or a relay.": "Şamandıra çubuğa ters takılırsa kapandığı yerde açılır; önce elle kaldırıp ölçün. Sinyal taşır: pompa için transistör ya da röle gerekir.",
    "13 V ends it, and an unloaded 9 V adapter may give more. BOOST on V+ moves its whistle above what you hear. 10 uF from CAP+ to CAP-, and 10 uF from VOUT to GND with its plus on GND. A MAX1044 takes 10 V at most.": "13 V onu bozar; yüksüz bir 9 V adaptör bundan fazlasını verebilir. BOOST V+'ya bağlanırsa ötmesi kulağın duyduğunun üstüne çıkar. CAP+ ile CAP- arasına 10 uF, VOUT ile GND arasına artısı GND'de olacak biçimde 10 uF koyun. MAX1044 en çok 10 V alır.",
    "A guitar pedal's stomp switch: each press moves its three middle lugs over, all together": "Gitar pedalının ayak anahtarı: her basışta ortadaki üç ucu birlikte öbür yana geçirir",
    "A guitar's or a pedal's jack on the case: T is the signal and S the ground": "Gitarın ya da pedalın kutusundaki jak: T sinyal, S topraktır",
    "A low joins ACOM to AX and a high joins it to AY; B and C do the same with theirs. INH (pin 6) goes to GND, and VEE (pin 7) too unless the signals swing below ground.": "A düşükken ACOM AX'e, yüksekken AY'ye bağlanır; B ve C de kendi uçlarında aynısını yapar. INH (6. bacak) GND'ye gider; sinyaller toprağın altına inmiyorsa VEE (7. bacak) de.",
    "A miniature toggle with two poles: the lever moves both middle lugs over together": "İki kutuplu küçük kollu anahtar: kol, ortadaki iki ucu birlikte öbür yana geçirir",
    "A pedal's 9 V: its centre pin is the minus and its sleeve the plus": "Pedalın 9 V girişi: ortadaki pimi eksi, dışı artıdır",
    "A pedal's input takes this one: the battery's minus goes to R, and the mono plug joins it to S, which is ground. Take the plug out and the battery rests.": "Pedalın girişine bu takılır: pilin eksisi R'ye gider, mono fiş onu toprak olan S'ye bağlar. Fişi çekince pil dinlenir.",
    "A phone's or a player's size: tip left, ring right, sleeve ground": "Telefon ve müzik çalar boyu: uç sol, halka sağ, gövde toprak",
    "Audio jack 3.5 mm, stereo, panel mount": "Ses jakı 3,5 mm, stereo, panele takılan",
    "Audio jack 6.35 mm, mono, panel mount": "Ses jakı 6,35 mm, mono, panele takılan",
    "Audio jack 6.35 mm, stereo, panel mount": "Ses jakı 6,35 mm, stereo, panele takılan",
    "DC barrel jack for a guitar pedal, centre negative": "Gitar pedalı için DC jak, ortası eksi",
    "Echo and delay for audio, 30 to 340 ms, set by one resistor; 5 V only": "Ses için yankı ve gecikme, 30 ila 340 ms, tek dirençle ayarlanır; yalnızca 5 V",
    "Footswitch 3PDT, latching": "Ayak anahtarı 3PDT, kalıcı",
    "Germanium transistors are no longer made, and are sold used and unlike one another. Silicon ones work in their place with other resistors, and sound harder.": "Germanyum transistörler artık üretilmiyor; kullanılmış ve birbirinden farklı olarak satılıyor. Silisyum olanlar başka dirençlerle onların yerinde çalışır, sesi daha serttir.",
    "It takes 4.5 to 5.5 V, so a pedal's 9 V goes through a 78L05 first. The resistor from VCO to ground sets the delay. AGND and DGND meet at one point.": "4,5 ila 5,5 V alır; bu yüzden pedalın 9 V'u önce bir 78L05'ten geçer. Gecikmeyi VCO'dan toprağa giden direnç belirler. AGND ile DGND tek noktada birleşir.",
    "Its first and sixth pins are not the 7660's: one wired for a TC1044S needs pin 1 and pin 6 left open for this. VOUT must never go above ground at the start: its datasheet puts a transistor there where the load is on the plus supply as well.": "1. ve 6. bacakları 7660'ınkilerle aynı değildir: TC1044S için bağlanmış bir yere bunu takarken 1. ve 6. bacağı boş bırakın. VOUT açılışta toprağın üstüne çıkmamalı: yük artı beslemeye de bağlıysa belgesi oraya bir transistör koyar.",
    "Its kind of delay chip is no longer made and is often sold as a copy. This one delays too, with a circuit of its own: draw that and not the old one's.": "Bu tür gecikme çipleri artık üretilmiyor, çoğu kez kopyası satılıyor. Bu da geciktirir, ama devresi başkadır: eskisininkini değil, onunkini çizin.",
    "Look at the drawing on the adapter first: most that are not made for pedals have the plus in the centre. On a metal case take a jack with an insulated thread, or its sleeve puts 9 V on the case.": "Önce adaptörün üstündeki çizime bakın: pedal için yapılmamış olanların çoğunda artı ortadadır. Metal kutuda dişi yalıtılmış bir jak kullanın, yoksa dışı kutuya 9 V verir.",
    "Make it yourself: an LED and a photoresistor face to face in a piece of black tubing are one.": "Kendiniz yapın: siyah bir makaronun içinde yüz yüze duran bir LED ile bir fotodirenç aynı şeydir.",
    "Makes -9 V or 18 V from a pedal's 9 V with two capacitors, 20 mA, 12 V at most": "Pedalın 9 V'undan iki kondansatörle -9 V ya da 18 V üretir, 20 mA, en çok 12 V",
    "Makes a negative voltage or twice the supply with two capacitors, 100 mA, 3.5 to 15 V": "İki kondansatörle eksi gerilim ya da beslemenin iki katını üretir, 100 mA, 3,5 ila 15 V",
    "Measure which lug is which with a cable in it: makers order them differently, and one more lug or two are switches that open as the plug goes in.": "Hangi ucun hangisi olduğunu, içinde kablo varken ölçün: sırası üreticiye göre değişir; fazladan bir iki uç varsa fiş girince açılan anahtarlardır.",
    "N-channel JFET switch, 35 V, off at -0.5 to -3 V, 100 ohms at most when on": "N kanal JFET anahtar, 35 V, -0,5 ila -3 V'ta kapanır, açıkken en çok 100 ohm",
    "N-channel JFET, 25 V, off at -0.5 to -6 V, 1 to 5 mA with its gate at its source": "N kanal JFET, 25 V, -0,5 ila -6 V'ta kapanır, G S'ye bağlıyken 1 ila 5 mA",
    "N-channel JFET, 25 V, off at -8 V at most, 2 to 20 mA with its gate at its source": "N kanal JFET, 25 V, en geç -8 V'ta kapanır, G S'ye bağlıyken 2 ila 20 mA",
    "N-channel JFET, 40 V, off at -0.3 to -1.5 V, 0.2 to 1 mA with its gate at its source": "N kanal JFET, 40 V, -0,3 ila -1,5 V'ta kapanır, G S'ye bağlıyken 0,2 ila 1 mA",
    "NPN, 25 V, 50 mA, low noise, gain of 400 or more": "NPN, 25 V, 50 mA, düşük gürültülü, kazancı 400 ve üstü",
    "S is the lug that touches the thread, so it joins a metal case to ground: measure which one is which with a cable in it.": "S, dişe değen uçtur; bu yüzden metal kutuyu toprağa bağlar. Hangisinin hangisi olduğunu içinde kablo varken ölçün.",
    "The gate is the third leg. The first two are D and S from one maker and S and D from another, and work either way round. Two of the same name are not alike: put a trimmer in the drain resistor's place and set the drain to half the supply.": "G üçüncü bacaktır. İlk ikisi bir üreticide D ve S, ötekinde S ve D'dir; iki türlü de çalışır. Aynı adlı iki JFET birbirine benzemez: D'nin direnci yerine bir trimpot koyun ve D'yi beslemenin yarısına ayarlayın.",
    "The lugs lie flat like lines on a page: with the flat sides level, 1 to 3 run up the left column. Turned a quarter, it joins the wrong ones, so measure it first. Solder quickly: the heat loosens the lugs inside.": "Uçlar yatık dururken bakın: 1, 2 ve 3 sol sütunda aşağıdan yukarı sıralanır. Çeyrek tur dönmüşse yanlış uçları birleştirir; önce ölçün. Çabuk lehimleyin: ısı uçları içeride gevşetir.",
    "Three analogue changeover switches, 3 to 18 V, each with a select pin of its own": "Üç analog değiştirme anahtarı, 3 ila 18 V, her birinin kendi seçme bacağı var",
    "Tip, ring and sleeve: for headphones, or to switch a pedal's battery on as it is plugged in": "Uç, halka ve gövde: kulaklık için ya da fiş takılınca pedalın pilini devreye almak için",
    "Toggle switch DPDT, panel mount": "Kollu anahtar DPDT, panele takılan",
    "Two transconductance amplifiers whose gain a current sets, each with a buffer": "Kazancını bir akımın belirlediği iki geçiş iletkenliği yükselteci, her birinin tamponu var",
    "V+ is pin 11 and V- is pin 6, not the corners. No more than 2 mA into BIAS1 or BIAS2: each has a resistor in series, always.": "V+ 11. bacak, V- 6. bacaktır; köşelerde değildir. BIAS1 ve BIAS2'ye 2 mA'den fazlası girmemeli: her birine mutlaka seri bir direnç koyun.",
    "Which end is joined with the lever up depends on how it stands in the panel: measure it. One with a middle position joins nothing there.": "Kol yukarıdayken hangi ucun bağlı olduğu, panelde nasıl durduğuna bağlıdır: ölçün. Orta konumu olanlar o konumda hiçbir şeyi bağlamaz.",
    "N-channel JFET (names G, D, S)": "N kanallı JFET (adlar G, D, S)",
    "Toggle switch, panel mount": "Kollu anahtar, panele takılan",
    "A miniature toggle in the panel, one pole two positions, on its three wires: the lever joins the middle one to one end or the other": "Panelde duran, üç teliyle bağlanan küçük kollu anahtar, tek kutup iki konum: kol, ortadaki teli bir uca ya da öbürüne bağlar",
    "To switch a supply on and off, wire the middle terminal and one end, and leave the third. Which way is on depends on how it stands in the panel: measure it.": "Beslemeyi açıp kapatmak için orta ucu ve uçlardan birini bağlayın, üçüncüsünü boş bırakın. Hangi yönün açık olduğu, panelde nasıl durduğuna bağlıdır: ölçün.",
    "Potentiometer 16 mm, panel mount": "Potansiyometre 16 mm, panele takılan",
    "A panel pot off the board on its three wires: CCW end, wiper, CW end": (
        "Kartın dışında, üç teliyle bağlanan bir panel potansiyometresi: CCW ucu, orta uç, CW "
        "ucu"
    ),
    "Seen from the shaft with its tags at the bottom, they are CCW, W and CW from the left. If "
    "it turns the wrong way, swap the CCW and CW wires, not the wiper. Put its value, printed "
    "as B10K or A10K, in the value: B is linear, A is the log taper a volume control wants.": (
        "Milden bakıldığında, uçları aşağıdayken soldan CCW, W ve CW'dir. Ters yöne dönüyorsa "
        "orta ucu değil, CCW ile CW tellerini değiştirin. Üzerinde B10K ya da A10K diye yazan "
        "değerini değer alanına girin: B doğrusal, A ise ses kontrolünün istediği logaritmik "
        "eğridir."
    ),
    "Multi-turn trimmer potentiometer, 25 turns, adjusted from the top": (
        "Çok turlu trimpot, 25 tur, üstten ayarlanır"
    ),
    "Its resistance is printed on it in three digits: 103 is 10 kohm, 502 is 5 kohm. Put "
    "that in the value.": (
        "Direnci üzerinde üç rakamla yazar: 103, 10 kohm; 502, 5 kohm demektir. Bunu "
        "değere yazın."
    ),
    "Bourns 78F101J axial inductor": "Bourns 78F101J eksenel bobin",
    "100 uH RF choke, 165 mA, laid flat like a resistor": (
        "100 µH RF şok bobini, 165 mA, direnç gibi yatırılır"
    ),
    "A larger inductance in this series is a larger body: measure yours.": (
        "Bu serinin daha büyük endüktanslısı daha büyük gövdelidir: sizinkini ölçün."
    ),
    "GL5528 photoresistor (LDR)": "GL5528 fotodirenç (LDR)",
    "Light-dependent resistor: 10 to 20 kohm at 10 lux, 1 Mohm in the dark": (
        "Işığa bağımlı direnç: 10 lüks ışıkta 10 ile 20 kohm, karanlıkta 1 Mohm"
    ),
    "Its legs are 3 mm apart: bend each a quarter of a millimetre in to the holes drawn. "
    "Either way round works.": (
        "Bacakları 3 mm arayla durur: çizilen deliklere girmesi için her birini çeyrek "
        "milimetre içe bükün. İki yönde de takılabilir."
    ),
    "NTC thermistor (MF52 bead)": "NTC termistör (MF52 damla)",
    "Epoxy-bead thermistor, 10,000 ohm at 25 degrees C, its resistance falling as it warms": (
        "Epoksi damlalı termistör, 25 derecede 10.000 ohm; ısındıkça direnci düşer"
    ),
    "Its wires are 2.5 mm apart and the holes 2.54, inside the drawing's +-0.5. The "
    "resistance and the B value are in its part number, not on the bead: measure it, about "
    "10 kohm at 25 degrees C. How high the bead stands is yours to choose and it is drawn "
    "at the longest the datasheet allows, 9.5 mm; leave less wire above the board and it "
    "stands lower.": (
        "Telleri 2,5 mm arayla durur, delikler 2,54 mm: çizimin ±0,5 payının içinde. Direnci "
        "ve B değeri damlanın üstünde değil, parça numarasında yazar: ölçün, 25 derecede "
        "yaklaşık 10 kohm olmalı. Damlanın ne kadar yüksekte duracağı sizin elinizde; çizim "
        "veri sayfasının izin verdiği en uzun boya, 9,5 mm'ye göre yapılmıştır; kartın "
        "üstünde daha az tel bırakırsanız daha alçakta durur."
    ),
    "ULN2003 stepper driver board (on a header)": "ULN2003 step motor sürücü kartı (header üzerinde)",
    "Driver board for a 28BYJ-48 stepper. Its cable plugs into this 6-pin header: IN1 IN2 IN3 "
    "IN4 - + from pin 1": (
        "28BYJ-48 step motoru için sürücü kartı. Kablosu bu 6 pinli header'a takılır: 1. "
        "pinden IN1 IN2 IN3 IN4 - +"
    ),
    "The four inputs are lettered A to D on the board and IN1 to IN4 under its header; the "
    "supply is a separate pair of pins, 5 to 12 V, so give a 5 V 28BYJ-48 5 V and join the "
    "supply's - to your logic ground. The motor plugs into the board's own white socket, not "
    "into this header. Match each lead to the name printed beside the module's pins, not to "
    "its place: sellers' boards are not all wired in the same order.": (
        "Dört giriş kartın üzerinde A'dan D'ye, header'ın altında IN1'den IN4'e diye yazılıdır; "
        "besleme ayrı bir pin çiftidir, 5 ile 12 V: 5 V'luk bir 28BYJ-48'e 5 V verin ve "
        "beslemenin - ucunu mantık topraklamanıza bağlayın. Motor bu header'a değil, kartın "
        "kendi beyaz soketine takılır. Her kabloyu yerine göre değil, modülün pinlerinin yanında "
        "yazan ada göre bağlayın: satıcıların kartları aynı sırayla bağlanmamıştır."
    ),
    "SW-520D tilt switch": "SW-520D eğim anahtarı",
    "Ball tilt switch, 12 V contacts: closed while within about 45 degrees of upright with "
    "its leads down, open past that": (
        "Bilyeli eğim anahtarı, 12 V kontaklı: bacakları aşağıdayken dikten yaklaşık 45 "
        "dereceye kadar kapalı, ötesinde açık"
    ),
    "Its leads are 2.4 mm apart and the holes 2.54, so each ends up 0.07 mm off its hole, "
    "well inside the 0.2 mm a 0.6 mm lead has to spare in a 1 mm hole: it goes in as it is. "
    "Sellers disagree on which way up it conducts, so tilt yours over a multimeter before "
    "you solder it.": (
        "Bacakları 2,4 mm arayla durur, delikler 2,54 mm: her biri deliğinin merkezinden 0,07 "
        "mm kayar; bu, 1 mm'lik bir delikte 0,6 mm'lik bir bacağın payı olan 0,2 mm'nin çok "
        "içindedir, yani olduğu gibi girer. Satıcılar hangi yönde ilettiği konusunda hemfikir "
        "değildir: lehimlemeden önce sizinkini multimetreyle eğerek deneyin."
    ),
    "RV09 potentiometer, 9 mm": "RV09 potansiyometre, 9 mm",
    "Potentiometer with a 6 mm shaft standing 20 mm above the board: end, wiper, end, in a "
    "row of three pins": (
        "Mili karttan 20 mm yukarıda duran, 6 mm milli potansiyometre: uç, orta uç, uç; "
        "üç pinlik bir sırada"
    ),
    "Snip the two lugs off flush with the frame before you solder it. They are 3.8 mm long "
    "against the pins' 3.2, so left on they hold the frame 0.6 mm clear of the board and the "
    "pins stop short of the holes. The pins' 2.5 mm pitch against the board's 2.54 puts the "
    "end pins 0.04 mm off their holes, inside what a 1 mm hole has to spare. Its value is "
    "printed on it as B10K or A10K: B is linear, A the log taper of a volume control.": (
        "Lehimlemeden önce iki tırnağı gövdeyle aynı hizada kesin. Tırnaklar pinlerin 3,2 "
        "mm'sine karşılık 3,8 mm uzundur; bırakırsanız gövdeyi karttan 0,6 mm yukarıda "
        "tutar ve pinler deliklere ulaşmaz. Pinlerin 2,5 mm aralığı kartın 2,54 mm'sine "
        "karşı uçtaki pinleri deliklerinden 0,04 mm kaydırır; bu, 1 mm'lik bir deliğin payı "
        "içindedir. Değeri üzerinde B10K ya da A10K diye yazar: B doğrusaldır, A ses "
        "kontrolünün istediği logaritmik eğridir."
    ),
    "EC11 rotary encoder": "EC11 döner kodlayıcı",
    "Two-phase rotary encoder, shaft 20 mm above its frame: A and B pulse against the common "
    "C as it turns": (
        "İki fazlı döner kodlayıcı, mili gövdesinin 20 mm üstünde: dönerken A ve B, ortak C'ye "
        "karşı darbe verir"
    ),
    "Snip off the two pegs and the switch's D and E flush with the frame. D and E sit 14.5 mm "
    "from the three pins, 0.74 mm off a row of holes, and the pegs are as long as the pins "
    "(3.5 mm), so left on they would stand the frame on the board and keep the pins out of "
    "the holes. If you want the push switch, solder wires to the stubs of D and E by hand; "
    "the KY-040 is the encoder with a switch ready to plug in. A and B are 0.04 mm off their "
    "holes for the 2.5 mm against 2.54 pitch, inside what a 1 mm hole has to spare.": (
        "İki tırnağı ve butonun D ile E uçlarını gövdeyle aynı hizada kesin. D ve E üç "
        "pinden 14,5 mm uzaktadır, bir delik sırasından 0,74 mm kaçıktır; tırnaklar da "
        "pinler kadar (3,5 mm) uzundur, bırakırsanız gövdeyi kartın üstüne oturtur ve "
        "pinleri deliklerin dışında tutar. Basmalı butonu isterseniz D ve E'nin kalan "
        "uçlarına tel lehimleyin; hazır takılan düğmeli kodlayıcı KY-040'tır. A ve B, 2,5 mm "
        "aralığın kartın 2,54 mm'sine karşı yüzünden deliklerinden 0,04 mm kayar; bu, 1 mm'lik "
        "bir deliğin payı içindedir."
    ),
    "Passive buzzer 12 mm": "Pasif buzzer 12 mm",
    "Sounds only when driven with a tone, 12 mm across, legs 7.6 mm apart": (
        "Yalnızca bir tonla sürülünce öter, 12 mm çapında, bacaklar arası 7,6 mm"
    ),
    "A PASSIVE buzzer is silent on DC: drive it with a square wave from a pin (tone() on "
    "an Arduino). Its board shows underneath, which is how to tell it from an active one.": (
        "PASİF buzzer DC'de ses çıkarmaz: bir pinden kare dalgayla sürün (Arduino'da "
        "tone()). Altında kartı görünür; aktif olandan böyle ayırt edilir."
    ),
    "4x4 membrane keypad (on a header)": "4x4 membran tuş takımı (header üzerinde)",
    "Sixteen keys in four rows and four columns. Its cable plugs into this 8-pin header: "
    "C4 C3 C2 C1 R4 R3 R2 R1 from pin 1": (
        "Dört satır ve dört sütunda on altı tuş. Kablosu bu 8 pinli header'a takılır: "
        "1. pinden C4 C3 C2 C1 R4 R3 R2 R1"
    ),
    "Seen from the front its leftmost lead is R1 and its rightmost C4. Other makers' keypads "
    "are usually wired the same: test one key with a meter before trusting a clone.": (
        "Önden bakınca en soldaki ucu R1, en sağdaki C4'tür. Başka üreticilerin tuş "
        "takımları da çoğu zaman aynı bağlanır: bir kopyaya güvenmeden önce bir tuşu "
        "multimetreyle deneyin."
    ),
    "The standard indicator LED, any colour; legs 2.54 mm apart": (
        "Standart gösterge LED'i, her renk; bacaklar 2.54 mm arayla"
    ),
    "The small indicator LED, any colour; legs 2.54 mm apart": (
        "Küçük gösterge LED'i, her renk; bacaklar 2.54 mm arayla"
    ),
    "The longer leg is the anode; the flat on the rim is on the cathode's side. It needs a "
    "resistor in series: about 330 ohm from 5 V.": (
        "Uzun bacak anottur; kenardaki düz taraf katot tarafıdır. Seri bir direnç ister: "
        "5 V beslemede yaklaşık 330 ohm."
    ),
    "RGB LED 5 mm, common cathode (R K G B)": "RGB LED 5 mm, ortak katot (R K G B)",
    "RGB LED 5 mm, common anode (R A G B)": "RGB LED 5 mm, ortak anot (R A G B)",
    "RGB LED 5 mm, common cathode, Kingbright (R K B G)": (
        "RGB LED 5 mm, ortak katot, Kingbright (R K B G)"
    ),
    "RGB LED 5 mm, common anode, Kingbright (R A B G)": (
        "RGB LED 5 mm, ortak anot, Kingbright (R A B G)"
    ),
    "Red, green and blue in one lens, the three cathodes on the longest leg": (
        "Tek mercekte kırmızı, yeşil ve mavi; üç katot en uzun bacakta"
    ),
    "Red, green and blue in one lens, the three anodes on the longest leg": (
        "Tek mercekte kırmızı, yeşil ve mavi; üç anot en uzun bacakta"
    ),
    "Red, blue and green in one lens, the three cathodes on the longest leg": (
        "Tek mercekte kırmızı, mavi ve yeşil; üç katot en uzun bacakta"
    ),
    "Red, blue and green in one lens, the three anodes on the longest leg": (
        "Tek mercekte kırmızı, mavi ve yeşil; üç anot en uzun bacakta"
    ),
    "Makers do not agree where green and blue go, so before soldering touch a 3 V coin cell "
    "across the longest leg and each of the others (+ to the longest on a common anode, - "
    "on a common cathode) and see which colour lights. Each colour needs its own resistor. "
    "The legs leave the lens 1.27 mm apart: fan them out to the four holes.": (
        "Üreticiler yeşille mavinin yerinde anlaşmıyor; lehimlemeden önce 3 V'luk bir düğme "
        "pili en uzun bacakla diğerlerinin her biri arasına tutun (ortak anotta + en uzun "
        "bacağa, ortak katotta -) ve hangi rengin yandığına bakın. Her renk kendi direncini "
        "ister. Bacaklar mercekten 1.27 mm arayla çıkar: dört deliğe açarak yerleştirin."
    ),
    "SA56-11 7-segment digit (common anode)": "SA56-11 7 segmentli tek hane (ortak anot)",
    "SC56-11 7-segment digit (common cathode)": "SC56-11 7 segmentli tek hane (ortak katot)",
    "CA56-12 4-digit 7-segment (common anode)": (
        "CA56-12 4 haneli 7 segmentli gösterge (ortak anot)"
    ),
    "CC56-12 4-digit 7-segment (common cathode)": (
        "CC56-12 4 haneli 7 segmentli gösterge (ortak katot)"
    ),
    "One 0.56 inch digit, common anode, decimal point at the right": (
        "Tek 0.56 inç hane, ortak anot, ondalık nokta sağda"
    ),
    "One 0.56 inch digit, common cathode, decimal point at the right": (
        "Tek 0.56 inç hane, ortak katot, ondalık nokta sağda"
    ),
    "Four 0.56 inch digits, lit in turn: one common anode per digit": (
        "Dört 0.56 inç hane, sırayla yakılır: her hanenin kendi ortak anodu"
    ),
    "Four 0.56 inch digits, lit in turn: one common cathode per digit": (
        "Dört 0.56 inç hane, sırayla yakılır: her hanenin kendi ortak katodu"
    ),
    "Pin 1 is at the bottom left with the digit upright and its decimal point at the bottom "
    "right. Each segment needs its own resistor. Unbranded 0.56 inch digits are usually "
    "pinned the same, but not always: light one segment with a 3 V coin cell before "
    "soldering.": (
        "Hane dik dururken ve ondalık noktası sağ altta iken 1. pin sol alttadır. Her segment "
        "kendi direncini ister. Markasız 0.56 inç haneler çoğu zaman aynı bağlanır ama her "
        "zaman değil: lehimlemeden önce 3 V'luk bir düğme pille bir segmenti yakıp deneyin."
    ),
    "The digits share their segment pins, so they are lit one at a time, faster than the eye "
    "can follow: a resistor on each segment pin, and each digit's DIG pin switched in turn, "
    "through a transistor, since one digit carries all its segments' current. Unbranded "
    "four-digit displays are usually pinned the same, but not always: light one segment with "
    "a 3 V coin cell before soldering.": (
        "Haneler segment pinlerini paylaşır, bu yüzden gözün seçemeyeceği hızda tek tek "
        "yakılır: her segment pinine bir direnç, ve her hanenin DIG pini sırayla, bir "
        "transistör üzerinden anahtarlanır, çünkü bir hane bütün segmentlerinin akımını "
        "taşır. Markasız dört haneli göstergeler çoğu zaman aynı bağlanır ama her zaman "
        "değil: lehimlemeden önce 3 V'luk bir düğme pille bir segmenti yakıp deneyin."
    ),
    "IR receiver for 38 kHz remote controls, 2.5 to 5.5 V": (
        "38 kHz uzaktan kumandalar için IR alıcı, 2,5 ile 5,5 V arası"
    ),
    "The VS1838B in kits is usually pinned the same, OUT, GND, VCC from the left with the "
    "dome towards you, but not always: check yours.": (
        "Setlerdeki VS1838B'nin dizilişi de çoğu zaman aynıdır, kubbe size bakarken soldan "
        "OUT, GND, VCC; ama her zaman değil: sizinkini kontrol edin."
    ),
    "Accelerometer and gyroscope, three axes each, on I2C": (
        "İvmeölçer ve jiroskop, her biri üç eksenli, I2C üzerinden"
    ),
    "VCC takes 3.3 to 5 V: the board has its own 3.3 V regulator. XDA and XCL are for a "
    "second sensor and can stay open. Sellers give the board as 20 to 21.2 by 15.5 to 16.4 "
    "mm: where the header sits on it and how tall its parts stand are estimates.": (
        "VCC 3.3 ile 5 V arası alır: kartın kendi 3.3 V regülatörü vardır. XDA ve XCL ikinci "
        "bir sensör içindir, boş kalabilir. Satıcılar kartı 20-21.2 x 15.5-16.4 mm verir: "
        "header'ın kart üzerindeki yeri ve parçaların yüksekliği tahmindir."
    ),
    "Quad 2-input NAND gate": "Dörtlü 2 girişli NAND kapısı",
    "Hex inverter": "Altılı evirici",
    "Quad 2-input AND gate": "Dörtlü 2 girişli AND kapısı",
    "Hex inverter with Schmitt-trigger inputs: debouncing, slow edges, oscillators": (
        "Schmitt tetikli girişli altılı evirici: buton sıçraması, yavaş kenarlar, osilatörler"
    ),
    "Quad 2-input OR gate": "Dörtlü 2 girişli OR kapısı",
    "Quad 2-input XOR gate": "Dörtlü 2 girişli XOR kapısı",
    "3-to-8 line decoder, the chosen output goes low": (
        "3'ten 8'e kod çözücü, seçilen çıkış lojik 0'a iner"
    ),
    "8-channel analogue multiplexer: one common pin to any of eight": (
        "8 kanallı analog çoklayıcı: bir ortak pin sekizinden birine"
    ),
    "Quad 2-input NAND gate, 3 to 18 V": "Dörtlü 2 girişli NAND kapısı, 3 ile 18 V arası",
    "Quad 2-input NAND with Schmitt-trigger inputs, 3 to 18 V": (
        "Schmitt tetikli girişli dörtlü 2 girişli NAND, 3 ile 18 V arası"
    ),
    "Dual D flip-flop with set and reset, 3 to 18 V": (
        "Set ve reset girişli ikili D flip-flop, 3 ile 18 V arası"
    ),
    "14-stage binary counter with its own oscillator, 3 to 18 V": (
        "Kendi osilatörü olan 14 kademeli ikili sayıcı, 3 ile 18 V arası"
    ),
    "Quad analogue switch, 3 to 18 V": "Dörtlü analog anahtar, 3 ile 18 V arası",
    "Dual low-noise op-amp for audio, for a split supply": (
        "Ses için düşük gürültülü ikili op-amp, simetrik besleme için"
    ),
    "The classic single op-amp, for a split supply": (
        "Klasik tekli op-amp, simetrik besleme için"
    ),
    "Quad comparator, open-collector outputs, single supply": (
        "Dörtlü karşılaştırıcı, açık kollektör çıkışlı, tek besleme"
    ),
    "Comparator with an open-collector output and its emitter on a pin": (
        "Açık kollektör çıkışlı, emiteri de bir pine çıkarılmış karşılaştırıcı"
    ),
    "Tie every unused input to the supply or to ground: a CMOS input left open picks up "
    "noise, draws current and switches at random.": (
        "Kullanılmayan her girişi beslemeye ya da toprağa bağlayın: boşta bırakılan bir CMOS "
        "girişi gürültü toplar, akım çeker ve rastgele konum değiştirir."
    ),
    "An output is chosen only while G1 is high and G2A and G2B are both low: tie them so, or "
    "every output stays high. The outputs are not in order round the package: Y0 is pin 15 "
    "and Y7 pin 7.": (
        "Bir çıkış yalnızca G1 lojik 1, G2A ile G2B ikisi de lojik 0 iken seçilir: onları "
        "böyle bağlayın, yoksa bütün çıkışlar 1'de kalır. Çıkışlar kılıfın çevresinde sırayla "
        "dizilmez: Y0 15. pin, Y7 7. pindir."
    ),
    "VEE (pin 7) goes to GND unless the signals swing below ground, and E (pin 6) low turns "
    "the switch on. The channels are not in order round the package: A0 is pin 13.": (
        "Sinyaller toprağın altına inmiyorsa VEE (7. pin) GND'ye gider; E (6. pin) lojik 0 "
        "iken seçilen kanal iletime geçer. Kanallar kılıfın çevresinde sırayla dizilmez: A0 "
        "13. pindir."
    ),
    "SET and RESET are active high: tie both low on a flip-flop that should clock. Wire "
    "Q-bar back to D and it divides its clock by two.": (
        "SET ve RESET lojik 1'de etkindir: saatle çalışması gereken flip-flopta ikisini de "
        "0'a bağlayın. Q-bar'ı D'ye geri bağlarsanız saatini ikiye böler."
    ),
    "An RC or a crystal on pins 9, 10 and 11 makes the clock (TI's figures 12 and 13). Q1 "
    "to Q3 and Q11 are not brought out: Q4 is the first output. RESET is active high: tie it "
    "low to count.": (
        "9, 10 ve 11. pinlere bağlanan bir RC ya da kristal saati üretir (TI'nin 12. ve 13. "
        "şekilleri). Q1-Q3 ve Q11 dışarı çıkarılmamıştır: ilk çıkış Q4'tür. RESET lojik 1'de "
        "etkindir: saymak için 0'a bağlayın."
    ),
    "A switch is on while its CTL pin is high. The signal has to stay between VSS and VDD.": (
        "Bir anahtar CTL pini lojik 1 iken iletimdedir. Sinyal VSS ile VDD arasında "
        "kalmalıdır."
    ),
    "Not a rail-to-rail part, and it wants about 10 V across it at least: on one 5 V supply "
    "the LM358 is the one to use.": (
        "Rail-to-rail değildir ve uçları arasında en az 10 V kadar ister: tek 5 V beslemede "
        "kullanılacak olan LM358'dir."
    ),
    "Pins 1 and 5 are for a 10k offset-trim pot and can stay open; pin 8 is not connected. "
    "It needs a split supply of about +-5 V or more.": (
        "1. ve 5. pinler 10k'lık ofset ayar trimpotu içindir, boş kalabilir; 8. pin bağlı "
        "değildir. Yaklaşık +-5 V ya da daha büyük simetrik besleme ister."
    ),
    "VCC is pin 3 and GND pin 12, and OUT1 is pin 2, not 1. The outputs only pull down: "
    "each one needs a pull-up resistor.": (
        "VCC 3. pin, GND 12. pindir; OUT1 de 1. değil 2. pindir. Çıkışlar yalnızca aşağı "
        "çeker: her biri bir pull-up direnci ister."
    ),
    "For a logic output put pin 1 (the emitter) on ground and a pull-up on pin 7 (the "
    "collector). V- is pin 4: on one supply, ground it too.": (
        "Lojik çıkış için 1. pini (emiter) toprağa, 7. pine (kollektör) bir pull-up koyun. "
        "V- 4. pindir: tek beslemede onu da toprağa bağlayın."
    ),
    "16x2 character LCD (HD44780)": "16x2 karakter LCD (HD44780)",
    "Two lines of 16 characters, 5 V, on a 16-pin header": (
        "16 karakterlik iki satır, 5 V, 16 pinli header üzerinde"
    ),
    "VO sets the contrast: a 10k pot across VDD and VSS with its wiper on VO. A and K are "
    "the backlight. A few modules put those two before pin 1: count from the pin marked 1. "
    "On an I2C backpack it is a different part.": (
        "Kontrastı VO ayarlar: VDD ile VSS arasına bir 10k pot, orta ucu VO'ya. A ve K arka "
        "ışıktır. Bazı modüller bu ikisini 1 numaralı pinden önceye koyar: 1 yazan pinden "
        "sayın. I2C sırt kartlı olanı başka bir parçadır."
    ),
    "Displays": "Ekranlar",
    "Ultrasonic distance sensor, 2 cm to 4 m, 5 V; stands on its edge": (
        "Ultrasonik mesafe sensörü, 2 cm ile 4 m arası, 5 V; kenarı üzerinde dik durur"
    ),
    "ECHO is a 5 V output: put a divider between it and a 3.3 V pin. The transducers "
    "stand 12 mm out in front of the board and its header behind it, as photographs of one "
    "show; how high the board stands on its pins is an estimate.": (
        "ECHO 5 V'luk bir çıkıştır: 3,3 V'luk bir pine bağlamadan önce araya bir bölücü "
        "koyun. Bir kartın fotoğraflarında görüldüğü gibi dönüştürücüler kartın 12 mm "
        "önünde, header'ı ise arkasında durur; kartın pinlerinin üzerinde ne kadar "
        "yüksekte durduğu tahmindir."
    ),
    "128 x 64 OLED on I2C, the larger one, pins printed VCC, GND, SCL, SDA":
        "I2C üzerinden 128 x 64 OLED ekran, büyük olanı; pinlerinde VCC, GND, SCL, SDA yazar",
    "128 x 64 OLED on I2C, the larger one, pins printed GND, VCC, SCL, SDA":
        "I2C üzerinden 128 x 64 OLED ekran, büyük olanı; pinlerinde GND, VCC, SCL, SDA yazar",
    "Read the four names printed on yours: this board is sold with VCC and GND either way "
    "round, and the wrong way round kills it. Choose the entry with your order. The chip is an "
    "SH1106 and no SSD1306: a program or a library for the other one shows a scrambled picture. "
    "How tall it stands in its socket is an estimate.": (
        "Sizinkinin üzerinde yazan dört adı okuyun: bu kart VCC ve GND iki sırayla da "
        "satılır ve ters bağlanırsa yanar. Sizinkiyle aynı sıradaki girişi seçin. Çipi SSD1306 değil "
        "SH1106'dır: öteki için yazılmış bir program ya da kütüphane bunda karışık bir görüntü verir. "
        "Soketinde ne kadar yükseldiği tahmindir."
    ),
    "128 x 64 OLED on I2C, pins printed GND, VCC, SCL, SDA": (
        "I2C ile bağlanan 128 × 64 OLED, pinlerinde GND, VCC, SCL, SDA yazar"
    ),
    "128 x 64 OLED on I2C, pins printed VCC, GND, SCL, SDA": (
        "I2C ile bağlanan 128 × 64 OLED, pinlerinde VCC, GND, SCL, SDA yazar"
    ),
    "Read the four names printed on yours: this board is sold with VCC and GND either way "
    "round, and the wrong way round kills it. Choose the entry with your order. The header "
    "is 1.45 mm in from the board's edge, measured on a photograph of one; how tall it "
    "stands in its socket is an estimate.": (
        "Sizinkinin üzerinde yazan dört adı okuyun: bu kart VCC ve GND iki sırayla da "
        "satılır ve ters bağlanırsa yanar. Sizinkiyle aynı sıradaki girişi seçin. Header "
        "kartın kenarından 1,45 mm içeridedir, bir kartın fotoğrafından ölçüldü; soketinde ne "
        "kadar yükseldiği tahmindir."
    ),
    "Pololu DRV8833 carrier": "Pololu DRV8833 taşıyıcı kartı",
    "Two DC motors or one stepper, 2.7 to 10.8 V, 1.2 A per channel (2 A peak), rows "
    "10.16 mm apart": (
        "İki DC motor ya da bir step motor, 2,7 ile 10,8 V arası, kanal başına 1,2 A (tepe "
        "2 A), sıralar arası 10,16 mm"
    ),
    "VMM is the motor supply after the board's reverse-protection MOSFET: an output, not a "
    "second input. AISEN and BISEN are joined to GND on the board until the traces are cut "
    "for sense resistors. The height of what is on the board is an estimate, and so is its "
    "colour; the pins, the rows and the board outline are measured.": (
        "VMM, kartın ters kutup koruma MOSFET'inden sonraki motor beslemesidir: ikinci bir "
        "giriş değil, bir çıkıştır. AISEN ve BISEN, akım algılama dirençleri için yollar "
        "kesilene kadar kart üzerinde GND'ye bağlıdır. Kartın üzerindekilerin yüksekliği "
        "ve rengi tahmindir; pinler, sıralar ve kart çevresi ölçülmüştür."
    ),
    "SparkFun TB6612FNG motor driver": "SparkFun TB6612FNG motor sürücüsü",
    "Two DC motors, 2.5 to 13.5 V, 1 A each (3.2 A peak), rows 15.24 mm apart": (
        "İki DC motor, 2,5 ile 13,5 V arası, motor başına 1 A (tepe 3,2 A), sıralar arası "
        "15,24 mm"
    ),
    "STBY is pulled low inside the chip: drive it high or neither motor turns. VCC is the "
    "logic's supply, 2.7 to 5.5 V; VM is the motors'. The height of what is on the board is "
    "an estimate, and so is its colour; the pins, the rows and the board outline are "
    "measured.": (
        "STBY entegrenin içinde aşağı çekilidir: yükseğe sürün, yoksa iki motor da dönmez. "
        "VCC lojiğin beslemesidir, 2,7 ile 5,5 V arası; VM motorlarınkidir. Kartın "
        "üzerindekilerin yüksekliği ve rengi tahmindir; pinler, sıralar ve kart çevresi "
        "ölçülmüştür."
    ),
    "nRF24L01+ module": "nRF24L01+ modülü",
    "2.4 GHz radio on SPI, 1.9 to 3.6 V, the board with its antenna printed on it": (
        "SPI ile bağlanan 2,4 GHz telsiz, 1,9 ile 3,6 V arası, anteni kartına basılı olan"
    ),
    "VCC is 3.3 V at most -- 5 V kills it -- though its inputs take 5 V logic. The version "
    "with an amplifier and an antenna socket has these pins on a longer board. Its crystal "
    "stands 3.6 mm, the tallest thing on it.": (
        "VCC en çok 3,3 V'tur -- 5 V onu yakar -- ama girişleri 5 V lojiği kaldırır. "
        "Yükselteçli ve anten soketli sürümünde aynı pinler daha uzun bir karttadır. "
        "Kristali 3,6 mm yükselir, üzerindeki en uzun parça odur."
    ),
    "ESP-01 (ESP8266 module)": "ESP-01 (ESP8266 modülü)",
    "ESP32 DevKit V1 (30-pin)": "ESP32 DevKit V1 (30 pinli)",
    "Adafruit INA219 (original, 4 holes)": "Adafruit INA219 (orijinal, 4 delikli)",
    "Wi-Fi on an ESP8266, 3.3 V: serial, two GPIOs, enable and reset on 8 pins": (
        "ESP8266 ile Wi-Fi, 3,3 V: 8 pinde seri port, iki GPIO, etkinleştirme ve reset"
    ),
    "3.3 V only. EN (CH_PD) must be high for it to run, and IO0 low as it starts puts it "
    "in download mode (Ai-Thinker's table 2.3). The ESP-01S is pinned the same, on another "
    "board: it is drawn as the block.": (
        "Yalnızca 3,3 V. Çalışması için EN (CH_PD) yüksekte olmalıdır; açılırken IO0 "
        "düşükteyse yükleme kipine geçer (Ai-Thinker'ın tablo 2.3'ü). ESP-01S'in dizilişi "
        "de aynıdır ama kartı başkadır: düz bir blok olarak çizilir."
    ),
    "LM2596 buck module": "LM2596 voltaj düşürücü modül",
    "Step-down converter on the LM2596: up to 40 V in, from 1.25 V out, set by its "
    "trimmer": (
        "LM2596'lı voltaj düşürücü: girişte en çok 40 V, çıkışta 1,25 V'tan başlayarak, "
        "trimpotuyla ayarlanır"
    ),
    "Its pads are 39.5 x 17.15 mm apart, not on the 2.54 mm grid: stand it on pins bent "
    "about 0.6 mm to the holes drawn, or wire it. Set the output with the trimmer before "
    "anything is connected to it; its input capacitor's rating, often 35 V, is its real "
    "limit.": (
        "Pedleri arası 39,5 × 17,15 mm'dir, 2,54 mm ızgarada değildir: çizilen deliklere "
        "yaklaşık 0,6 mm bükülen pinlerin üzerine oturtun ya da kabloyla bağlayın. Çıkışa "
        "bir şey bağlamadan önce gerilimi trimpotla ayarlayın; asıl sınırı giriş "
        "kondansatörünün değeridir, çoğu zaman 35 V."
    ),
    "Songle SRD-05VDC-SL-C relay": "Songle SRD-05VDC-SL-C röle",
    "Songle SRD-12VDC-SL-C relay": "Songle SRD-12VDC-SL-C röle",
    "SPDT relay, 12 V coil of 400 ohm, contacts 10 A at 125 V AC": (
        "SPDT röle, 400 ohm'luk 12 V bobin, kontaklar 125 V AC'de 10 A"
    ),
    "SPDT relay, 5 V coil of 70 ohm, contacts 10 A at 125 V AC": (
        "SPDT röle, 70 ohm'luk 5 V bobin, kontaklar 125 V AC'de 10 A"
    ),
    "Its legs are off the 2.54 mm grid and bend to the holes drawn: about 0.5 mm for COM, "
    "0.9 mm for a coil leg, 1.1 mm for a contact leg. With the coil off, NC reads shut to "
    "COM: check that with a meter before soldering.": (
        "Bacakları 2,54 mm ızgarada değildir, çizilen deliklere bükülür: COM yaklaşık "
        "0,5 mm, bir bobin bacağı 0,9 mm, bir kontak bacağı 1,1 mm. Bobin enerjisizken NC "
        "COM'a kısa devre okur: lehimlemeden önce bunu multimetreyle doğrulayın."
    ),
    "9 V battery clip": "9 V pil klipsi",
    "PP3 snap on two leads, for a 9 V battery": "İki kablolu PP3 başlığı, 9 V pil için",
    "Red is +. If both leads of yours are one colour, find + with a meter on the battery "
    "before soldering.": (
        "Kırmızı kablo +'dır. Sizinkinin iki kablosu da aynı renkteyse, lehimlemeden önce "
        "pil takılıyken +'yı multimetreyle bulun."
    ),
    "18650 battery holder": "18650 pil yuvası",
    "One lithium-ion cell, 3.7 V, on two leads": "Bir lityum iyon pil, 3,7 V, iki telli",
    "It gives 4.2 V when it is full and is empty at about 3 V. Use a cell with a protection circuit, or put one in its way: shorted, it gives enough to burn the wires. Charge it only with a charger for lithium cells.": "Doluyken 4,2 V verir, 3 V dolayında boşalmış sayılır. Koruma devreli bir pil kullanın ya da araya bir koruma devresi koyun: kısa devre olursa telleri yakacak kadar akım verir. Yalnızca lityum pil şarj aletiyle doldurun.",
    "LiPo battery, one cell": "LiPo pil, tek hücre",
    "A flat lithium-polymer cell, 3.7 V, on two leads": "Yassı bir lityum polimer hücre, 3,7 V, iki telli",
    "Check which lead is + with a meter: the plugs of different sellers are wired both ways round. Never bend, pierce or short it, and charge it only with a charger for lithium cells.": "Hangi telin + olduğunu ölçü aletiyle kontrol edin: satıcıların fişleri iki türlü de bağlanmış olabiliyor. Bükmeyin, delmeyin, kısa devre etmeyin ve yalnızca lityum pil şarj aletiyle doldurun.",
    "USB-C power socket, on two wires": "USB-C güç soketi, iki telli",
    "5 V from a USB-C charger or a computer, on the case or on a small board of its own": "USB-C şarj aletinden ya da bilgisayardan 5 V, kutunun üstünde ya da kendi küçük kartında",
    "Buy one with two 5.1k resistors on it, one for each CC pin. Without them a USB-C charger gives nothing, though an old USB-A cable does.": "Üstünde iki tane 5,1k direnç olanını alın, her CC pini için bir tane. Bunlar yoksa USB-C şarj aleti hiç vermez, eski bir USB-A kablosu ise verir.",
    "NEO-6M GPS module, GY-NEO6MV2 (on a header)": "NEO-6M GPS modülü, GY-NEO6MV2 (header üzerinde)",
    "GPS receiver on a serial port, 3.3 V logic, with its aerial beside it. Its cable plugs into this 4-pin header: VCC RX TX GND from pin 1": "Seri porttan konuşan GPS alıcısı, 3,3 V mantık, anteni yanında. Kablosu bu 4 pinli header'a takılır: 1. pinden başlayarak VCC RX TX GND",
    "TX goes to the controller's RX and RX to its TX. RX is 3.3 V logic: from a 5 V board's TX, bring it down through a divider of 1k and 2k, or leave it unwired, as most programs only listen. It needs open sky and some minutes for its first position. Match each lead to the name printed beside the module's pins, not to its place: sellers' boards are not all wired in the same order.": "TX denetleyicinin RX'ine, RX de TX'ine gider. RX 3,3 V mantıktır: 5 V'luk bir kartın TX'inden 1k ve 2k'lık bir bölücüyle düşürün ya da boş bırakın, çünkü programların çoğu yalnızca dinler. İlk konumu bulması için açık gökyüzü ve birkaç dakika gerekir. Her kabloyu yerine göre değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları hep aynı sırayla bağlanmış değildir.",
    "AA battery holder": "AA pil yuvası",
    "Two to four AA or AAA cells in series, on two leads": (
        "Seri bağlı iki ile dört AA ya da AAA pil, iki kablolu"
    ),
    "Red is + and black is -. With no colours, measure across it with the cells in.": (
        "Kırmızı +, siyah -'dir. Renk yoksa piller takılıyken uçlarını ölçün."
    ),
    "DC barrel jack 5.5 x 2.1 mm, panel mount": "DC jak 5,5 × 2,1 mm, panele takılan",
    "On the case, wired to the board from its centre pin and its sleeve": (
        "Kutunun üzerinde durur; karta merkez piminden ve gövdesinden kabloyla bağlanır"
    ),
    "Centre-positive is the usual way and not a rule: the symbol on the adapter says "
    "which. A third lug, if yours has one, is a switch and stays unconnected here.": (
        "Merkezin + olması en yaygın olanıdır ama kural değildir: adaptörün üzerindeki "
        "sembol hangisi olduğunu söyler. Sizinkinde üçüncü bir uç varsa o bir anahtardır "
        "ve burada boş kalır."
    ),
    "Power in, 2-way screw terminal": "Güç girişi, 2'li klemens",
    "Two wires in under screws, named + and -": "Vidayla sıkılan iki kablo girişi, + ve - adlı",
    "Print + and - beside it: the terminal itself does not say.": (
        "Yanına + ve - yazın: klemensin kendisi bunu söylemez."
    ),
    "Power in, 2-pin header": "Güç girişi, 2 pinli header",
    "A power lead. Its cable plugs into this 2-pin header: + - from pin 1": (
        "Bir güç kablosu. Bu 2 pinli header'a takılır: 1. pinden + -"
    ),
    "Print + and - beside it: the header itself does not say.": (
        "Yanına + ve - yazın: header'ın kendisi bunu söylemez."
    ),
    "Hobby servo (on a header)": "Hobi servosu (header üzerinde)",
    "KY-023 joystick module (on a header)": "KY-023 joystick modülü (header üzerinde)",
    "Two-axis joystick that is also a switch when pressed. Its cable plugs into this 5-pin "
    "header: GND +5V VRx VRy SW from pin 1": (
        "Bastırınca anahtar da olan iki eksenli joystick. Kablosu bu 5 pinli header'a takılır: "
        "1. pinden GND +5V VRx VRy SW"
    ),
    "Feed +5V from the board's own logic supply: on a 3.3 V board, 3.3 V, or the two pots read "
    "past the top of its ADC. Match each lead to the name printed beside the module's pins, "
    "not to its place: sellers' boards are not all wired in the same order.": (
        "+5V'u kartın kendi mantık beslemesinden verin: 3,3 V'luk bir kartta 3,3 V; yoksa iki "
        "potansiyometre ADC'nin üst sınırını aşar. Her kabloyu yerine göre değil, modülün "
        "pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla "
        "bağlanmamıştır."
    ),
    "KY-040 rotary encoder module (on a header)": "KY-040 döner enkoder modülü (header üzerinde)",
    "Rotary encoder that is also a switch when pressed. Its cable plugs into this 5-pin "
    "header: CLK DT SW + GND from pin 1": (
        "Bastırınca anahtar da olan döner enkoder. Kablosu bu 5 pinli header'a takılır: 1. "
        "pinden CLK DT SW + GND"
    ),
    "+ only feeds its pull-ups: give it the board's logic voltage. Match each lead to the name "
    "printed beside the module's pins, not to its place: sellers' boards are not all wired in "
    "the same order.": (
        "+ yalnızca pull-up dirençlerini besler: kartın mantık gerilimini verin. Her kabloyu "
        "yerine göre değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların "
        "kartları aynı sırayla bağlanmamıştır."
    ),
    "LCD1602 with I2C backpack (on a header)": "I2C arka kartlı LCD1602 (header üzerinde)",
    "16x2 character LCD driven over I2C by a PCF8574. Its cable plugs into this 4-pin header: "
    "GND VCC SDA SCL from pin 1": (
        "Bir PCF8574 ile I2C üzerinden sürülen 16x2 karakter LCD. Kablosu bu 4 pinli header'a "
        "takılır: 1. pinden GND VCC SDA SCL"
    ),
    "It answers at 0x27 with a PCF8574 or 0x3F with a PCF8574A: try both if it stays blank, and "
    "turn its contrast trimmer before deciding it is dead. Match each lead to the name printed "
    "beside the module's pins, not to its place: sellers' boards are not all wired in the same "
    "order.": (
        "PCF8574 ile 0x27'de, PCF8574A ile 0x3F'de yanıt verir: ekran boş kalırsa ikisini de "
        "deneyin ve bozuk olduğuna karar vermeden önce kontrast trimpotunu çevirin. Her kabloyu "
        "yerine göre değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların "
        "kartları aynı sırayla bağlanmamıştır."
    ),
    "MAX7219 8x8 LED matrix module (on a header)": "MAX7219 8x8 LED matris modülü (header üzerinde)",
    "8x8 LED matrix driven by a MAX7219. Its cable plugs into this 5-pin header: VCC GND DIN CS "
    "CLK from pin 1": (
        "Bir MAX7219 ile sürülen 8x8 LED matris. Kablosu bu 5 pinli header'a takılır: 1. pinden "
        "VCC GND DIN CS CLK"
    ),
    "It has a header at each end: the cable goes on the one marked DIN, the other is its output "
    "to the next matrix. Its inputs ask for 3.5 V: most hear a 3.3 V controller, and one that does not needs a level shifter. "
    "Match each lead to the name printed beside the module's pins, not to "
    "its place: sellers' boards are not all wired in the same order.": (
        "İki ucunda da bir header vardır: kablo DIN yazan uca takılır, diğeri sonraki matrise "
        "giden çıkışıdır. Girişleri 3,5 V ister: çoğu 3,3 V'luk bir denetleyiciyi de duyar, duymayanına seviye dönüştürücü gerekir. "
        "Her kabloyu yerine göre değil, modülün pinlerinin yanında yazan ada "
        "göre bağlayın: satıcıların kartları aynı sırayla bağlanmamıştır."
    ),
    "TM1637 4-digit display module (on a header)": "TM1637 4 haneli gösterge modülü (header üzerinde)",
    "Four-digit 7-segment display driven by a TM1637. Its cable plugs into this 4-pin header: "
    "CLK DIO VCC GND from pin 1": (
        "Bir TM1637 ile sürülen dört haneli 7 segment gösterge. Kablosu bu 4 pinli header'a "
        "takılır: 1. pinden CLK DIO VCC GND"
    ),
    "CLK and DIO are not interchangeable. Match each lead to the name printed beside the "
    "module's pins, not to its place: sellers' boards are not all wired in the same order.": (
        "CLK ve DIO birbirinin yerine kullanılamaz. Her kabloyu yerine göre değil, modülün "
        "pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla "
        "bağlanmamıştır."
    ),
    "WS2812B LED strip (on a header)": "WS2812B LED şerit (header üzerinde)",
    "Addressable RGB LED strip or ring. Its cable plugs into this 3-pin header: +5V DIN GND from "
    "pin 1": (
        "Adreslenebilir RGB LED şerit ya da halka. Kablosu bu 3 pinli header'a takılır: 1. "
        "pinden +5V DIN GND"
    ),
    "Its cable goes on the end its arrows point away from, DIN in. Adafruit puts a 300 to 500 "
    "ohm resistor in DIN and 1000 uF across +5V and GND at the strip. On 5 V its sheet asks for "
    "3.5 V at DIN. Most strips hear a 3.3 V controller all the same; one that flickers needs a "
    "74AHCT125 in DIN. Match each lead to the "
    "name printed beside the module's pins, not to its place: sellers' boards are not all wired "
    "in the same order.": (
        "Kablo, okların uzaklaştığı uca takılır: DIN girişi. Adafruit DIN'e 300-500 ohm bir "
        "direnç, şeridin ucunda +5V ile GND arasına 1000 uF koyar. 5 V ile beslenen şeridin veri sayfası DIN'de "
        "3,5 V ister. Şeritlerin çoğu 3,3 V'luk denetleyiciyi yine de duyar; titreyen bir şerit "
        "için DIN hattına bir 74AHCT125 koyun. Her kabloyu yerine göre "
        "değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı "
        "sırayla bağlanmamıştır."
    ),
    "DS3231 RTC module, ZS-042 (on a header)": "DS3231 RTC modülü, ZS-042 (header üzerinde)",
    "Real-time clock with a coin cell, on I2C. Its cable plugs into this 6-pin header: GND VCC "
    "SDA SCL SQW 32K from pin 1": (
        "Düğme pilli, I2C'li gerçek zamanlı saat. Kablosu bu 6 pinli header'a takılır: 1. "
        "pinden GND VCC SDA SCL SQW 32K"
    ),
    "Many ZS-042 boards charge their coin cell: fit an LIR2032, or take off the charging diode "
    "before fitting a CR2032. Match each lead to the name printed beside the module's pins, not "
    "to its place: sellers' boards are not all wired in the same order.": (
        "Birçok ZS-042 kartı düğme pilini şarj eder: LIR2032 takın ya da CR2032 takmadan önce "
        "şarj diyotunu sökün. Her kabloyu yerine göre değil, modülün pinlerinin yanında yazan "
        "ada göre bağlayın: satıcıların kartları aynı sırayla bağlanmamıştır."
    ),
    "Adafruit BH1750 light sensor (on a header)": (
        "Adafruit BH1750 ışık sensörü (header üzerinde)"
    ),
    "Light sensor, 1 to 65535 lux, on I2C. Its cable plugs into this 6-pin header: VIN "
    "3Vo GND SCL SDA ADDR from pin 1": (
        "I2C üzerinden 1 ile 65535 lüks arası ışık sensörü. Kablosu bu 6 pinli header'a"
        " takılır: 1. pinden VIN 3Vo GND SCL SDA ADDR"
    ),
    "VIN takes 3 to 5 V by the board's silkscreen: a 3.3 V regulator makes the sensor's"
    " supply, and 3Vo is that regulator's output, not a second input. SCL and SDA go "
    "through level-shifting transistors, so the bus may run at VIN's level. The "
    "silkscreen gives the default I2C address as 0x23: a resistor on the board holds "
    "ADDR low, and the solder jumper beside it ties ADDR to 3.3 V for the other "
    "address, so leave ADDR unwired for the default. Other BH1750 boards carry a "
    "different header, so compare the names printed on yours with these. Match each "
    "lead to the name printed beside the module's pins, not to its place: sellers' "
    "boards are not all wired in the same order.": (
        "VIN, kartın baskısına göre 3 ile 5 V alır: kartın üzerindeki 3,3 V'luk bir "
        "regülatör sensörün beslemesini üretir ve 3Vo o regülatörün çıkışıdır, ikinci "
        "bir giriş değildir. SCL ile SDA seviye çeviren transistörlerden geçer, bu "
        "yüzden hat VIN seviyesinde çalışabilir. Baskı varsayılan I2C adresini 0x23 "
        "olarak verir: kartın üzerindeki bir direnç ADDR'yi düşük tutar, yanındaki "
        "lehim köprüsü de öteki adres için ADDR'yi 3,3 V'a bağlar; varsayılan için "
        "ADDR'yi boş bırakın. Başka BH1750 kartlarının header'ı farklıdır: sizinkinin "
        "üzerinde yazan adları bunlarla karşılaştırın. Her kabloyu yerine göre değil, "
        "modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı "
        "sırayla bağlanmamıştır."
    ),
    "Adafruit AHT20 temperature and humidity sensor (on a header)": (
        "Adafruit AHT20 sıcaklık ve nem sensörü (header üzerinde)"
    ),
    "Temperature and humidity sensor, on I2C. Its cable plugs into this 4-pin header: "
    "VIN GND SCL SDA from pin 1": (
        "I2C üzerinden sıcaklık ve nem sensörü. Kablosu bu 4 pinli header'a takılır: 1."
        " pinden VIN GND SCL SDA"
    ),
    "VIN takes 3 to 5 V by the board's silkscreen, and the board has no regulator: the "
    "sensor's supply is VIN through a resistor and a capacitor, and the pull-ups on SCL"
    " and SDA go to VIN, so the bus idles at VIN's level. Other AHT20 boards carry a "
    "different header, so compare the names printed on yours with these. Match each "
    "lead to the name printed beside the module's pins, not to its place: sellers' "
    "boards are not all wired in the same order.": (
        "VIN, kartın baskısına göre 3 ile 5 V alır ve kartta regülatör yoktur: sensörün"
        " beslemesi VIN'dir, bir direnç ve bir kondansatörden geçer; SCL ile SDA'nın "
        "yukarı çekme dirençleri de VIN'e gider, bu yüzden hat VIN seviyesinde bekler. "
        "Başka AHT20 kartlarının header'ı farklıdır: sizinkinin üzerinde yazan adları "
        "bunlarla karşılaştırın. Her kabloyu yerine göre değil, modülün pinlerinin "
        "yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla "
        "bağlanmamıştır."
    ),
    "Adafruit VL53L0X time-of-flight distance sensor (on a header)": (
        "Adafruit VL53L0X uçuş süresi mesafe sensörü (header üzerinde)"
    ),
    "Laser distance sensor, about 30 to 1000 mm, on I2C. Its cable plugs into this "
    "7-pin header: VIN 2v8 GND GPIO SHDN SCL SDA from pin 1": (
        "I2C üzerinden lazerli mesafe sensörü, yaklaşık 30 ile 1000 mm. Kablosu bu 7 "
        "pinli header'a takılır: 1. pinden VIN 2v8 GND GPIO SHDN SCL SDA"
    ),
    "VIN takes 3 to 5 V by the board's silkscreen: a 2.8 V regulator makes the sensor's"
    " supply, and 2v8 is its output, not a second input. SCL and SDA go through level-"
    "shifting transistors, so the bus may run at VIN's level. SHDN is the sensor's "
    "XSHUT line, held high by a resistor on the board: pull it low to switch the sensor"
    " off, or leave it unwired. GPIO is the sensor's interrupt output and can stay "
    "unwired. Other VL53L0X boards carry a different header, so compare the names "
    "printed on yours with these. Match each lead to the name printed beside the "
    "module's pins, not to its place: sellers' boards are not all wired in the same "
    "order.": (
        "VIN, kartın baskısına göre 3 ile 5 V alır: kartın üzerindeki 2,8 V'luk bir "
        "regülatör sensörün beslemesini üretir ve 2v8 onun çıkışıdır, ikinci bir giriş "
        "değildir. SCL ile SDA seviye çeviren transistörlerden geçer, bu yüzden hat VIN"
        " seviyesinde çalışabilir. SHDN sensörün XSHUT hattıdır ve kartın üzerindeki "
        "bir dirençle yüksek tutulur: sensörü kapatmak için düşük çekin, ya da boş "
        "bırakın. GPIO sensörün kesme çıkışıdır ve boş kalabilir. Başka VL53L0X "
        "kartlarının header'ı farklıdır: sizinkinin üzerinde yazan adları bunlarla "
        "karşılaştırın. Her kabloyu yerine göre değil, modülün pinlerinin yanında yazan"
        " ada göre bağlayın: satıcıların kartları aynı sırayla bağlanmamıştır."
    ),
    "Adafruit APDS9960 gesture and colour sensor (on a header)": (
        "Adafruit APDS9960 hareket ve renk sensörü (header üzerinde)"
    ),
    "Proximity, gesture, colour and ambient light sensor, on I2C. Its cable plugs "
    "into this 6-pin header: VIN 3Vo GND SCL SDA INT from pin 1": (
        "I2C üzerinden yakınlık, hareket, renk ve ortam ışığı sensörü. Kablosu bu 6 "
        "pinli header'a takılır: 1. pinden VIN 3Vo GND SCL SDA INT"
    ),
    "VIN takes 3 to 5 V: a 3.3 V regulator makes the sensor's supply, and 3Vo is "
    "its output, not a second input. SCL and SDA go through level-shifting "
    "transistors with 10k pull-ups on both sides, so the bus idles at VIN's level. "
    "INT is the sensor's open-drain interrupt, pulled up to VIN by a 10k: it goes "
    "low on a gesture or a threshold, and can stay unwired when the sensor is "
    "polled. The address is 0x39 and cannot be changed. Other APDS9960 boards carry"
    " a different header, so compare the names printed on yours with these. Match "
    "each lead to the name printed beside the module's pins, not to its place: "
    "sellers' boards are not all wired in the same order.": (
        "VIN 3 ile 5 V alır: 3,3 V'luk bir regülatör sensörün beslemesini üretir ve "
        "3Vo onun çıkışıdır, ikinci bir giriş değildir. SCL ile SDA seviye çeviren "
        "transistörlerden geçer ve iki yanında da 10k'lık yukarı çekme dirençleri "
        "vardır, bu yüzden hat VIN seviyesinde bekler. INT sensörün açık savaklı "
        "kesme çıkışıdır ve 10k ile VIN'e çekilir: bir harekette ya da eşikte düşer, "
        "sensör sorgulanıyorsa boş kalabilir. Adres 0x39'dur ve değiştirilemez. Başka"
        " APDS9960 kartlarının header'ı farklıdır: sizinkinin üzerinde yazan adları "
        "bunlarla karşılaştırın. Her kabloyu yerine göre değil, modülün pinlerinin "
        "yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla "
        "bağlanmamıştır."
    ),
    "Adafruit VL53L1X time-of-flight distance sensor (on a header)": (
        "Adafruit VL53L1X uçuş süresi mesafe sensörü (header üzerinde)"
    ),
    "Laser distance sensor, up to about 4 m, on I2C. Its cable plugs into this "
    "6-pin header: VIN GND SCL SDA GPIO XSHUT from pin 1": (
        "I2C üzerinden lazerli mesafe sensörü, yaklaşık 4 m'ye kadar. Kablosu bu 6 "
        "pinli header'a takılır: 1. pinden VIN GND SCL SDA GPIO XSHUT"
    ),
    "VIN takes 3 to 5 V: a 2.8 V regulator makes the sensor's supply and stays on "
    "the board. SCL and SDA go through level-shifting transistors, so the bus may "
    "run at VIN's level. XSHUT is held high by a 10k on the sensor's side of a "
    "diode: pull it low to switch the sensor off. The diode keeps a high from the "
    "controller off the sensor, so it can stay unwired. GPIO is the sensor's "
    "interrupt output, pulled up to 2.8 V and not to VIN, so a 5 V controller may "
    "not read it as high: it can stay unwired. The address is 0x29 until the "
    "software changes it, and the range is about 4 m in the dark and less in "
    "daylight. Other VL53L1X boards carry a different header, so compare the names "
    "printed on yours with these. Match each lead to the name printed beside the "
    "module's pins, not to its place: sellers' boards are not all wired in the same"
    " order.": (
        "VIN 3 ile 5 V alır: 2,8 V'luk bir regülatör sensörün beslemesini üretir ve "
        "kartın üzerinde kalır. SCL ile SDA seviye çeviren transistörlerden geçer, bu"
        " yüzden hat VIN seviyesinde çalışabilir. XSHUT, bir diyodun sensör tarafında"
        " 10k ile yüksek tutulur: sensörü kapatmak için düşük çekin. Diyot "
        "denetleyicinin yüksek seviyesini sensörden uzak tutar, bu yüzden boş "
        "bırakılabilir. GPIO sensörün kesme çıkışıdır ve VIN'e değil 2,8 V'a çekilir,"
        " bu yüzden 5 V'luk bir denetleyici onu yüksek okumayabilir: boş kalabilir. "
        "Adres yazılım değiştirene kadar 0x29'dur, menzil karanlıkta yaklaşık 4 m, "
        "gün ışığında daha azdır. Başka VL53L1X kartlarının header'ı farklıdır: "
        "sizinkinin üzerinde yazan adları bunlarla karşılaştırın. Her kabloyu yerine "
        "göre değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların "
        "kartları aynı sırayla bağlanmamıştır."
    ),
    "Adafruit ADXL345 accelerometer (on a header)": (
        "Adafruit ADXL345 ivmeölçer (header üzerinde)"
    ),
    "3-axis accelerometer, on I2C or SPI. Its cable plugs into this 9-pin header: VIN "
    "3V3 GND CS INT1 INT2 SDO SDA SCL from pin 1": (
        "I2C veya SPI üzerinden 3 eksenli ivmeölçer. Kablosu bu 9 pinli header'a "
        "takılır: 1. pinden VIN 3V3 GND CS INT1 INT2 SDO SDA SCL"
    ),
    "VIN feeds a regulator on the board and 3V3 is that regulator's output, not a "
    "second input. SCL and SDA go through level-shifting transistors, so the bus may "
    "run at VIN's level. CS is pulled high on the board, which leaves the chip on I2C: "
    "pull it low only to use SPI. SDO is pulled low on the board, which makes the I2C "
    "address 0x53; tie it to 3V3 for 0x1D. INT1 and INT2 are the chip's interrupt "
    "outputs and can stay unwired. Other ADXL345 boards carry a different header, so "
    "compare the names printed on yours with these. Match each lead to the name printed"
    " beside the module's pins, not to its place: sellers' boards are not all wired in "
    "the same order.": (
        "VIN, kartın üzerindeki bir regülatörü besler ve 3V3 o regülatörün çıkışıdır, "
        "ikinci bir giriş değildir. SCL ile SDA seviye çeviren transistörlerden geçer, "
        "bu yüzden hat VIN seviyesinde çalışabilir. CS kartın üzerinde yüksek tutulur, "
        "bu da çipi I2C'de bırakır: yalnızca SPI kullanmak için düşük çekin. SDO kartın"
        " üzerinde düşük tutulur, bu da I2C adresini 0x53 yapar; 0x1D için SDO'yu 3V3'e"
        " bağlayın. INT1 ile INT2 çipin kesme çıkışlarıdır ve boş kalabilir. Başka "
        "ADXL345 kartlarının header'ı farklıdır: sizinkinin üzerinde yazan adları "
        "bunlarla karşılaştırın. Her kabloyu yerine göre değil, modülün pinlerinin "
        "yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla "
        "bağlanmamıştır."
    ),
    "Adafruit SHT31-D temperature and humidity sensor (on a header)": (
        "Adafruit SHT31-D sıcaklık ve nem sensörü (header üzerinde)"
    ),
    "Temperature and humidity sensor, on I2C. Its cable plugs into this 7-pin header: "
    "VIN GND SCL SDA ADR RST ALR from pin 1": (
        "I2C üzerinden sıcaklık ve nem sensörü. Kablosu bu 7 pinli header'a takılır: 1."
        " pinden VIN GND SCL SDA ADR RST ALR"
    ),
    "VIN and the logic take 3.3 to 5 V by the board's silkscreen, and the board has no "
    "regulator. Resistors on the board pull SCL, SDA and RST up to the sensor's supply,"
    " and ADR is pulled low, which makes the I2C address 0x44; tie ADR to VIN for 0x45."
    " RST is the sensor's reset line (pull it low to reset) and ALR its alert output: "
    "both can stay unwired. Other SHT31 boards carry a different header, so compare the"
    " names printed on yours with these. Match each lead to the name printed beside the"
    " module's pins, not to its place: sellers' boards are not all wired in the same "
    "order.": (
        "VIN ile mantık seviyesi, kartın baskısına göre 3,3 ile 5 V alır ve kartta "
        "regülatör yoktur. Kartın üzerindeki dirençler SCL, SDA ve RST'yi sensörün "
        "beslemesine çeker, ADR ise düşük tutulur; bu da I2C adresini 0x44 yapar, 0x45 "
        "için ADR'yi VIN'e bağlayın. RST sensörün sıfırlama hattıdır (sıfırlamak için "
        "düşük çekin), ALR de uyarı çıkışıdır: ikisi de boş kalabilir. Başka SHT31 "
        "kartlarının header'ı farklıdır: sizinkinin üzerinde yazan adları bunlarla "
        "karşılaştırın. Her kabloyu yerine göre değil, modülün pinlerinin yanında yazan"
        " ada göre bağlayın: satıcıların kartları aynı sırayla bağlanmamıştır."
    ),
    "SparkFun MAX30105 particle and pulse sensor (on a header)": (
        "SparkFun MAX30105 partikül ve nabız sensörü (header üzerinde)"
    ),
    "Particle, pulse and pulse-oximeter sensor, on I2C. Its cable plugs into this 5-pin"
    " header: SCL SDA 5V GND !INT from pin 1": (
        "I2C üzerinden partikül, nabız ve nabız oksimetresi sensörü. Kablosu bu 5 pinli"
        " header'a takılır: 1. pinden SCL SDA 5V GND !INT"
    ),
    "The 5V pad feeds the sensor's LEDs directly and a 1.8 V regulator for its logic. "
    "SCL and SDA go through level-shifting MOSFETs, so the bus may run at the 5V pad's "
    "level. The readme says the board needs 3.3 V to run the red and infrared LEDs and "
    "recommends 3.5 V for the green one, so the pad is not only a 5 V input. The bus "
    "pull-ups and the !INT pull-up go to the 5V pad through the PU and INT solder "
    "jumpers, which the board file draws closed by a trace. !INT is the sensor's "
    "interrupt output, active low, and can stay unwired. Other MAX30102 and MAX30105 "
    "boards carry a different header, so compare the names printed on yours with these."
    " Match each lead to the name printed beside the module's pins, not to its place: "
    "sellers' boards are not all wired in the same order.": (
        "5V pini sensörün LED'lerini doğrudan, mantığını da 1,8 V'luk bir regülatör "
        "üzerinden besler. SCL ile SDA seviye çeviren MOSFET'lerden geçer, bu yüzden "
        "hat 5V pininin seviyesinde çalışabilir. Deponun readme'sine göre kart kırmızı "
        "ve kızılötesi LED'ler için 3,3 V ister, yeşil LED için 3,5 V önerir; yani pin "
        "yalnızca bir 5 V girişi değildir. Hat ve !INT yukarı çekme dirençleri, kart "
        "dosyasında iz ile kapalı çizilmiş PU ve INT lehim köprüleri üzerinden 5V "
        "pinine gider. !INT sensörün kesme çıkışıdır, düşükte etkindir ve boş "
        "kalabilir. Başka MAX30102 ve MAX30105 kartlarının header'ı farklıdır: "
        "sizinkinin üzerinde yazan adları bunlarla karşılaştırın. Her kabloyu yerine "
        "göre değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların "
        "kartları aynı sırayla bağlanmamıştır."
    ),
    "Adafruit MCP4725 12-bit DAC (on a header)": (
        "Adafruit MCP4725 12 bit DAC (header üzerinde)"
    ),
    "12-bit digital-to-analog converter, on I2C. Its cable plugs into this 6-pin "
    "header: VDD GND SCL SDA A0 VOUT from pin 1": (
        "I2C üzerinden 12 bit dijital-analog çevirici. Kablosu bu 6 pinli header'a "
        "takılır: 1. pinden VDD GND SCL SDA A0 VOUT"
    ),
    "VDD takes 2.7 to 5.5 V by the board's silkscreen, and VOUT swings between 0 V and "
    "VDD. Resistors on the board pull SCL and SDA up to VDD, and A0 is pulled low, "
    "which makes the I2C address 0x62; tie A0 to VDD for 0x63. Other MCP4725 boards "
    "carry a different header, so compare the names printed on yours with these. Match "
    "each lead to the name printed beside the module's pins, not to its place: sellers'"
    " boards are not all wired in the same order.": (
        "VDD, kartın baskısına göre 2,7 ile 5,5 V alır ve VOUT 0 V ile VDD arasında "
        "değişir. Kartın üzerindeki dirençler SCL ile SDA'yı VDD'ye çeker, A0 ise düşük"
        " tutulur; bu da I2C adresini 0x62 yapar, 0x63 için A0'ı VDD'ye bağlayın. Başka"
        " MCP4725 kartlarının header'ı farklıdır: sizinkinin üzerinde yazan adları "
        "bunlarla karşılaştırın. Her kabloyu yerine göre değil, modülün pinlerinin "
        "yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla "
        "bağlanmamıştır."
    ),
    "Adafruit TCS34725 RGB colour sensor (on a header)": (
        "Adafruit TCS34725 RGB renk sensörü (header üzerinde)"
    ),
    "RGB colour and light sensor with an infrared filter, on I2C. Its cable plugs into "
    "this 7-pin header: VIN GND 3V3 SCL SDA INT LED from pin 1": (
        "I2C üzerinden kızılötesi filtreli RGB renk ve ışık sensörü. Kablosu bu 7 pinli"
        " header'a takılır: 1. pinden VIN GND 3V3 SCL SDA INT LED"
    ),
    "VIN takes 3.3 to 5 V by the board's silkscreen: a 3.3 V regulator makes the "
    "sensor's supply, and 3V3 is its output, not a second input. SCL and SDA go through"
    " level-shifting transistors, so the bus is safe at 5 V. LED is the gate of the "
    "transistor that switches the board's white LED, and a resistor holds it high, so "
    "the LED is on until LED is pulled low. INT comes straight from the sensor with no "
    "pull-up on the board, so leave it unwired unless the program uses it. Other "
    "TCS34725 boards carry a different header, so compare the names printed on yours "
    "with these. Match each lead to the name printed beside the module's pins, not to "
    "its place: sellers' boards are not all wired in the same order.": (
        "VIN, kartın baskısına göre 3,3 ile 5 V alır: 3,3 V'luk bir regülatör sensörün "
        "beslemesini üretir ve 3V3 onun çıkışıdır, ikinci bir giriş değildir. SCL ile "
        "SDA seviye çeviren transistörlerden geçer, bu yüzden hat 5 V'ta güvenlidir. "
        "LED, kartın beyaz LED'ini açıp kapatan transistörün gate ucudur ve bir direnç "
        "onu yüksek tutar; LED düşük çekilene kadar LED yanar. INT doğrudan sensörden "
        "gelir ve kartta yukarı çekme direnci yoktur, program kullanmıyorsa boş "
        "bırakın. Başka TCS34725 kartlarının header'ı farklıdır: sizinkinin üzerinde "
        "yazan adları bunlarla karşılaştırın. Her kabloyu yerine göre değil, modülün "
        "pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla "
        "bağlanmamıştır."
    ),
    "MAX6675 thermocouple module (on a header)": "MAX6675 termokupl modülü (header üzerinde)",
    "K-type thermocouple amplifier, 0 to 1023 C, on SPI: an oven, a kiln or a hot plate. Its cable plugs into this 5-pin header: GND VCC SCK CS SO from pin 1": "SPI üzerinden K tipi termokupl yükselticisi, 0 ile 1023 C arası: fırın, seramik fırını ya da ısıtıcı tabla. Kablosu bu 5 pinli header'a takılır: 1. pinden GND VCC SCK CS SO",
    "The thermocouple goes to the module's own screw terminal, its + and - as they are marked there: the wrong way round it reads colder as it gets hotter. It measures five times a second at most and nothing below 0 C. Match each lead to the name printed beside the module's pins, not to its place: sellers' boards are not all wired in the same order.": "Termokupl, modülün kendi vidalı klemensine bağlanır; uçlarını oradaki + ve - işaretine göre takın: ters takılırsa ısındıkça daha soğuk gösterir. Saniyede en çok beş kez ölçer ve 0 C altını ölçmez. Her kabloyu yerine göre değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla bağlanmamıştır.",
    "Adafruit MAX31855 thermocouple amplifier (on a header)": (
        "Adafruit MAX31855 termokupl yükselticisi (header üzerinde)"
    ),
    "K-type thermocouple amplifier, -200 to 1350 C, on SPI. Its cable plugs into this "
    "6-pin header: Vin 3Vo GND DO CS CLK from pin 1": (
        "SPI üzerinden K tipi termokupl yükselticisi, -200 ile 1350 C arası. Kablosu bu"
        " 6 pinli header'a takılır: 1. pinden Vin 3Vo GND DO CS CLK"
    ),
    "Vin takes 3 to 5 V by the board's silkscreen: a 3.3 V regulator makes the chip's "
    "supply, and 3Vo is its output, up to 100 mA, not a second input. CS and CLK reach "
    "the chip through a diode and a pull-up to 3.3 V, which is what makes them 5 V "
    "compatible; DO is the chip's own output. The thermocouple itself goes to the screw"
    " terminal on the board, not to this header: the silkscreen marks yellow as + and "
    "red as -, and says K-type wire only. Other MAX31855 boards carry a different "
    "header, so compare the names printed on yours with these. Match each lead to the "
    "name printed beside the module's pins, not to its place: sellers' boards are not "
    "all wired in the same order.": (
        "Vin, kartın baskısına göre 3 ile 5 V alır: 3,3 V'luk bir regülatör çipin "
        "beslemesini üretir ve 3Vo onun çıkışıdır, 100 mA'e kadar, ikinci bir giriş "
        "değildir. CS ile CLK çipe bir diyot ve 3,3 V'a bir yukarı çekme direnci "
        "üzerinden ulaşır, onları 5 V ile uyumlu yapan budur; DO çipin kendi çıkışıdır."
        " Termokuplun kendisi bu header'a değil, kartın üzerindeki vidalı klemense "
        "gider: baskı sarıyı + kırmızıyı - olarak işaretler ve yalnızca K tipi tel der."
        " Başka MAX31855 kartlarının header'ı farklıdır: sizinkinin üzerinde yazan "
        "adları bunlarla karşılaştırın. Her kabloyu yerine göre değil, modülün "
        "pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla "
        "bağlanmamıştır."
    ),
    "Adafruit HMC5883L compass (on a header)": (
        "Adafruit HMC5883L pusula (header üzerinde)"
    ),
    "3-axis magnetometer (compass), on I2C. Its cable plugs into this 6-pin header: VIN"
    " GND 3Vo SDA SCL RDY from pin 1": (
        "I2C üzerinden 3 eksenli manyetometre (pusula). Kablosu bu 6 pinli header'a "
        "takılır: 1. pinden VIN GND 3Vo SDA SCL RDY"
    ),
    "VIN takes 3.3 to 5 V by the board's silkscreen: a 3.3 V regulator makes the "
    "sensor's supply, and 3Vo is its output, not a second input. SDA and SCL go through"
    " level-shifting transistors, so the bus is safe at 5 V. RDY is the sensor's data-"
    "ready output, straight from the chip, and can stay unwired. Other HMC5883L boards "
    "carry a different header, so compare the names printed on yours with these. Match "
    "each lead to the name printed beside the module's pins, not to its place: sellers'"
    " boards are not all wired in the same order.": (
        "VIN, kartın baskısına göre 3,3 ile 5 V alır: 3,3 V'luk bir regülatör sensörün "
        "beslemesini üretir ve 3Vo onun çıkışıdır, ikinci bir giriş değildir. SDA ile "
        "SCL seviye çeviren transistörlerden geçer, bu yüzden hat 5 V'ta güvenlidir. "
        "RDY sensörün veri hazır çıkışıdır, doğrudan çipten gelir ve boş kalabilir. "
        "Başka HMC5883L kartlarının header'ı farklıdır: sizinkinin üzerinde yazan "
        "adları bunlarla karşılaştırın. Her kabloyu yerine göre değil, modülün "
        "pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla "
        "bağlanmamıştır."
    ),
    "Adafruit TCA9548A I2C multiplexer": (
        "Adafruit TCA9548A I2C çoklayıcı"
    ),
    "One I2C bus to eight, one at a time: 24 pins, rows 15.24 mm apart": (
        "Tek I2C hattını sekize böler, birer birer: 24 pin, sıralar 15,24 mm arayla"
    ),
    "VIN takes 1.8 to 5 V by the board's silkscreen. SDA and SCL are the controller's "
    "side, and each has a 10k pull-up to VIN through a solder jumper the board ships "
    "closed: cut it if another board already pulls the bus up. None of the eight "
    "channels has a pull-up, so each bus needs its own. A0, A1 and A2 are held low by "
    "10k resistors, which makes the I2C address 0x70; a solder jumper beside each ties "
    "it to VIN instead. RST is held high by a 10k resistor: pull it low to reset the "
    "chip. Both rows are 12-pin headers the board ships without, so the pins and the "
    "rows are what to check against the board in your hand. The height of what is on "
    "the board is an estimate, and so is its colour; the pins, the rows and the board "
    "outline are measured.": (
        "VIN, kartın baskısına göre 1,8 ile 5 V alır. SDA ile SCL denetleyici tarafıdır"
        " ve her birinin VIN'e, kartın kapalı gönderdiği bir lehim köprüsü üzerinden "
        "10k yukarı çekme direnci vardır: hattı başka bir kart zaten yukarı çekiyorsa "
        "köprüyü kesin. Sekiz kanalın hiçbirinde yukarı çekme direnci yoktur, bu yüzden"
        " her hat kendi direncini ister. A0, A1 ve A2 10k dirençlerle düşük tutulur, bu"
        " da I2C adresini 0x70 yapar; her birinin yanındaki lehim köprüsü onu bunun "
        "yerine VIN'e bağlar. RST 10k dirençle yüksek tutulur: çipi sıfırlamak için "
        "düşük çekin. İki sıra da kartın pinsiz gönderdiği 12 pinli header'lardır, bu "
        "yüzden elinizdeki kartta pinleri ve sıraları kontrol edin. Kartın "
        "üstündekilerin yüksekliği tahmindir, rengi de öyle; pinler, sıralar ve kart "
        "çevresi ölçülmüştür."
    ),
    "Adafruit DRV8871 DC motor driver": (
        "Adafruit DRV8871 DC motor sürücüsü"
    ),
    "One brushed DC motor, 6.5 to 45 V, 3.6 A peak: four header pins": (
        "Fırçalı bir DC motor, 6,5 ile 45 V, 3,6 A tepe: dört header pini"
    ),
    "Pin 1 is IN2, the way the silkscreen reads with the header at the bottom; the board's "
    "own pad numbering runs the other way, from GND. The motor goes on the MOTOR terminal "
    "block, not on the header: OUT1 and OUT2 are not brought to it. VM and GND on the "
    "header are the same nets as the POWER terminal block, 6.5 to 45 V, so power the board "
    "from either, and do not join VM to a controller's supply pin while an external supply "
    "is connected. IN1 drives OUT1 and IN2 drives OUT2, logic up to 5.5 V. The current "
    "limit is set by the Rlim resistor, 30k as shipped, about 2 A: the silkscreen gives "
    "64k divided by the limit in amps. The height of what is on the board is an estimate, "
    "and so is its colour; the pins, the rows and the board outline are measured.": (
        "1. pin IN2'dir; baskı, header altta olacak biçimde okunduğunda böyledir, kartın "
        "kendi ped numaralaması ise GND'den başlayarak ters yöne gider. Motor header'a "
        "değil MOTOR vidalı klemensine bağlanır: OUT1 ve OUT2 header'a çıkarılmamıştır. "
        "Header'daki VM ve GND, POWER vidalı klemensiyle aynı netlerdir, 6,5 ile 45 V; "
        "kartı ikisinden biriyle besleyin ve dış besleme bağlıyken VM'yi bir "
        "denetleyicinin besleme pinine bağlamayın. IN1, OUT1'i; IN2, OUT2'yi sürer, mantık "
        "en çok 5,5 V. Akım sınırını Rlim direnci belirler, kartla 30k gelir, yaklaşık "
        "2 A: baskı, 64k'yı amper cinsinden sınıra bölmeyi söyler. Kartın üstündekilerin "
        "yüksekliği tahmindir, rengi de öyle; pinler, sıralar ve kart çevresi "
        "ölçülmüştür."
    ),
    "ESP32 with a camera and a card slot, 16 pins, rows 22.86 mm apart": (
        "Kameralı ve kart yuvalı ESP32, 16 pin, sıralar arası 22,86 mm"
    ),
    "Pin 1 is 5V, top of the left row with the camera side up and the camera end at the "
    "top; pin 2 is 3V3, top of the right row, and the rows run down to IO4 and GND. "
    "There is no USB socket: flash it through U0R and U0T from a USB-serial adapter "
    "with IO0 held to GND, or put it on an ESP32-CAM-MB base. VCC on the right row is "
    "the 3.3 V or 5 V rail the board's own jumper picks, and 5V on the left is the 5 V "
    "input. IO4 is also the flash LED, IO16 is the PSRAM's chip select, and the card "
    "slot on the back takes IO2, IO4, IO12, IO13, IO14 and IO15. The SD card slot and "
    "the ESP32 module are on the back, under the board, and are not drawn. The height "
    "of what is on the board is an estimate, and so is its colour; the pins, the rows "
    "and the board outline are measured.": (
        "1. pin 5V'tur: kamera tarafı yukarıda ve kamera ucu üstte dururken sol sıranın en "
        "üstü; 2. pin 3V3, sağ sıranın en üstüdür ve sıralar IO4 ile GND'ye kadar iner. USB "
        "soketi yoktur: IO0 GND'ye çekili tutularak U0R ve U0T üzerinden bir USB-seri "
        "adaptörle ya da ESP32-CAM-MB tabanıyla programlayın. Sağ sıradaki VCC, kartın "
        "kendi lehim köprüsünün seçtiği 3,3 V ya da 5 V hattıdır; soldaki 5V ise 5 V "
        "girişidir. IO4 aynı zamanda flaş LED'idir, IO16 PSRAM'in çip seçimidir ve arkadaki "
        "kart yuvası IO2, IO4, IO12, IO13, IO14 ve IO15'i kullanır. Kart yuvasıyla ESP32 "
        "modülü arka yüzdedir, kartın altındadır ve çizilmemiştir. Kartın üstündekilerin "
        "yüksekliği tahmindir, rengi de öyle; pinler, sıralar ve kart çevresi ölçülmüştür."
    ),
    "Adafruit MAX4466 microphone amplifier": (
        "Adafruit MAX4466 mikrofon yükselticisi"
    ),
    "An electret microphone with an adjustable-gain amplifier, 25x to 125x, analog out: "
    "three header pins": (
        "Ayarlanabilir kazançlı yükselticili bir elektret mikrofon, 25x ile 125x, analog "
        "çıkış: üç header pini"
    ),
    "Pin 1 is OUT, the way the front's silkscreen reads with the header at the bottom, "
    "microphone side up; the back prints the same three names the other way round, VCC "
    "first. VCC takes 2.4 to 5.5 V, and the quietest supply the project has gives the best "
    "sound. The output sits at half of VCC when it is quiet and is not AC coupled: put "
    "100 uF between OUT and an input that wants line level, or wire OUT straight to a "
    "controller's ADC pin. The gain is the trimmer on the back, 25x to 125x. The amplifier "
    "and its passives are on the back and are not drawn. The height of what is on the "
    "board is an estimate, and so is its colour; the pins, the rows and the board outline "
    "are measured.": (
        "1. pin OUT'tur; ön yüzün baskısı, header altta ve mikrofon tarafı yukarıda "
        "okunduğunda böyledir, arka yüz aynı üç adı ters sırayla, VCC önde basar. VCC 2,4 ile "
        "5,5 V alır; projedeki en sessiz besleme en iyi sesi verir. Sessizken çıkış VCC'nin "
        "yarısındadır ve AC bağlı değildir: OUT ile hat seviyesi isteyen bir giriş arasına "
        "100 uF koyun ya da OUT'u doğrudan bir denetleyicinin ADC pinine bağlayın. Kazancı "
        "arkadaki trimmer ayarlar, 25x ile 125x. Yükselticiyle pasif parçalar arka "
        "yüzdedir, çizilmemiştir. Kartın üstündekilerin yüksekliği tahmindir, rengi de "
        "öyle; pinler, sıralar ve kart çevresi ölçülmüştür."
    ),
    "Adafruit MAX9814 microphone amplifier": (
        "Adafruit MAX9814 mikrofon yükselticisi"
    ),
    "An electret microphone with an automatic-gain amplifier, 40, 50 or 60 dB: five "
    "header pins": (
        "Otomatik kazançlı yükselticili bir elektret mikrofon, 40, 50 ya da 60 dB: beş "
        "header pini"
    ),
    "Pin 1 is AR, the way the front's silkscreen reads with the header at the bottom, "
    "microphone side up; the back prints the same five names from GND. VDD takes 2.7 to "
    "5.5 V. GAIN left floating is 60 dB, tied to GND 50 dB, tied to VDD 40 dB. AR sets the "
    "attack to release ratio of the automatic gain: left floating it is 1:4000, to VDD "
    "1:2000, to GND 1:500. The output is up to 2 V peak to peak on a 1.25 V DC offset, so "
    "an audio input that is AC coupled needs a capacitor in series. The amplifier and its "
    "passives are on the back and are not drawn. The height of what is on the board is an "
    "estimate, and so is its colour; the pins, the rows and the board outline are "
    "measured.": (
        "1. pin AR'dir; ön yüzün baskısı, header altta ve mikrofon tarafı yukarıda "
        "okunduğunda böyledir, arka yüz aynı beş adı GND'den başlayarak basar. VDD 2,7 ile "
        "5,5 V alır. GAIN boş bırakılırsa 60 dB, GND'ye bağlanırsa 50 dB, VDD'ye "
        "bağlanırsa 40 dB olur. AR, otomatik kazancın atak/bırakma oranını belirler: boşta "
        "1:4000, VDD'ye bağlı 1:2000, GND'ye bağlı 1:500. Çıkış, 1,25 V DC ofset üzerinde "
        "en çok 2 V tepeden tepeye olduğundan, AC bağlı bir ses girişi için seriye bir "
        "kondansatör gerekir. Yükselticiyle pasif parçalar arka yüzdedir, çizilmemiştir. "
        "Kartın üstündekilerin yüksekliği tahmindir, rengi de öyle; pinler, sıralar ve kart "
        "çevresi ölçülmüştür."
    ),
    "SparkFun Hall-effect current sensor breakout (ACS712)": (
        "SparkFun Hall etkili akım sensörü kartı (ACS712)"
    ),
    "A Hall-effect current sensor for AC and DC, four header pins: the load goes through "
    "two holes by the chip, not through the header": (
        "AC ve DC için Hall etkili bir akım sensörü, dört header pini: yük, header'dan "
        "değil, çipin yanındaki iki delikten geçer"
    ),
    "SparkFun's board is printed VCC, Vout, FILT, GND down its edge; pin 1 is GND, the end "
    "of that list that is on the left once the board is turned with its header at the "
    "bottom and its text upright. VCC is 5 V. At no current the output rests at half of "
    "VCC and moves by 185 mV per ampere on the 5 A part (100 mV per ampere on the 20 A, 66 "
    "mV on the 30 A): the range is the suffix on the chip, SparkFun's drawing names none. "
    "The load goes through the two large holes beside the chip, which are not on the pin "
    "grid, so no wire of the load ever touches the header. FILT is the chip's filter pin: "
    "a capacitor from it to GND lowers the bandwidth, and the board fits none. SparkFun "
    "has retired this board; the ACS712 boards sold today are other makers' clones, whose "
    "header, supply and load terminals are laid out differently and are not this part. The "
    "height of what is on the board is an estimate, and so is its colour; the pins, the "
    "rows and the board outline are measured.": (
        "SparkFun'un kartının kenarında yukarıdan aşağı VCC, Vout, FILT, GND yazar; 1. pin "
        "GND'dir, yani kart header altta ve yazısı dik duracak şekilde çevrildiğinde bu "
        "listenin solda kalan ucu. VCC 5 V'tur. Akım yokken çıkış VCC'nin yarısında durur "
        "ve 5 A'lik parçada amper başına 185 mV, 20 A'lik parçada 100 mV, 30 A'lik parçada "
        "66 mV değişir: aralık çip üzerindeki sonektir, SparkFun'un çizimi hiçbirini "
        "söylemez. Yük, çipin yanındaki, pin ızgarasında olmayan iki büyük delikten geçer; "
        "yükün hiçbir teli header'a değmez. FILT çipin filtre pinidir: ondan GND'ye bağlı "
        "bir kondansatör bant genişliğini düşürür, kartta hiç takılı değildir. SparkFun bu "
        "kartı emekli etti; bugün satılan ACS712 kartları başka üreticilerin klonlarıdır, "
        "header'ları, beslemeleri ve yük terminalleri farklı yerleştirilmiştir ve bu parça "
        "değildir. Kartın üstündekilerin yüksekliği tahmindir, rengi de öyle; pinler, "
        "sıralar ve kart çevresi ölçülmüştür."
    ),
    "SparkFun soil moisture sensor (on a header)":
        "SparkFun toprak nem sensörü (header üzerinde)",
    "A soil moisture probe with an analog output, whose gold fingers go in the soil. Its cable plugs into this 3-pin header: SIG GND VCC from pin 1":
        "Altın parmakları toprağa giren, analog çıkışlı toprak nemi probu. Kablosu bu 3 pinli header'a takılır: 1. pinden itibaren SIG GND VCC",
    "The two gold fingers are a variable resistor: the wetter the soil, the lower its resistance and the higher the analog level on SIG. Keep its pads and its electronics out of the soil, and power it only while you read it, or its fingers corrode. Match each lead to the name printed beside the module's pins, not to its place: sellers' boards are not all wired in the same order.":
        "İki altın parmak değişken bir dirençtir: toprak ne kadar ıslaksa direnci o kadar düşer, SIG'deki analog seviye o kadar yükselir. Pedlerini ve elektroniğini topraktan uzak tutun; yalnızca okurken besleyin, yoksa parmakları paslanır. Her ucu, modülün pinlerinin yanında yazan ada göre eşleyin, yerine göre değil: satıcıların kartlarının hepsi aynı sırada bağlı değildir.",
    "SparkFun soil moisture sensor (SEN-13322)": (
        "SparkFun toprak nem sensörü (SEN-13322)"
    ),
    "A soil moisture probe with an analog output: three header pads at the top of a 61 mm "
    "board whose gold fingers go in the soil": (
        "Analog çıkışlı bir toprak nemi probu: toprağa giren altın parmaklı 61 mm'lik "
        "kartın üstünde üç header pedi"
    ),
    "Pin 1 is SIG. The board's silkscreen reads VCC, GND, SIG from the left with the "
    "probe pointing down; turned the other way up, with the header pads at the bottom, "
    "that puts SIG on the left. SEN-13322 is the board with these three pads left for a "
    "header of your own; the 3.5 mm screw terminal beside them (SEN-13637 has one fitted) "
    "carries the same three signals but is not on the 2.54 mm grid, so it is not a pin. "
    "The two gold fingers are a variable resistor: the wetter the soil, the lower its "
    "resistance and the higher the analog level on SIG. Keep the pads and the electronics "
    "out of the soil. The two stand-off holes take a #4 screw. The board names no supply "
    "range, so use the supply the maker's guide gives. The height of what is on the board "
    "is an estimate, and so is its colour; the pins, the rows and the board outline are "
    "measured.": (
        "1. pin SIG'dir. Kartın baskısı, prob aşağı bakarken soldan VCC, GND, SIG okunur; "
        "ters çevrilip header pedleri altta kaldığında SIG solda olur. SEN-13322, bu üç "
        "pedi kendi header'ınız için boş bırakan karttır; yanındaki 3,5 mm'lik vidalı "
        "klemens (SEN-13637'de takılıdır) aynı üç sinyali taşır ama 2,54 mm ızgarasında "
        "değildir, bu yüzden pin sayılmaz. İki altın parmak değişken bir dirençtir: toprak "
        "ne kadar ıslaksa direnci o kadar düşük, SIG'deki analog seviye o kadar yüksektir. "
        "Pedleri ve elektroniği toprağın dışında tutun. İki stand-off deliği #4 vida alır. "
        "Kart besleme aralığı belirtmez, üreticinin kılavuzundaki beslemeyi kullanın. "
        "Kartın üstündekilerin yüksekliği tahmindir, rengi de öyle; pinler, sıralar ve kart "
        "çevresi ölçülmüştür."
    ),
    "Adafruit 1.14\" 240x135 color TFT (ST7789)": (
        "Adafruit 1,14\" 240x135 renkli TFT (ST7789)"
    ),
    "A 1.14 inch 240 x 135 IPS color display on SPI with a microSD socket and a 3.3 V "
    "regulator and level shifter, eleven header pins": (
        "SPI üzerinde, microSD yuvalı, 3,3 V regülatörlü ve seviye çeviricili 1,14 inçlik "
        "240 x 135 IPS renkli ekran, on bir header pini"
    ),
    "Pin 1 is VIN, the way the front's silkscreen reads with the display up and the header "
    "at the bottom; the back prints the same names from LIT. VIN takes 3 to 5 V, and the "
    "logic pins take 3 to 5 V too, through the board's level shifter. 3V is the output of "
    "its 3.3 V regulator, not an input. MISO is a 3.3 V output. DC is the display's data "
    "or command line, TFTCS its chip select, RST its reset (active low) and SDCS the "
    "microSD socket's chip select; both share SCK, MOSI and MISO. LIT is the backlight "
    "control. The microSD socket, the regulator, the level shifter and the passives are on "
    "the back and are not drawn; the board is drawn as its bounding rectangle, without the "
    "notch between its two mounting ears, and the screen as a plain dark glass. The height "
    "of what is on the board is an estimate, and so is its colour; the pins, the rows and "
    "the board outline are measured.": (
        "1. pin VIN'dir; ön yüzün baskısı, ekran yukarıda ve header altta okunduğunda "
        "böyledir, arka yüz aynı adları LIT'ten başlayarak basar. VIN 3 ile 5 V alır, mantık "
        "pinleri de kartın seviye çeviricisi sayesinde 3 ile 5 V alır. 3V, 3,3 V "
        "regülatörün çıkışıdır, giriş değildir. MISO 3,3 V'luk bir çıkıştır. DC ekranın "
        "veri/komut hattı, TFTCS çip seçimi, RST sıfırlaması (aktif düşük), SDCS ise "
        "microSD yuvasının çip seçimidir; ikisi SCK, MOSI ve MISO'yu paylaşır. LIT, arka "
        "ışık denetimidir. MicroSD yuvası, regülatör, seviye çevirici ve pasif parçalar "
        "arka yüzdedir, çizilmemiştir; kart, iki montaj kulağı arasındaki girinti olmadan "
        "kendini saran dikdörtgen olarak, ekran da düz koyu bir cam olarak çizilmiştir. "
        "Kartın üstündekilerin yüksekliği tahmindir, rengi de öyle; pinler, sıralar ve kart "
        "çevresi ölçülmüştür."
    ),
    "SparkFun thumb joystick breakout (BOB-09110)": (
        "SparkFun başparmak joystick kartı (BOB-09110)"
    ),
    "An analog thumb joystick with a press-down select switch on a 1 inch by 1.25 inch "
    "board: five header pins, two analog axes and a select line": (
        "1 inç x 1,25 inçlik bir kartta aşağı basılan seçme anahtarlı analog başparmak "
        "joystick'i: beş "
        "header pini, iki analog eksen ve bir seçme hattı"
    ),
    "Pin 1 is VCC, the left end of the header with the joystick up and the header at the "
    "bottom, which is pad 5 of SparkFun's header: pad 1 is GND, then SEL, HORZ, VERT, VCC; "
    "SparkFun's photographs of the front print the names in the order given here. HORZ "
    "and VERT are the two potentiometers' wipers, read with "
    "an analog input and resting near half of VCC; SEL is the push button, pulled to GND "
    "when the stick is pressed and open otherwise, so it needs a pull-up. Other boards "
    "sold as thumb joysticks, the KY-023 among them, order their pins differently and are "
    "not this part: compare the names printed on yours with these. The joystick's height "
    "and the stick's size are estimates, and the two mounting holes under the joystick are "
    "not drawn. The height of what is on the board is an estimate, and so is its colour; "
    "the pins, the rows and the board outline are measured.": (
        "1. pin VCC'dir: joystick yukarıda ve header altta tutulduğunda header'ın sol ucu; "
        "bu, SparkFun'un header'ında 5. pedtir (1. ped GND, sonra SEL, HORZ, VERT, VCC). "
        "SparkFun'un ön yüz fotoğrafları adları burada verilen sırayla basar. HORZ ve VERT iki potansiyometrenin kayar uçlarıdır, bir analog "
        "girişle okunur ve VCC'nin yarısı civarında durur; SEL basma butonudur, çubuğa "
        "basılınca GND'ye çekilir, yoksa açıktır, bu yüzden pull-up ister. Başparmak "
        "joystick'i diye satılan başka kartlar, aralarında KY-023, pinlerini farklı "
        "sıralar ve bu parça değildir: kendi kartınızın üzerindeki adları bunlarla "
        "karşılaştırın. Joystick'in yüksekliği ve çubuğun boyu tahmindir, joystick'in "
        "altında kalan iki montaj deliği çizilmemiştir. Kartın üstündekilerin yüksekliği "
        "tahmindir, rengi de öyle; pinler, sıralar ve kart çevresi ölçülmüştür."
    ),
    "Adafruit SCD-40 / SCD-41 CO2 sensor (STEMMA QT)": (
        "Adafruit SCD-40 / SCD-41 CO2 sensörü (STEMMA QT)"
    ),
    "True CO2, temperature and humidity on I2C, address 0x62: five pins": (
        "I2C üzerinde gerçek CO2, sıcaklık ve nem, adres 0x62: beş pin"
    ),
    "VIN takes 3 to 5 V by the board's silkscreen. 3Vo is the output of the board's 3.3 V "
    "regulator, good for at least 100 mA by Adafruit's guide. The board's I2C logic is at "
    "3.3 V by default, which works with 5 V controllers; a solder jumper on the back moves "
    "it to VIN. SCL and SDA each have a 10k pull-up, and the address is 0x62. The sensor "
    "takes its power from VIN unless a second jumper is cut and bridged the other way. The "
    "SCD-40 and the SCD-41 are the same board; the SCD-41 adds a wider range and "
    "single-shot measurements. The two STEMMA QT sockets carry the same I2C as the header, "
    "and the sensor stands 6.5 mm up. The height of what is on the board is an estimate, "
    "and so is its colour; the pins, the rows and the board outline are measured.": (
        "VIN, kartın baskısına göre 3 ile 5 V alır. 3Vo, kartın 3,3 V regülatörünün "
        "çıkışıdır; Adafruit'in rehberine göre en az 100 mA verir. Kartın I2C mantığı "
        "varsayılan olarak 3,3 V'tadır ve 5 V denetleyicilerle çalışır; arkadaki bir lehim "
        "köprüsü onu VIN'e taşır. SCL ve SDA'nın her birinde 10k yukarı çekme direnci "
        "vardır, adres 0x62'dir. Sensör gücünü, ikinci bir köprü kesilip öbür yana "
        "lehimlenmedikçe VIN'den alır. SCD-40 ile SCD-41 aynı karttır; SCD-41 daha geniş "
        "bir aralık ve tek seferlik ölçüm ekler. İki STEMMA QT soketi header'la aynı I2C'yi "
        "taşır, sensör de 6,5 mm yüksektedir. Kartın üstündekilerin yüksekliği tahmindir, "
        "rengi de öyle; pinler, sıralar ve kart çevresi ölçülmüştür."
    ),
    "Adafruit ADS1115 16-bit ADC (STEMMA QT)": (
        "Adafruit ADS1115 16 bit ADC (STEMMA QT)"
    ),
    "16-bit ADC with four inputs on I2C: 12 pins, rows 12.7 mm apart": (
        "I2C üzerinde dört girişli 16 bit ADC: 12 pin, sıralar arası 12,7 mm"
    ),
    "The board prints VIN on pin 1, 2 to 5 V, and A+ and A- on the analog header: those "
    "are AVDD and AGND, the chip's own supply through a ferrite bead from VIN and GND, so "
    "they carry the same voltage and the same ground. The four inputs read from 0 V up to "
    "VIN, no higher. The I2C address is 0x48, because the board holds ADDR low with a 10k "
    "resistor; the solder jumper on the board ties ADDR to VIN instead, which makes it "
    "0x49. SCL, SDA and ALRT each have a 10k pull-up to VIN on the board, and the two "
    "STEMMA QT sockets carry the same I2C as the header. An older revision of this board "
    "has one 10-pin header instead of these two rows: this is the STEMMA QT one. The "
    "height of what is on the board is an estimate, and so is its colour; the pins, the "
    "rows and the board outline are measured.": (
        "Kartta 1. pine VIN yazar, 2 ile 5 V; analog header'daki A+ ve A- ise AVDD ve "
        "AGND'dir: çipin VIN ve GND'den ferrit boncuk üzerinden beslenen kendi "
        "beslemesidir, yani aynı gerilimi ve aynı toprağı taşırlar. Dört giriş 0 V'tan "
        "VIN'e kadar okur, daha yükseğini okumaz. I2C adresi 0x48'dir, çünkü kart ADDR'yi "
        "10k dirençle düşük tutar; karttaki lehim köprüsü ADDR'yi bunun yerine VIN'e "
        "bağlar, bu da adresi 0x49 yapar. SCL, SDA ve ALRT'nin her birinin kartta VIN'e "
        "10k yukarı çekme direnci vardır, iki STEMMA QT soketi de header'la aynı I2C'yi "
        "taşır. Bu kartın eski bir sürümünde bu iki sıra yerine tek bir 10 pinli header "
        "vardır: bu, STEMMA QT olanıdır. Kartın üstündekilerin yüksekliği tahmindir, "
        "rengi de öyle; pinler, sıralar ve kart çevresi ölçülmüştür."
    ),
    "Eight I/O pins on I2C, address 0x20 to 0x27: ten pins along one edge, six along the "
    "other": (
        "I2C üzerinde sekiz G/Ç pini, adres 0x20 ile 0x27: bir kenarda on, öbüründe altı pin"
    ),
    "The long row is the expander's eight I/O pins, P7 first and P0 last, with the board's "
    "supply on one end and its ground on the other: the '+' is the same net as VIN and the "
    "'-' the same as GND, so the I/O pins can be fed from there. VIN takes the logic level "
    "of your controller, 3 to 5 V. SCL and SDA are level shifted, each with a 10k pull-up. "
    "INT is the IRQ output: it alerts you when an input pin changes. The address is 0x20; "
    "A0, A1 and A2 add 1, 2 and 4, A0 as a pin that goes to VIN and the three as solder "
    "jumpers on the back. The two STEMMA QT sockets carry the same I2C as the header. The "
    "height of what is on the board is an estimate, and so is its colour; the pins, the "
    "rows and the board outline are measured.": (
        "Uzun sıra genişleticinin sekiz G/Ç pinidir, P7 ilk, P0 son; kartın beslemesi bir "
        "uçta, toprağı öbür uçta durur: '+' VIN ile, '-' GND ile aynı net'tir, yani G/Ç "
        "pinleri oradan da beslenebilir. VIN, denetleyicinizin mantık seviyesini alır, 3 ile "
        "5 V. SCL ve SDA seviye kaydırılmıştır, her birinin 10k yukarı çekme direnci vardır. "
        "INT kesme (IRQ) çıkışıdır: bir giriş pini değişince sizi uyarır. Adres 0x20'dir; "
        "A0, A1 ve A2 sırasıyla 1, 2 ve 4 ekler, A0 VIN'e bağlanan bir pin olarak, öbür "
        "ikisi arkadaki lehim köprüleri olarak. İki STEMMA QT soketi de header'la aynı "
        "I2C'yi taşır. Kartın üstündekilerin yüksekliği tahmindir, rengi de öyle; pinler, "
        "sıralar ve kart çevresi ölçülmüştür."
    ),
    "Rotary encoder with a push switch and an RGB LED, on 0.1 inch pins: five along one "
    "edge, three along the other": (
        "Basmalı anahtarlı ve RGB LED'li döner kodlayıcı, 0,1 inç pinlerde: bir kenarda beş, "
        "öbüründe üç pin"
    ),
    "A, B and C are the encoder's contacts: C is the common one, and A and B each close to "
    "it in turn as the shaft turns, 24 pulses a turn, so give A and B pull-ups on your "
    "controller. SWITCH closes to COMMON when the shaft is pushed. RED, GREEN and BLUE are "
    "the three LEDs' cathodes, each against COMMON, the common anode of COM-15141 (its "
    "drawing marks pin 5 + and the colours' pins -), so COMMON goes to the supply: each "
    "colour needs its own resistor and lights when its pin is pulled to ground, and SWITCH "
    "reads high when pushed, so give it a pull-down. The encoder stands 25.3 mm above "
    "this board; the board is drawn on a female header 8.5 mm up, so set the seat if it is "
    "soldered in on its own pins. The red and green encoder (COM-15140) goes on the other "
    "side of this board, with other pins. The height of what is on the board is an "
    "estimate, and so is its colour; the pins, the rows and the board outline are "
    "measured.": (
        "A, B ve C kodlayıcının kontaklarıdır: C ortak olandır, A ve B mil döndükçe sırayla "
        "ona kapanır, turda 24 darbe; bu yüzden denetleyicinizde A ve B'ye yukarı çekme "
        "verin. SWITCH, mil basılınca COMMON'a kapanır. RED, GREEN ve BLUE üç LED'in "
        "katotlarıdır, her biri COMMON'a karşı; COMMON, COM-15141'in ortak anotudur "
        "(çizimi 5. pini + ve renklerin pinlerini - diye işaretler), yani COMMON beslemeye "
        "gider: her rengin kendi direnci olmalı ve renk, pini toprağa çekilince yanar; "
        "SWITCH de basılınca yüksek okur, bu yüzden ona aşağı çekme verin. Kodlayıcı bu kartın "
        "25,3 mm üstünde durur; kart 8,5 mm yukarıdaki dişi header üstünde çizilmiştir, "
        "kendi pinleriyle lehimlenecekse yüksekliği ona göre ayarlayın. Kırmızı-yeşil "
        "kodlayıcı (COM-15140) bu kartın öbür yüzüne, başka pinlerle takılır. Kartın "
        "üstündekilerin yüksekliği tahmindir, rengi de öyle; pinler, sıralar ve kart "
        "çevresi ölçülmüştür."
    ),
    "Adafruit CCS811 air quality sensor (on a header)": (
        "Adafruit CCS811 hava kalitesi sensörü (header üzerinde)"
    ),
    "Air quality (eCO2 and TVOC) sensor, on I2C. Its cable plugs into this 8-pin "
    "header: VIN 3V3 GND SDA SCL !WAKE !RST !INT from pin 1": (
        "I2C üzerinden hava kalitesi (eCO2 ve TVOC) sensörü. Kablosu bu 8 pinli "
        "header'a takılır: 1. pinden VIN 3V3 GND SDA SCL !WAKE !RST !INT"
    ),
    "VIN takes 3 to 5 V by the board's silkscreen: a 3.3 V regulator makes the chip's "
    "supply, and 3V3 is its output, not a second input. SDA and SCL go through level-"
    "shifting transistors, so the bus may run at VIN's level. !WAKE and !RST are held "
    "high by resistors on the board, each through a diode, so a pin pulling them low "
    "from outside works at either logic level. By the chip's datasheet !WAKE must be "
    "low while the chip talks on I2C, so wire it to GND or to a pin; pulling !RST low "
    "resets the chip. !INT comes straight from the chip and can stay unwired. Other "
    "CCS811 boards carry a different header, so compare the names printed on yours with"
    " these. Match each lead to the name printed beside the module's pins, not to its "
    "place: sellers' boards are not all wired in the same order.": (
        "VIN, kartın baskısına göre 3 ile 5 V alır: 3,3 V'luk bir regülatör çipin "
        "beslemesini üretir ve 3V3 onun çıkışıdır, ikinci bir giriş değildir. SDA ile "
        "SCL seviye çeviren transistörlerden geçer, bu yüzden hat VIN seviyesinde "
        "çalışabilir. !WAKE ile !RST kartın üzerindeki dirençlerle yüksek tutulur, her "
        "biri bir diyot üzerinden; böylece dışarıdan düşük çeken bir pin her iki mantık"
        " seviyesinde de çalışır. Çipin veri sayfasına göre çip I2C'de konuşurken !WAKE"
        " düşük olmalıdır, bu yüzden onu GND'ye ya da bir pine bağlayın; !RST'yi düşük "
        "çekmek çipi sıfırlar. !INT doğrudan çipten gelir ve boş kalabilir. Başka "
        "CCS811 kartlarının header'ı farklıdır: sizinkinin üzerinde yazan adları "
        "bunlarla karşılaştırın. Her kabloyu yerine göre değil, modülün pinlerinin "
        "yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla "
        "bağlanmamıştır."
    ),
    "Adafruit LSM6DS3 accelerometer and gyro (on a header)": (
        "Adafruit LSM6DS3 ivmeölçer ve jiroskop (header üzerinde)"
    ),
    "6-axis accelerometer and gyroscope, on I2C or SPI. Its cable plugs into this 9-pin"
    " header: VIN 3Vo GND SCL SDA DO CS I1 I2 from pin 1": (
        "I2C veya SPI üzerinden 6 eksenli ivmeölçer ve jiroskop. Kablosu bu 9 pinli "
        "header'a takılır: 1. pinden VIN 3Vo GND SCL SDA DO CS I1 I2"
    ),
    "VIN takes 3 to 5 V by the board's silkscreen: a 3.3 V regulator makes the chip's "
    "supply, and 3Vo is its output, not a second input. SCL and SDA go through level-"
    "shifting transistors, so the bus may run at VIN's level. CS is held high on the "
    "board through a diode, which leaves the chip on I2C: pull it low only to use SPI. "
    "DO is the chip's SDO and, on I2C, its address bit: the board holds it low for the "
    "0x6A the silkscreen gives, and the AD0 solder jumper ties it to 3.3 V for the "
    "other address. I1 and I2 are the interrupt outputs and can stay unwired. The "
    "board's second header, the chip's auxiliary I2C for a sensor hub, is not drawn "
    "here. Other LSM6DS3 boards carry a different header, so compare the names printed "
    "on yours with these. Match each lead to the name printed beside the module's pins,"
    " not to its place: sellers' boards are not all wired in the same order.": (
        "VIN, kartın baskısına göre 3 ile 5 V alır: 3,3 V'luk bir regülatör çipin "
        "beslemesini üretir ve 3Vo onun çıkışıdır, ikinci bir giriş değildir. SCL ile "
        "SDA seviye çeviren transistörlerden geçer, bu yüzden hat VIN seviyesinde "
        "çalışabilir. CS kartın üzerinde bir diyot üzerinden yüksek tutulur, bu da çipi"
        " I2C'de bırakır: yalnızca SPI kullanmak için düşük çekin. DO çipin SDO'sudur "
        "ve I2C'de adres bitidir: kart onu baskının verdiği 0x6A için düşük tutar, AD0 "
        "lehim köprüsü de öteki adres için 3,3 V'a bağlar. I1 ile I2 kesme çıkışlarıdır"
        " ve boş kalabilir. Kartın ikinci header'ı, çipin sensör merkezi için yardımcı "
        "I2C'si, burada çizilmemiştir. Başka LSM6DS3 kartlarının header'ı farklıdır: "
        "sizinkinin üzerinde yazan adları bunlarla karşılaştırın. Her kabloyu yerine "
        "göre değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların "
        "kartları aynı sırayla bağlanmamıştır."
    ),
    "Adafruit BNO055 orientation sensor (on a header)": (
        "Adafruit BNO055 yönelim sensörü (header üzerinde)"
    ),
    "9-axis orientation sensor with sensor fusion, on I2C. Its cable plugs into this "
    "6-pin header: Vin 3Vo GND SDA SCL RST from pin 1": (
        "I2C üzerinden sensör birleştirmeli 9 eksenli yönelim sensörü. Kablosu bu 6 "
        "pinli header'a takılır: 1. pinden Vin 3Vo GND SDA SCL RST"
    ),
    "Vin takes 3 to 5 V by the board's silkscreen: a 3.3 V regulator makes the chip's "
    "supply, and 3Vo is its output, not a second input. SDA and SCL go through level-"
    "shifting transistors and RST through a diode, which is what the silkscreen means "
    "by 5 V OK. The board's second header, PS0, PS1, INT and ADR, is not drawn here: "
    "the board holds all three inputs low, which is I2C at 0x28, and ADR tied to 3.3 V "
    "gives 0x29. Other BNO055 boards carry a different header, so compare the names "
    "printed on yours with these. Match each lead to the name printed beside the "
    "module's pins, not to its place: sellers' boards are not all wired in the same "
    "order.": (
        "Vin, kartın baskısına göre 3 ile 5 V alır: 3,3 V'luk bir regülatör çipin "
        "beslemesini üretir ve 3Vo onun çıkışıdır, ikinci bir giriş değildir. SDA ile "
        "SCL seviye çeviren transistörlerden, RST de bir diyottan geçer; baskıdaki 5 V "
        "OK bunu söyler. Kartın ikinci header'ı, PS0, PS1, INT ve ADR, burada "
        "çizilmemiştir: kart üç girişi de düşük tutar, bu da 0x28 adresinde I2C'dir; "
        "ADR'yi 3,3 V'a bağlamak 0x29 verir. Başka BNO055 kartlarının header'ı "
        "farklıdır: sizinkinin üzerinde yazan adları bunlarla karşılaştırın. Her "
        "kabloyu yerine göre değil, modülün pinlerinin yanında yazan ada göre bağlayın:"
        " satıcıların kartları aynı sırayla bağlanmamıştır."
    ),
    "Adafruit AS5600 magnetic angle sensor (on a header)": (
        "Adafruit AS5600 manyetik açı sensörü (header üzerinde)"
    ),
    "12-bit magnetic rotary position sensor, on I2C. Its cable plugs into this 6-pin "
    "header: VIN 3Vo GND SCL SDA OUT from pin 1": (
        "I2C üzerinden 12 bit manyetik dönme konumu sensörü. Kablosu bu 6 pinli "
        "header'a takılır: 1. pinden VIN 3Vo GND SCL SDA OUT"
    ),
    "VIN takes 3 to 5 V by the board's silkscreen: a 3.3 V regulator makes the chip's "
    "supply, and 3Vo is its output, not a second input. SCL and SDA go through level-"
    "shifting transistors, so the bus may run at VIN's level. OUT comes straight from "
    "the chip and is its analog or PWM output, as the chip is set up. The board ties "
    "the chip's DIR pin low with a closed solder jumper. Other AS5600 boards carry a "
    "different header, so compare the names printed on yours with these. Match each "
    "lead to the name printed beside the module's pins, not to its place: sellers' "
    "boards are not all wired in the same order.": (
        "VIN, kartın baskısına göre 3 ile 5 V alır: 3,3 V'luk bir regülatör çipin "
        "beslemesini üretir ve 3Vo onun çıkışıdır, ikinci bir giriş değildir. SCL ile "
        "SDA seviye çeviren transistörlerden geçer, bu yüzden hat VIN seviyesinde "
        "çalışabilir. OUT doğrudan çipten gelir ve çip nasıl ayarlandıysa analog ya da "
        "PWM çıkışıdır. Kart çipin DIR pinini kapalı bir lehim köprüsüyle düşük tutar. "
        "Başka AS5600 kartlarının header'ı farklıdır: sizinkinin üzerinde yazan adları "
        "bunlarla karşılaştırın. Her kabloyu yerine göre değil, modülün pinlerinin "
        "yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla "
        "bağlanmamıştır."
    ),
    "Adafruit QMC5883P magnetometer (on a header)": (
        "Adafruit QMC5883P manyetometre (header üzerinde)"
    ),
    "3-axis magnetometer (compass), on I2C. Its cable plugs into this 5-pin header: VIN"
    " 3Vo GND SCL SDA from pin 1": (
        "I2C üzerinden 3 eksenli manyetometre (pusula). Kablosu bu 5 pinli header'a "
        "takılır: 1. pinden VIN 3Vo GND SCL SDA"
    ),
    "VIN takes 3 to 5 V by the board's silkscreen: a 3.3 V regulator makes the chip's "
    "supply, and 3Vo is its output, not a second input. SCL and SDA go through level-"
    "shifting transistors, so the bus may run at VIN's level. The QMC5883P is not the "
    "QMC5883L or the HMC5883L: its I2C address is 0x2C by the silkscreen, so code "
    "written for those two will not find it. Other QMC5883P boards carry a different "
    "header, so compare the names printed on yours with these. Match each lead to the "
    "name printed beside the module's pins, not to its place: sellers' boards are not "
    "all wired in the same order.": (
        "VIN, kartın baskısına göre 3 ile 5 V alır: 3,3 V'luk bir regülatör çipin "
        "beslemesini üretir ve 3Vo onun çıkışıdır, ikinci bir giriş değildir. SCL ile "
        "SDA seviye çeviren transistörlerden geçer, bu yüzden hat VIN seviyesinde "
        "çalışabilir. QMC5883P, QMC5883L ya da HMC5883L değildir: baskıya göre I2C "
        "adresi 0x2C'dir, bu yüzden o ikisi için yazılmış kod onu bulamaz. Başka "
        "QMC5883P kartlarının header'ı farklıdır: sizinkinin üzerinde yazan adları "
        "bunlarla karşılaştırın. Her kabloyu yerine göre değil, modülün pinlerinin "
        "yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla "
        "bağlanmamıştır."
    ),
    "SparkFun TEMT6000 ambient light sensor (on a header)": (
        "SparkFun TEMT6000 ortam ışığı sensörü (header üzerinde)"
    ),
    "Analog ambient light sensor, a phototransistor with its resistor. Its cable plugs "
    "into this 3-pin header: VCC GND SIG from pin 1": (
        "Analog ortam ışığı sensörü, direnciyle birlikte bir fototransistör. Kablosu bu"
        " 3 pinli header'a takılır: 1. pinden VCC GND SIG"
    ),
    "The phototransistor's collector is on VCC and its emitter is SIG, with a 10k "
    "resistor from SIG to GND on the board, so SIG is a voltage that rises with the "
    "light, for an analog input. The board prints no supply range: read the one on the "
    "maker's page for the revision you hold. Other TEMT6000 boards carry a different "
    "header, so compare the names printed on yours with these. Match each lead to the "
    "name printed beside the module's pins, not to its place: sellers' boards are not "
    "all wired in the same order.": (
        "Fototransistörün kolektörü VCC'de, emiteri SIG'dedir; kartın üzerinde SIG'den "
        "GND'ye 10k bir direnç vardır. Böylece SIG, ışıkla birlikte yükselen bir "
        "gerilimdir ve bir analog girişe bağlanır. Kart bir besleme aralığı yazmaz: "
        "elinizdeki revizyon için üreticinin sayfasındakine bakın. Başka TEMT6000 "
        "kartlarının header'ı farklıdır: sizinkinin üzerinde yazan adları bunlarla "
        "karşılaştırın. Her kabloyu yerine göre değil, modülün pinlerinin yanında yazan"
        " ada göre bağlayın: satıcıların kartları aynı sırayla bağlanmamıştır."
    ),
    "Adafruit MAX98357 I2S amplifier (on a header)": (
        "Adafruit MAX98357 I2S yükselteç (header üzerinde)"
    ),
    "I2S class D mono amplifier, 3 W into 4 to 8 ohm. Its cable plugs into this 7-pin "
    "header: Vin GND SD GAIN DIN BCLK LRC from pin 1": (
        "I2S girişli, D sınıfı mono ses yükseltici, 4 ile 8 ohm'a 3 W. Kablosu bu 7 "
        "pinli header'a takılır: 1. pinden Vin GND SD GAIN DIN BCLK LRC"
    ),
    "Vin takes 2.5 to 5.5 V by the board's silkscreen and is the chip's supply itself, "
    "with no regulator between. SD is the chip's SD_MODE, held high through a 1 megohm "
    "resistor on the board, so left unwired the amplifier plays, as (L+R)/2 by the "
    "silkscreen; GAIN left open is the 9 dB the silkscreen gives as default. DIN, BCLK "
    "and LRC are the I2S data, bit clock and word select. The speaker goes to the "
    "board's 2-pin screw terminal, not drawn here: both of its terminals are driven by "
    "the chip, so neither goes to GND. Other MAX98357 boards carry a different header, "
    "so compare the names printed on yours with these. Match each lead to the name "
    "printed beside the module's pins, not to its place: sellers' boards are not all "
    "wired in the same order.": (
        "Vin, kartın baskısına göre 2,5 ile 5,5 V alır ve aradan regülatör geçmeden "
        "çipin beslemesinin kendisidir. SD çipin SD_MODE pinidir ve kartta 1 megohm'luk"
        " bir dirençle yüksek tutulur; bu yüzden boş bırakılırsa yükseltici çalışır ve "
        "baskıya göre (L+R)/2 çıkış verir. GAIN boş bırakılırsa baskının varsayılan "
        "diye yazdığı 9 dB olur. DIN, BCLK ve LRC I2S'in veri, bit saati ve kelime "
        "seçme hatlarıdır. Hoparlör kartın 2 pinli vidalı terminaline gider, burada "
        "çizilmemiştir: terminalin iki ucunu da çip sürer, bu yüzden hiçbiri GND'ye "
        "bağlanmaz. Başka MAX98357 kartlarının header'ı farklıdır: sizinkinin üzerinde "
        "yazan adları bunlarla karşılaştırın. Her kabloyu yerine göre değil, modülün "
        "pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla "
        "bağlanmamıştır."
    ),
    "Adafruit TMC2209 stepper driver (on a header)": (
        "Adafruit TMC2209 step motor sürücüsü (header üzerinde)"
    ),
    "Stepper motor driver with step and direction pins and a serial UART. Its cable "
    "plugs into this 10-pin header: VDD GND DIR STEP MS1 MS2 DIAG INDEX UART EN from "
    "pin 1": (
        "Adım ve yön pinli, seri UART'lı step motor sürücüsü. Kablosu bu 10 pinli "
        "header'a takılır: 1. pinden VDD GND DIR STEP MS1 MS2 DIAG INDEX UART EN"
    ),
    "VDD is the logic supply, 3 to 5 V by the silkscreen. The motor's supply, 5 to 29 V"
    " by the silkscreen, and the four coil outputs are on the board's 6-pin terminal, "
    "not drawn here: its ground and this header's GND must be joined. STEP and DIR move"
    " the motor; EN is the chip's enable, which the datasheet makes active low; MS1 and"
    " MS2 pick the microstep, 8, 16, 32 or 64 by the silkscreen. UART is the chip's "
    "single-wire serial, for the advanced settings. DIAG and INDEX are outputs from the"
    " chip and can stay unwired. The board's trimmer sets the current limit, 0 to 2 A "
    "by its silkscreen. Other TMC2209 boards carry a different header, so compare the "
    "names printed on yours with these. Match each lead to the name printed beside the "
    "module's pins, not to its place: sellers' boards are not all wired in the same "
    "order.": (
        "VDD mantık beslemesidir, baskıya göre 3 ile 5 V. Motorun beslemesi, baskıya "
        "göre 5 ile 29 V, ve dört bobin çıkışı kartın 6 pinli terminalindedir, burada "
        "çizilmemiştir: onun toprağı ile bu header'ın GND'si birleştirilmelidir. STEP "
        "ile DIR motoru döndürür; EN çipin etkinleştirme pinidir ve veri sayfasına göre"
        " düşükte etkindir; MS1 ile MS2 mikro adımı seçer, baskıya göre 8, 16, 32 ya da"
        " 64. UART çipin tek telli seri hattıdır, gelişmiş ayarlar içindir. DIAG ile "
        "INDEX çipten çıkan çıkışlardır ve boş kalabilir. Kartın trimeri akım sınırını "
        "ayarlar, baskıya göre 0 ile 2 A. Başka TMC2209 kartlarının header'ı farklıdır:"
        " sizinkinin üzerinde yazan adları bunlarla karşılaştırın. Her kabloyu yerine "
        "göre değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların "
        "kartları aynı sırayla bağlanmamıştır."
    ),
    "SparkFun AD8232 heart rate monitor (on a header)": (
        "SparkFun AD8232 kalp ritmi monitörü (header üzerinde)"
    ),
    "Single-lead ECG front end with an analog output. Its cable plugs into this 6-pin "
    "header: GND 3.3V OUTPUT LO- LO+ !SDN from pin 1": (
        "Analog çıkışlı, tek derivasyonlu EKG ön katı. Kablosu bu 6 pinli header'a "
        "takılır: 1. pinden GND 3.3V OUTPUT LO- LO+ !SDN"
    ),
    "3.3V feeds the chip directly, with no regulator on the board, and the AD8232 is a "
    "2.0 to 3.5 V part by its datasheet: never feed it 5 V. OUTPUT is the analog "
    "signal. LO- and LO+ are the leads-off detection outputs. !SDN is the shutdown pin,"
    " held high by a 10k resistor on the board, so left unwired the chip runs and "
    "pulling it low shuts it down. The electrodes, RL, LA and RA, go to the board's "
    "separate 3-pin header or its 3.5 mm jack, not drawn here. Other AD8232 boards "
    "carry a different header, so compare the names printed on yours with these. Match "
    "each lead to the name printed beside the module's pins, not to its place: sellers'"
    " boards are not all wired in the same order.": (
        "3.3V çipi doğrudan besler, kartta regülatör yoktur ve AD8232 veri sayfasına "
        "göre 2,0 ile 3,5 V'luk bir parçadır: ona asla 5 V vermeyin. OUTPUT analog "
        "sinyaldir. LO- ile LO+ elektrot kopma algılama çıkışlarıdır. !SDN kapatma "
        "pinidir ve kartta 10k bir dirençle yüksek tutulur; boş bırakılırsa çip "
        "çalışır, düşük çekmek onu kapatır. Elektrotlar, RL, LA ve RA, kartın ayrı 3 "
        "pinli header'ına ya da 3,5 mm jakına gider, burada çizilmemiştir. Başka AD8232"
        " kartlarının header'ı farklıdır: sizinkinin üzerinde yazan adları bunlarla "
        "karşılaştırın. Her kabloyu yerine göre değil, modülün pinlerinin yanında yazan"
        " ada göre bağlayın: satıcıların kartları aynı sırayla bağlanmamıştır."
    ),
    "Adafruit MPR121 capacitive touch sensor (on a header)": (
        "Adafruit MPR121 kapasitif dokunmatik sensör (header üzerinde)"
    ),
    "12-key capacitive touch sensor, on I2C. Its cable plugs into this 7-pin "
    "header: VIN 3Vo GND ADDR SDA SCL IRQ from pin 1": (
        "I2C üzerinden 12 tuşlu kapasitif dokunmatik sensör. Kablosu bu 7 pinli "
        "header'a takılır: 1. pinden VIN 3Vo GND ADDR SDA SCL IRQ"
    ),
    "VIN takes 3 to 5 V: a 3.3 V regulator makes the chip's supply, and 3Vo is "
    "its output (100 mA by Adafruit's page), not a second input. SDA and SCL go "
    "through level-shifting transistors with 10k pull-ups to VIN, so the bus "
    "idles at VIN's level. A 100k resistor holds ADDR low for the address "
    "0x5A; tying ADDR to 3Vo gives 0x5B, to SDA 0x5C and to SCL 0x5D, so leave "
    "it unwired for the default. IRQ is the chip's own 3.3 V line, pulled up "
    "by the board's LED and a 1k resistor: it goes low when a touch changes "
    "and stays low until the chip is read over I2C, so it can stay unwired. "
    "The electrodes are on the 13-pin header along the other edge, which this "
    "part does not have: wire them to your touch pads from the board's own "
    "header. Other MPR121 boards carry a different header, so compare the "
    "names printed on yours with these. Match each lead to the name printed beside the "
    "module's pins, not to its place: sellers' boards are not all wired in the same "
    "order.": (
        "VIN 3 ile 5 V alır: 3,3 V'luk bir regülatör çipin beslemesini üretir ve 3Vo "
        "onun çıkışıdır (Adafruit'in sayfasına göre 100 mA), ikinci bir giriş değildir. "
        "SDA ile SCL seviye çeviren transistörlerden ve VIN'e giden 10k'lık yukarı "
        "çekme dirençlerinden geçer, bu yüzden hat VIN seviyesinde bekler. 100k'lık bir "
        "direnç ADDR'yi düşük tutar ve adres 0x5A olur; ADDR'yi 3Vo'ya bağlarsanız "
        "0x5B, SDA'ya bağlarsanız 0x5C, SCL'ye bağlarsanız 0x5D olur, varsayılan için "
        "boş bırakın. IRQ çipin kendi 3,3 V hattıdır ve kartın LED'i ile 1k'lık bir "
        "dirençle yukarı çekilir: dokunma değişince düşer ve çip I2C'den okunana kadar "
        "düşük kalır, boş bırakılabilir. Elektrotlar karşı kenardaki 13 pinli header'da "
        "durur, bu parçada o yoktur: dokunma yüzeylerinizi kartın kendi header'ından "
        "bağlayın. Başka MPR121 kartlarının header'ı farklıdır: sizinkinin üzerinde "
        "yazan adları bunlarla karşılaştırın. Her kabloyu yerine göre değil, modülün "
        "pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla "
        "bağlanmamıştır."
    ),
    "HC-12 433 MHz serial radio module (on a header)": (
        "HC-12 433 MHz seri telsiz modülü (header üzerinde)"
    ),
    "433 MHz wireless serial module, about 1 km in the open. Its cable plugs into "
    "this 5-pin header: VCC GND RXD TXD SET from pin 1": (
        "Açık alanda yaklaşık 1 km menzilli 433 MHz kablosuz seri modül. Kablosu bu 5 "
        "pinli header'a takılır: 1. pinden VCC GND RXD TXD SET"
    ),
    "VCC takes 3.2 to 5.5 V and the supply has to give at least 200 mA while "
    "the module transmits: the manual says that above 4.5 V a 1N4007 diode in "
    "series with VCC keeps the module's own regulator cool. TXD goes to the "
    "controller's RX and RXD to its TX. The manuals disagree on RXD's level: "
    "V2.4 says 3.3 V TTL and V2.6 says 3.3 to 5 V, so from a 5 V board's TX "
    "bring it down through a divider of 1k and 2k unless the manual for your "
    "revision says otherwise. SET has a 10k pull-up inside: leave it unwired to "
    "send and receive, and pull it low to give the module AT commands. Other "
    "HC-12 boards carry a different header, so compare the names printed on "
    "yours with these. Match each lead to the name printed beside the "
    "module's pins, not to its place: sellers' boards are not all wired in the same "
    "order.": (
        "VCC 3,2 ile 5,5 V alır ve modül gönderirken besleme en az 200 mA vermelidir: "
        "kılavuza göre 4,5 V'un üzerinde VCC'ye seri bir 1N4007 diyot modülün kendi "
        "regülatörünü serin tutar. TXD denetleyicinin RX'ine, RXD de TX'ine gider. "
        "Kılavuzlar RXD'nin seviyesinde ayrılır: V2.4 3,3 V TTL der, V2.6 3,3 ile 5 V "
        "der; bu yüzden 5 V'luk bir kartın TX'inden, sizin sürümünüzün kılavuzu başka "
        "bir şey demiyorsa, 1k ve 2k'lık bir bölücüyle düşürün. SET'in içinde 10k'lık "
        "bir yukarı çekme vardır: göndermek ve almak için boş bırakın, modüle AT "
        "komutu vermek için düşük çekin. Başka HC-12 kartlarının header'ı farklıdır: "
        "sizinkinin üzerinde yazan adları bunlarla karşılaştırın. Her kabloyu yerine "
        "göre değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların "
        "kartları aynı sırayla bağlanmamıştır."
    ),
    "HC-05 Bluetooth module, ZS-040 (on a header)": (
        "HC-05 Bluetooth modülü, ZS-040 (header üzerinde)"
    ),
    "Bluetooth serial module, master or slave, 3.3 V logic. Its cable plugs into this "
    "6-pin header: STATE RXD TXD GND VCC EN from pin 1": (
        "Ana ya da bağımlı çalışan, 3,3 V mantıklı Bluetooth seri modülü. Kablosu bu 6 pinli "
        "header'a takılır: 1. pinden STATE RXD TXD GND VCC EN"
    ),
    "TXD goes to the controller's RX and RXD to its TX. RXD is 3.3 V logic: from a 5 V "
    "board's TX, bring it down through a divider of 1k and 2k. EN and STATE can be left "
    "unwired. Match each lead to the name printed beside the module's pins, not to its "
    "place: sellers' boards are not all wired in the same order.": (
        "TXD denetleyicinin RX'ine, RXD de TX'ine gider. RXD 3,3 V mantıktır: 5 V'luk bir "
        "kartın TX'inden 1k ve 2k'lık bir bölücüyle düşürün. EN ve STATE boş bırakılabilir. "
        "Her kabloyu yerine göre değil, modülün pinlerinin yanında yazan ada göre bağlayın: "
        "satıcıların kartları aynı sırayla bağlanmamıştır."
    ),
    "HC-06 Bluetooth module (on a header)": (
        "HC-06 Bluetooth modülü (header üzerinde)"
    ),
    "Bluetooth serial module, slave only, 3.3 V logic. Its cable plugs into this 4-pin "
    "header: VCC GND TXD RXD from pin 1": (
        "Yalnızca bağımlı çalışan, 3,3 V mantıklı Bluetooth seri modülü. Kablosu bu 4 pinli "
        "header'a takılır: 1. pinden VCC GND TXD RXD"
    ),
    "TXD goes to the controller's RX and RXD to its TX. RXD is 3.3 V logic: from a 5 V "
    "board's TX, bring it down through a divider of 1k and 2k. Match each lead to the "
    "name printed beside the module's pins, not to its place: sellers' boards are not all "
    "wired in the same order.": (
        "TXD denetleyicinin RX'ine, RXD de TX'ine gider. RXD 3,3 V mantıktır: 5 V'luk bir "
        "kartın TX'inden 1k ve 2k'lık bir bölücüyle düşürün. Her kabloyu yerine göre değil, "
        "modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı "
        "sırayla bağlanmamıştır."
    ),
    "FTDI / USB-serial basic board (on a header)": (
        "FTDI / USB-seri temel kart (header üzerinde)"
    ),
    "USB to serial adapter for programming and logging. Its cable plugs into this 6-pin"
    " header: GND CTS VCC TXO RXI DTR from pin 1": (
        "Programlama ve kayıt için USB - seri adaptör. Kablosu bu 6 pinli header'a "
        "takılır: 1. pinden GND CTS VCC TXO RXI DTR"
    ),
    "TXO goes to the controller's RX and RXI to its TX. Pick 3.3 V or 5 V on the "
    "board's jumper before it is plugged into the target, and DTR goes to the target's "
    "reset through a 100 nF capacitor. Match each lead to the name printed beside the "
    "module's pins, not to its place: sellers' boards are not all wired in the same "
    "order.": (
        "TXO denetleyicinin RX'ine, RXI de TX'ine gider. Hedefe takmadan önce kartın "
        "jumper'ıyla 3,3 V ya da 5 V seçin; DTR hedefin reset ucuna 100 nF'lık bir "
        "kondansatörle gider. Her kabloyu yerine göre değil, modülün pinlerinin yanında"
        " yazan ada göre bağlayın: satıcıların kartları aynı sırayla bağlanmamıştır."
    ),
    "PCA9685 16-channel PWM driver (on a header)": (
        "PCA9685 16 kanallı PWM sürücü (header üzerinde)"
    ),
    "16-channel 12-bit PWM driver on I2C, for servos and LEDs. Its cable plugs into "
    "this 6-pin header: V+ VCC SDA SCL OE GND from pin 1": (
        "Servolar ve LED'ler için I2C üzerinden 16 kanallı, 12 bit PWM sürücü. Kablosu "
        "bu 6 pinli header'a takılır: 1. pinden V+ VCC SDA SCL OE GND"
    ),
    "V+ is the servo supply and is not the chip's VCC: bring each from its own source, "
    "with the grounds joined. OE enables the outputs when low and a 10k on the board "
    "holds it low, so it can be left unwired. The servo plugs are on the board's 16 "
    "channel headers, not on this one. Match each lead to the name printed beside the "
    "module's pins, not to its place: sellers' boards are not all wired in the same "
    "order.": (
        "V+ servo beslemesidir ve çipin VCC'si değildir: her birini kendi kaynağından "
        "getirin, topraklar birleşik olsun. OE düşükken çıkışları açar ve kartın "
        "üzerindeki bir 10k onu düşük tutar, bu yüzden boş bırakılabilir. Servo fişleri"
        " bu header'da değil, kartın 16 kanal header'ındadır. Her kabloyu yerine göre "
        "değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların "
        "kartları aynı sırayla bağlanmamıştır."
    ),
    "SparkFun HX711 load cell amplifier": (
        "SparkFun HX711 yük hücresi yükselteci"
    ),
    "24-bit ADC for a load cell, two 1 x 5 headers 27.94 mm apart": (
        "Yük hücresi için 24 bit ADC, 27,94 mm arayla iki adet 1 x 5 header"
    ),
    "The load cell goes to A+ and A-, a second one to the 2-pin B+ and B- header, which"
    " is off the pin grid. AVDD is made on the board from VCC and brought out for the "
    "bridge; VCC and VDD are both inputs, so feed them from one supply. The green HX711"
    " boards sold under the same name carry a different header, so compare the names "
    "printed on the board with these before using it. The height of what is on the "
    "board is an estimate, and so is its colour; the pins, the rows and the board "
    "outline are measured.": (
        "Yük hücresi A+ ve A-'ye, ikincisi ise ızgaranın dışındaki 2 pinli B+ ve B- "
        "header'ına gider. AVDD kartın üzerinde VCC'den üretilir ve köprü için dışarı "
        "çıkarılır; VCC ile VDD ikisi de girişlerdir, bu yüzden ikisini aynı kaynaktan "
        "besleyin. Aynı adla satılan yeşil HX711 kartlarının header'ı farklıdır: "
        "kullanmadan önce kartın üzerinde yazan adları bunlarla karşılaştırın. Kartın "
        "üzerindekilerin yüksekliği ve rengi tahmindir; pinler, sıralar ve kart "
        "çerçevesi ölçülmüştür."
    ),
    "Adafruit 2.8 in TFT touch breakout, ILI9341 (on a header)": (
        "Adafruit 2,8 inç TFT dokunmatik kart, ILI9341 (header üzerinde)"
    ),
    "2.8 inch colour TFT, 240 x 320, with a resistive touchscreen and a microSD socket,"
    " on SPI. Its cable plugs into this 20-pin header: GND Vin 3Vo CLK MISO MOSI CS D/C"
    " RST Lite Y+ X+ Y- X- IM3 IM2 IM1 IM0 CCS CD from pin 1": (
        "Dirençli dokunmatik ekranlı ve microSD yuvalı, SPI üzerinden 240 x 320, 2,8 "
        "inç renkli TFT. Kablosu bu 20 pinli header'a takılır: 1. pinden GND Vin 3Vo "
        "CLK MISO MOSI CS D/C RST Lite Y+ X+ Y- X- IM3 IM2 IM1 IM0 CCS CD"
    ),
    "Vin takes 3 to 5 V and a 3.3 V regulator on the board makes 3Vo, which is an "
    "output and not a second supply. CS, D/C, CLK, RST, MOSI and CCS go through "
    "74LVC245 level shifters on the board, so 3.3 V and 5 V logic both do; MISO is a "
    "3.3 V output. Lite is the base of the backlight's transistor: high lights it, and "
    "tying it to Vin keeps it lit. X+, Y+, X- and Y- are the resistive touchscreen's "
    "four wires, and CCS and CD the microSD socket's chip select and card detect, which"
    " share CLK, MISO and MOSI. IM0 to IM3 are the controller's interface-mode inputs, "
    "set by the solder jumpers beside them; the board's silkscreen says to close IM1, "
    "IM2 and IM3 for SPI. Other ILI9341 modules sold as 2.8 inch SPI carry a shorter "
    "header with other names, so compare the names printed on the board with these "
    "before using it. Match each lead to the name printed beside the module's pins, not"
    " to its place: sellers' boards are not all wired in the same order.": (
        "Vin 3 ile 5 V alır, kartın üzerindeki 3,3 V'luk regülatör 3Vo'yu üretir; 3Vo "
        "bir çıkıştır, ikinci bir besleme girişi değildir. CS, D/C, CLK, RST, MOSI ve "
        "CCS kartın üzerindeki 74LVC245 seviye çeviricilerinden geçer, bu yüzden hem "
        "3,3 V hem 5 V mantık olur; MISO 3,3 V'luk bir çıkıştır. Lite arka ışığın "
        "transistörünün beyzidir: yüksek olunca yanar, Vin'e bağlarsanız hep yanık "
        "kalır. X+, Y+, X- ve Y- dirençli dokunmatik ekranın dört teli, CCS ile CD de "
        "microSD yuvasının çip seçimi ve kart algılamasıdır; ikisi de CLK, MISO ve "
        "MOSI'yi paylaşır. IM0 ile IM3 denetleyicinin arayüz kipi girişleridir ve "
        "yanlarındaki lehim köprüleriyle ayarlanır; kartın baskısı SPI için IM1, IM2 ve"
        " IM3'ün kapatılmasını söyler. 2,8 inç SPI diye satılan başka ILI9341 "
        "modüllerinin header'ı daha kısadır ve adları farklıdır: kullanmadan önce "
        "kartın üzerinde yazan adları bunlarla karşılaştırın. Her kabloyu yerine göre "
        "değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların "
        "kartları aynı sırayla bağlanmamıştır."
    ),
    "MAX485 RS-485 module (on a header)": (
        "MAX485 RS-485 modülü (header üzerinde)"
    ),
    "TTL to RS-485 transceiver module, 5 V. Its cable plugs into this 8-pin header: RO RE "
    "DE DI VCC B A GND from pin 1": (
        "5 V'luk TTL'den RS-485'e alıcı-verici modülü. Kablosu bu 8 pinli header'a takılır: "
        "1. pinden RO RE DE DI VCC B A GND"
    ),
    "RE is on when low and DE when high: join them and drive both from one pin to switch "
    "between listening and sending. A and B are the bus, on the module's screw terminal "
    "too: A goes to A and B to B along it. Match each lead to the name printed beside the "
    "module's pins, not to its place: sellers' boards are not all wired in the same "
    "order.": (
        "RE düşükken, DE yüksekken açıktır: ikisini birleştirip tek pinden sürün, böylece "
        "dinleme ile gönderme arasında geçiş yapılır. A ve B hattır, modülün vidalı "
        "klemensinde de vardır: hat boyunca A A'ya, B B'ye gider. Her kabloyu yerine göre "
        "değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı "
        "sırayla bağlanmamıştır."
    ),
    "GY-BMP280 pressure sensor module (on a header)": (
        "GY-BMP280 basınç sensörü modülü (header üzerinde)"
    ),
    "BMP280 pressure and temperature sensor, I2C or SPI, 3.3 V only. Its cable plugs into "
    "this 6-pin header: VCC GND SCL SDA CSB SDO from pin 1": (
        "I2C ya da SPI ile çalışan, yalnızca 3,3 V'luk BMP280 basınç ve sıcaklık sensörü. "
        "Kablosu bu 6 pinli header'a takılır: 1. pinden VCC GND SCL SDA CSB SDO"
    ),
    "It has no regulator: 3.3 V only. For I2C leave CSB unwired; its address is 0x76 with "
    "SDO unwired, 0x77 with SDO to VCC. Match each lead to the name printed beside the "
    "module's pins, not to its place: sellers' boards are not all wired in the same "
    "order.": (
        "Regülatörü yoktur: yalnızca 3,3 V. I2C için CSB'yi boş bırakın; adresi SDO boşken "
        "0x76, SDO VCC'ye bağlıyken 0x77'dir. Her kabloyu yerine göre değil, modülün "
        "pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla "
        "bağlanmamıştır."
    ),
    "GY-BME280 sensor module, 4-pin (on a header)": (
        "GY-BME280 sensör modülü, 4 pinli (header üzerinde)"
    ),
    "BME280 pressure, humidity and temperature sensor on I2C, with a 3.3 V regulator for "
    "3.3 or 5 V. Its cable plugs into this 4-pin header: VIN GND SCL SDA from pin 1": (
        "I2C ile çalışan BME280 basınç, nem ve sıcaklık sensörü; 3,3 V regülatörü sayesinde "
        "3,3 ya da 5 V ile beslenir. Kablosu bu 4 pinli header'a takılır: 1. pinden VIN GND "
        "SCL SDA"
    ),
    "The six-pin GY-BME280-3.3 is another board, with no regulator: check which one you "
    "have before giving it 5 V. Match each lead to the name printed beside the module's "
    "pins, not to its place: sellers' boards are not all wired in the same order.": (
        "Altı pinli GY-BME280-3.3 başka bir karttır ve regülatörü yoktur: 5 V vermeden önce "
        "hangisine sahip olduğunuzu kontrol edin. Her kabloyu yerine göre değil, modülün "
        "pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla "
        "bağlanmamıştır."
    ),
    "GY-BME280-3.3 sensor module, 6-pin (on a header)": (
        "GY-BME280-3.3 sensör modülü, 6 pinli (header üzerinde)"
    ),
    "BME280 pressure, humidity and temperature sensor, I2C or SPI, 3.3 V only. Its cable "
    "plugs into this 6-pin header: VCC GND SCL SDA CSB SDO from pin 1": (
        "I2C ya da SPI ile çalışan, yalnızca 3,3 V'luk BME280 basınç, nem ve sıcaklık "
        "sensörü. Kablosu bu 6 pinli header'a takılır: 1. pinden VCC GND SCL SDA CSB SDO"
    ),
    "It has no regulator: 3.3 V only. For I2C tie CSB to VCC; its address is 0x76 with "
    "SDO to GND, 0x77 with SDO to VCC. Match each lead to the name printed beside the "
    "module's pins, not to its place: sellers' boards are not all wired in the same "
    "order.": (
        "Regülatörü yoktur: yalnızca 3,3 V. I2C için CSB'yi VCC'ye bağlayın; adresi SDO "
        "GND'ye bağlıyken 0x76, VCC'ye bağlıyken 0x77'dir. Her kabloyu yerine göre değil, "
        "modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı "
        "sırayla bağlanmamıştır."
    ),
    "2-channel 5 V relay module (on a header)": "2 kanallı 5 V röle modülü (header üzerinde)",
    "4-channel 5 V relay module (on a header)": "4 kanallı 5 V röle modülü (header üzerinde)",
    "Two Songle SRD-05VDC relays with their drivers on one module. Its cable plugs into this 4-pin header: GND IN1 IN2 VCC from pin 1": "Tek modül üzerinde iki Songle SRD-05VDC rölesi ve sürücüleri. Kablosu bu 4 pinli header'a takılır: 1. pinden GND IN1 IN2 VCC",
    "Four Songle SRD-05VDC relays with their drivers on one module. Its cable plugs into this 6-pin header: GND IN1 IN2 IN3 IN4 VCC from pin 1": "Tek modül üzerinde dört Songle SRD-05VDC rölesi ve sürücüleri. Kablosu bu 6 pinli header'a takılır: 1. pinden GND IN1 IN2 IN3 IN4 VCC",
    "A relay switches on when its IN is pulled LOW. Leave the jumper between VCC and JD-VCC (or RY-VCC) in, or its relays get no power. Each relay that is on takes about 70 mA: more than two are too much for the small regulator on a controller that runs from a battery or an adapter, so give them 5 V of their own there. What the relays switch goes to the module's own screw terminals. Match each lead to the name printed beside the module's pins, not to its place: sellers' boards are not all wired in the same order.": "Bir röle, IN girişi LOW'a çekilince çalışır. VCC ile JD-VCC (veya RY-VCC) arasındaki jumper'ı yerinde bırakın, yoksa röleler beslenmez. Çalışan her röle yaklaşık 70 mA çeker: ikiden fazlası, pille veya adaptörle çalışan bir denetleyicinin üzerindeki küçük regülatöre fazla gelir; orada rölelere ayrı bir 5 V verin. Rölelerin anahtarladığı şey modülün kendi vidalı klemenslerine bağlanır. Her kabloyu yerine göre değil, modülün pinlerinin yanında yazan ada göre eşleştirin: satıcıların kartlarında sıra hep aynı değildir.",
    "IRF520 MOSFET module (on a header)": "IRF520 MOSFET modülü (header üzerinde)",
    "An N-channel MOSFET that switches what runs on DC, up to 24 V. Its cable plugs into this 3-pin header: SIG VCC GND from pin 1": "DC ile çalışan şeyleri 24 V'a kadar açıp kapatan N kanallı bir MOSFET. Kablosu bu 3 pinli header'a takılır: 1. pinden SIG VCC GND",
    "What it switches goes on its own screw terminals, away from the board: the supply on VIN and GND, the load on V+ and V-. SIG goes straight to the gate of an IRF520N, which its maker rates at 10 V there: from a 5 V pin it is good for a small motor or a strip of LEDs, and from a 3.3 V pin it may hardly switch on at all. On many of these boards VCC is joined to nothing. A motor, a pump or a solenoid on it needs a diode across it. Match each lead to the name printed beside the module's pins, not to its place: sellers' boards are not all wired in the same order.": "Anahtarladığı şey kartın dışında, modülün kendi vidalı klemenslerine bağlanır: besleme VIN ile GND'ye, yük V+ ile V-'ye. SIG doğrudan bir IRF520N'nin geytine gider; üreticisi orası için 10 V verir: 5 V'luk bir pinle küçük bir motoru veya bir LED şeridi sürmeye yeter, 3,3 V'luk bir pinle ise neredeyse hiç açılmayabilir. Bu kartların çoğunda VCC hiçbir yere bağlı değildir. Üzerindeki motor, pompa veya solenoid, uçları arasında bir diyot ister. Her kabloyu yerine göre değil, modülün pinlerinin yanında yazan ada göre eşleştirin: satıcıların kartlarında sıra hep aynı değildir.",
    "1-channel 5 V relay module (on a header)": (
        "1 kanallı 5 V röle modülü (header üzerinde)"
    ),
    "A Songle SRD-05VDC relay and its driver on a small module. Its cable plugs into this 3-pin "
    "header: VCC GND IN from pin 1": (
        "Küçük bir modül üzerinde Songle SRD-05VDC rölesi ve sürücüsü. Kablosu bu 3 pinli "
        "header'a takılır: 1. pinden VCC GND IN"
    ),
    "Most of these boards switch on when IN is pulled LOW. What the relay switches goes "
    "to the module's own screw terminals, not to the perfboard. Mains there needs proper "
    "insulation and spacing and is not a perfboard job. Match each lead to the name "
    "printed beside the module's pins, not to its place: sellers' boards are not all "
    "wired in the same order.": (
        "Bu kartların çoğu IN düşük çekildiğinde çeker. Rölenin anahtarladığı hat perfboard'a "
        "değil, modülün kendi vidalı klemenslerine gider. Orada şebeke gerilimi uygun yalıtım "
        "ve aralık ister; bu bir perfboard işi değildir. Her kabloyu yerine göre "
        "değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı "
        "sırayla bağlanmamıştır."
    ),
    "A 2.50 mm wire-to-board header for a crimped JST XH plug, from above. On a 2.54 mm "
    "board it goes in up to 4 pins": (
        "Sıkma uçlu JST XH fiş için 2,50 mm aralıklı, kablo-kart başlığı; fiş üstten "
        "takılır. 2,54 mm'lik bir karta 4 pine kadar oturur"
    ),
    "A 2.50 mm wire-to-board header for a crimped JST XH plug, from the side. On a 2.54 "
    "mm board it goes in up to 4 pins": (
        "Sıkma uçlu JST XH fiş için 2,50 mm aralıklı, kablo-kart başlığı; fiş yandan "
        "takılır. 2,54 mm'lik bir karta 4 pine kadar oturur"
    ),
    "Its pins are 2.50 mm apart and the holes 2.54: press it in square and solder the "
    "two end pins first. The plug goes in one way round, so turned half round its first "
    "wire lands on the last pin.": (
        "Pinleri 2,50 mm, delikler 2,54 mm arayla: dik bastırın ve önce iki uçtaki pini "
        "lehimleyin. Fiş tek yönde takılır, bu yüzden ters çevrilirse ilk kablosu son pine "
        "gelir."
    ),
    "A 2.54 mm wire-to-board header for a crimped Molex KK 254 or KF2510 plug, from "
    "above": (
        "Sıkma uçlu Molex KK 254 ya da KF2510 fiş için 2,54 mm aralıklı, kablo-kart "
        "başlığı; fiş üstten takılır"
    ),
    "KF2510 headers are KK 254 clones and take the same plugs. The plug goes in one way "
    "round, so turned half round its first wire lands on the last pin.": (
        "KF2510 başlıklar KK 254 kopyalarıdır ve aynı fişleri alır. Fiş tek yönde takılır, "
        "bu yüzden ters çevrilirse ilk kablosu son pine gelir."
    ),
    **{f"Female header, 1x{n}": f"Dişi pin başlığı, 1x{n}" for n in (3, 4, 6, 8)},
    **{f"Right-angle pin header, 1x{n}": f"90° pin başlığı, 1x{n}" for n in (3, 4, 6)},
    **{f"Right-angle female header, 1x{n}": f"90° dişi pin başlığı, 1x{n}" for n in (4, 6)},
    "A 2.54 mm female header strip, 8.5 mm tall, that a module's pins or a jumper's plug go "
    "into": (
        "Bir modülün pinlerinin ya da bir jumper fişinin takıldığı, 2,54 mm aralıklı, 8,5 mm "
        "yüksekliğinde dişi pin başlığı şeridi"
    ),
    "A 2.54 mm right-angle pin header: its pins lie flat and point off the board, so a "
    "cable's plug goes on from the side. It belongs on an edge": (
        "2,54 mm aralıklı 90° pin başlığı: pinleri yatık durur ve kartın dışına bakar, böylece "
        "kablonun fişi yandan takılır. Yeri kartın kenarıdır"
    ),
    "A 2.54 mm right-angle female header: its openings face off the board, so a module or a "
    "plug goes in from the side. It belongs on an edge": (
        "2,54 mm aralıklı 90° dişi pin başlığı: ağızları kartın dışına bakar, böylece bir modül "
        "ya da fiş yandan takılır. Yeri kartın kenarıdır"
    ),
    "JST XH connector, 2-pin, top entry": (
        "JST XH konnektör, 2 pinli, üstten girişli"
    ),
    "JST XH connector, 2-pin, side entry": (
        "JST XH konnektör, 2 pinli, yandan girişli"
    ),
    "JST XH connector, 3-pin, top entry": (
        "JST XH konnektör, 3 pinli, üstten girişli"
    ),
    "JST XH connector, 3-pin, side entry": (
        "JST XH konnektör, 3 pinli, yandan girişli"
    ),
    "JST XH connector, 4-pin, top entry": (
        "JST XH konnektör, 4 pinli, üstten girişli"
    ),
    "JST XH connector, 4-pin, side entry": (
        "JST XH konnektör, 4 pinli, yandan girişli"
    ),
    "Molex KK 254 connector, 2-pin": (
        "Molex KK 254 konnektör, 2 pinli"
    ),
    "Molex KK 254 connector, 3-pin": (
        "Molex KK 254 konnektör, 3 pinli"
    ),
    "Molex KK 254 connector, 4-pin": (
        "Molex KK 254 konnektör, 4 pinli"
    ),
    "Molex KK 254 connector, 5-pin": (
        "Molex KK 254 konnektör, 5 pinli"
    ),
    "Molex KK 254 connector, 6-pin": (
        "Molex KK 254 konnektör, 6 pinli"
    ),
    "Molex KK 254 connector, 8-pin": (
        "Molex KK 254 konnektör, 8 pinli"
    ),
    "A wire is drawn, not added: press C, then click the two pins it joins.": (
        "Tel eklenmez, çizilir: C'ye basın, sonra birleştireceği iki pine tıklayın."
    ),
    "A chip's socket is not a part of its own: add the chip, and the build guide says when to "
    "fit its socket.": (
        "Entegre soketi ayrı bir parça değildir: entegreyi ekleyin, montaj rehberi soketin ne "
        "zaman takılacağını söyler."
    ),
    "JST PH is 2.0 mm a pin and does not go into a 0.1 in board's holes. A JST XH (2.5 "
    "mm) does, up to 4 pins.": (
        "JST PH 2,0 mm aralıklıdır ve 0,1 inçlik bir kartın deliklerine oturmaz. JST XH "
        "(2,5 mm) 4 pine kadar oturur."
    ),
    "JST ZH is 1.5 mm a pin and does not go into a 0.1 in board's holes. A JST XH (2.5 "
    "mm) does, up to 4 pins.": (
        "JST ZH 1,5 mm aralıklıdır ve 0,1 inçlik bir kartın deliklerine oturmaz. JST XH "
        "(2,5 mm) 4 pine kadar oturur."
    ),
    "JST SH is 1.0 mm a pin, a surface-mount part that does not go into a 0.1 in "
    "board's holes. A JST XH (2.5 mm) does, up to 4 pins.": (
        "JST SH 1,0 mm aralıklı, yüzey montajlı bir parçadır ve 0,1 inçlik bir kartın "
        "deliklerine oturmaz. JST XH (2,5 mm) 4 pine kadar oturur."
    ),
    "JST VH is 3.96 mm a pin, which no row of 0.1 in holes matches. For power, a 5.08 "
    "mm screw terminal or a JST XH does the job.": (
        "JST VH 3,96 mm aralıklıdır; 0,1 inçlik deliklerin hiçbir sırası buna denk gelmez. "
        "Güç için 5,08 mm'lik bir vidalı klemens ya da JST XH aynı işi görür."
    ),
    "Micro SD card module (on a header)": "Micro SD kart modülü (header üzerinde)",
    "Micro SD card socket on SPI, with a 3.3 V regulator. Its cable plugs into this 6-pin "
    "header: GND VCC MISO MOSI SCK CS from pin 1": (
        "SPI üzerinden çalışan, 3,3 V regülatörlü micro SD kart yuvası. Kablosu bu 6 pinli "
        "header'a takılır: 1. pinden GND VCC MISO MOSI SCK CS"
    ),
    "Its MISO is driven even when CS is high, so it shares the SPI bus badly with other parts. "
    "Match each lead to the name printed beside the module's pins, not to its place: sellers' "
    "boards are not all wired in the same order.": (
        "MISO'su CS yüksekken bile sürülür; bu yüzden SPI hattını başka parçalarla iyi "
        "paylaşamaz. Her kabloyu yerine göre değil, modülün pinlerinin yanında yazan ada göre "
        "bağlayın: satıcıların kartları aynı sırayla bağlanmamıştır."
    ),
    "A hobby servo such as the SG90. Its cable plugs into this 3-pin header: PWM + - from "
    "pin 1": (
        "SG90 gibi bir hobi servosu. Kablosu bu 3 pinli header'a takılır: 1. pinden PWM + -"
    ),
    "Turned round, PWM and - swap and the servo does nothing. Feed it from its own 5 V, "
    "not from a board's regulator pin.": (
        "Ters takılırsa PWM ile - yer değiştirir ve servo hiçbir şey yapmaz. Servoyu bir "
        "kartın regülatör pininden değil, kendi 5 V'undan besleyin."
    ),
    "Active buzzer 12 mm": "Aktif buzzer 12 mm",
    "Beeps on DC, 12 mm across and 9.5 mm tall, legs 7.6 mm apart": (
        "DC verilince öter, 12 mm çapında ve 9,5 mm yüksekliğinde, bacaklar arası 7,6 mm"
    ),
    "An ACTIVE buzzer is sealed underneath; a PASSIVE one shows its board there and "
    "needs a tone, not DC. The longer leg, under the + on top, is +.": (
        "AKTİF buzzer'ın altı kapalıdır; PASİF olanın altında kartı görünür ve DC değil "
        "bir ton ister. Üstteki + işaretinin altındaki uzun bacak +'dır."
    ),
    "Momentary push button, legs 6.5 x 4.5 mm": (
        "Basılı tutulduğunda kapanan buton, bacaklar arası 6,5 × 4,5 mm"
    ),
    "Momentary push button, legs 12.5 x 5.0 mm": (
        "Basılı tutulduğunda kapanan buton, bacaklar arası 12,5 × 5,0 mm"
    ),
    "The two legs on one side are the switched pair; the two straight across are "
    "one strip. A meter on continuity says which: across reads shut before the "
    "button is pressed.": (
        "Aynı yandaki iki bacak butonun açıp kapadığı çifttir; tam karşıdaki iki bacak "
        "tek bir metal şerittir. Süreklilik ölçen bir multimetre hangisi olduğunu "
        "söyler: karşılıklı bacaklar butona basmadan da kısa devre okur."
    ),
    "Dual op-amp, single supply": "Çift op-amp, tek besleme",
    "Dual comparator, open-collector outputs": "Çift karşılaştırıcı, açık kolektör çıkışlı",
    "High-speed optocoupler, 10 Mbit/s": "Yüksek hızlı optokuplör, 10 Mbit/s",
    "Optocoupler, transistor output": "Optokuplör, transistör çıkışlı",
    "3-pin sensor board (S + -), on a header": "3 pinli sensör kartı (S + -), header üzerinde",
    "The small three-pin KY boards of a sensor kit: one signal pin, supply and ground. "
    "Its cable plugs into this 3-pin header: S + - from pin 1": (
        "Bir sensör kitinin küçük üç pinli KY kartları: bir sinyal pini, besleme ve "
        "toprak. Kablosu bu 3 pinli header'a takılır: 1. pinden S + -"
    ),
    "The manual numbers some of these boards S + - and others - + S, the same three pins "
    "from the other end, so a board plugged straight into a header must match its "
    "silkscreen. S is the signal: an output on a sensor, an input on a buzzer. A water level sensor prints its three pins - + S, as Conrad's SE045 datasheet lists them, S being the signal pin. Match each "
    "lead to the name printed beside the module's pins, not to its place: sellers' boards "
    "are not all wired in the same order.": (
        "Kılavuz bu kartların bazılarını S + -, bazılarını - + S diye numaralar; bunlar "
        "aynı üç pinin öbür uçtan sayılmasıdır. Bu yüzden bir kartı doğrudan header'a "
        "takarsanız serigrafisine uydurun. S sinyaldir: bir sensörde çıkış, bir buzzer'da "
        "giriştir. Bir su seviyesi sensörü üç pinini - + S diye basar (Conrad'ın SE045 veri sayfası da böyle sıralar); S sinyal pinidir. Her kabloyu yerine göre değil, modülün pinlerinin yanında yazan ada "
        "göre bağlayın: satıcıların kartları aynı sırayla bağlanmamıştır."
    ),
    "4-pin sensor board (D0 + - A0), on a header": "4 pinli sensör kartı (D0 + - A0), header üzerinde",
    "The four-pin KY boards with a comparator and a sensitivity trimmer: a digital and an "
    "analog output. Its cable plugs into this 4-pin header: D0 + - A0 from pin 1": (
        "Karşılaştırıcılı ve hassasiyet trimmerli dört pinli KY kartları: bir sayısal ve "
        "bir analog çıkış. Kablosu bu 4 pinli header'a takılır: 1. pinden D0 + - A0"
    ),
    "The manual calls pin 1 the digital signal and pin 4 the analog signal; your board "
    "may print other names for them. The digital output comes from the on-board "
    "comparator, set with the trimmer; the analog one is the sensor's own, and the manual "
    "says it reads inverted: a stronger input is a lower voltage. The soil moisture (FC-28, YL-69), rain (YL-83, FC-37) and MQ-2 gas boards have the same four pins in other orders, and write the outputs DO and AO or DOUT and AOUT: Components101 lists VCC GND D0 A0 for the rain board and VCC GND DO AO for the soil one, and Waveshare's MQ-2 datasheet lists DOUT AOUT GND VCC. Match each lead to the "
    "name printed beside the module's pins, not to its place: sellers' boards are not all "
    "wired in the same order.": (
        "Kılavuz 1. pine sayısal sinyal, 4. pine analog sinyal der; kartınız onlara başka "
        "adlar basmış olabilir. Sayısal çıkış kart üzerindeki karşılaştırıcıdan gelir ve "
        "trimmerle ayarlanır; analog çıkış sensörün kendisidir ve kılavuza göre ters "
        "okunur: daha güçlü bir girdi daha düşük bir gerilimdir. Toprak nemi (FC-28, YL-69), yağmur (YL-83, FC-37) ve MQ-2 gaz kartlarında aynı dört pin başka sıralarla bulunur ve çıkışlar DO ve AO ya da DOUT ve AOUT diye yazılır: Components101 yağmur kartı için VCC GND D0 A0, toprak kartı için VCC GND DO AO sırasını, Waveshare'in MQ-2 veri sayfası ise DOUT AOUT GND VCC sırasını verir. Her kabloyu yerine göre "
        "değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları "
        "aynı sırayla bağlanmamıştır."
    ),
    "DS1307 Tiny RTC module (on a header)": "DS1307 Tiny RTC modülü (header üzerinde)",
    "Real-time clock on I2C. Its cable plugs into this 7-pin header: SQ DS SCL SDA VCC GND "
    "BAT from pin 1": (
        "I2C üzerinde 24C32 EEPROM'lu gerçek zamanlı saat. Kablosu bu 7 pinli header'a "
        "takılır: 1. pinden SQ DS SCL SDA VCC GND BAT"
    ),
    "Feed VCC 5 V: the datasheet gives the module 5 V and the chip 4.5 to 5.5 V on VCC, so "
    "this is not a 3.3 V board. BAT is the plus of the backup cell, 2.0 to 3.5 V. The "
    "datasheet lists DS as the main supply's plus through 3.3 kOhm, so it is not a signal: "
    "it is wired to the supply, not to a pin. SQ is the programmable square-wave output. "
    "Match each lead to the name printed beside the module's pins, not to its place: "
    "sellers' boards are not all wired in the same order.": (
        "VCC pinine 5 V verin: veri sayfası modüle 5 V, çipin VCC ucuna 4,5 ile 5,5 V "
        "verir; yani bu 3,3 V'luk bir kart değildir. BAT yedek pilin artısıdır (2,0 ile 3,5 "
        "V). Veri sayfası DS'yi, 3,3 kOhm üzerinden ana beslemenin artısı olarak listeler; "
        "yani sinyal değildir, bir pine değil beslemeye bağlanır. SQ programlanabilir kare "
        "dalga çıkışıdır. Her kabloyu yerine göre değil, modülün pinlerinin yanında yazan "
        "ada göre bağlayın: satıcıların kartları aynı sırayla bağlanmamıştır."
    ),
    "TP4056 charger module with protection, on six wires": "TP4056 şarj modülü, korumalı, altı telli",
    "Charges one lithium cell from a 5 V input and cuts the load off when the cell is flat "
    "or the load shorted: the cell on B, the load on OUT": (
        "Tek lityum hücreyi 5 V girişten şarj eder; hücre boşalırsa ya da yük kısa devre "
        "olursa yükü keser: hücre B uçlarına, yük OUT uçlarına"
    ),
    "Put the load on OUT+ and OUT-, not on B+ and B-: the protection switches OUT, so a "
    "load on B goes round it. OUT- is not the same wire as B-: it is the protection's "
    "switch, and it opens on overdischarge (2.4 V) or overcurrent (3 A); the page says a "
    "tripped module is often reset by briefly applying the input. The input is recommended "
    "at 4.5 to 5.5 V, 8 V at the very most.": (
        "Yükü B+ ve B- değil, OUT+ ve OUT- uçlarına bağlayın: koruma OUT uçlarını "
        "anahtarlar, B uçlarına bağlanan yük korumayı atlar. OUT- ile B- aynı tel değildir: "
        "OUT- korumanın anahtarıdır ve aşırı deşarjda (2,4 V) ya da aşırı akımda (3 A) "
        "açılır; sayfa, devreye giren modülün çoğunlukla girişe kısa süre gerilim verilerek "
        "sıfırlandığını söyler. Giriş 4,5 ile 5,5 V önerilir, en çok 8 V."
    ),
    "MT3608 boost module, on four wires": "MT3608 yükseltici modül, dört telli",
    "Steps a voltage up: 2 to 24 V in, 5 to 28 V out, set with its trimmer": (
        "Gerilimi yükseltir: 2 ile 24 V giriş, 5 ile 28 V çıkış, trimmerle ayarlanır"
    ),
    "A boost converter's output must stay above its input: if turning the trimmer changes "
    "nothing, the output equals the input, and a 12 V input cannot give 9 V. Set the "
    "trimmer with the output unloaded and a meter on VOUT+ and VOUT- before you connect "
    "what it feeds. Components101 says the output must always be higher than the input, and "
    "its page mentions no protection against a reversed input, so check VIN+ against the "
    "supply's plus.": (
        "Yükseltici bir dönüştürücünün çıkışı girişinin üstünde kalmalıdır: trimmeri "
        "çevirmek bir şey değiştirmiyorsa çıkış girişe eşittir ve 12 V giriş 9 V veremez. "
        "Beslediği devreyi bağlamadan önce, çıkış yüksüzken ve VOUT+ ile VOUT- uçlarında "
        "bir ölçü aletiyle trimmeri ayarlayın. Components101 çıkışın girişten hep yüksek "
        "olması gerektiğini söyler ve sayfası ters girişe karşı bir korumadan söz etmez; bu "
        "yüzden VIN+ ucunu besleme kaynağının artısıyla karşılaştırın."
    ),
    "XL6009 boost module, on four wires": (
        "XL6009 yükseltici modül, dört telli"
    ),
    "Steps a voltage up, with a 4 A limit: 3 to 32 V in, 5 to 35 V out, set with its "
    "trimmer": (
        "Gerilimi yükseltir, 4 A sınırıyla: 3 ile 32 V giriş, 5 ile 35 V çıkış, "
        "trimmerle ayarlanır"
    ),
    "A boost converter's output must stay above its input: if turning the trimmer "
    "changes nothing, the output equals the input, and a 12 V input cannot give 9 V. "
    "Set the trimmer with the output unloaded and a meter on OUT+ and OUT- before you "
    "connect what it feeds. Components101 recommends a heat sink above 15 W of output, "
    "and its page mentions no protection against a reversed input, so check IN+ against"
    " the supply's plus.": (
        "Yükseltici bir dönüştürücünün çıkışı girişinin üstünde kalmalıdır: trimmeri "
        "çevirmek bir şey değiştirmiyorsa çıkış girişe eşittir ve 12 V giriş 9 V "
        "veremez. Beslediği devreyi bağlamadan önce, çıkış yüksüzken ve OUT+ ile OUT- "
        "uçlarında bir ölçü aletiyle trimmeri ayarlayın. Components101 15 W'ın "
        "üstündeki çıkışta bir soğutucu önerir ve sayfası ters girişe karşı bir "
        "korumadan söz etmez; bu yüzden IN+ ucunu besleme kaynağının artısıyla "
        "karşılaştırın."
    ),
    "AMS1117-3.3 regulator module, on three wires": "AMS1117-3.3 regülatör modülü, üç telli",
    "Fixed 3.3 V linear regulator on a small board: 4.75 to 12 V in, 800 mA at most": (
        "Küçük bir kart üzerinde sabit 3,3 V doğrusal regülatör: 4,75 ile 12 V giriş, en "
        "çok 800 mA"
    ),
    "Its manual says a reversed input shorts the module: check VIN against the supply's "
    "plus. It is a linear regulator, so what it drops from the input is heat: 5 V in and "
    "500 mA out is 0.85 W in the chip. Input and output share the one GND.": (
        "Kılavuzu, ters bağlanan girişin modülü kısa devre yaptığını söyler: VIN ucunu "
        "besleme kaynağının artısıyla karşılaştırın. Doğrusal bir regülatördür, yani "
        "girişten düşürdüğü şey ısıdır: 5 V giriş ve 500 mA çıkışta çipte 0,85 W harcanır. "
        "Giriş ve çıkış tek GND'yi paylaşır."
    ),
    "TFT 1.8 in ST7735 128x160 module (on a header)": "TFT 1,8 inç ST7735 128x160 modülü (header üzerinde)",
    "1.8 inch colour TFT, 128 x 160, on SPI. Its cable plugs into this 8-pin header: VCC "
    "GND CS RESET A0 SDA SCK LED from pin 1": (
        "SPI üzerinde 1,8 inç renkli TFT, 128 x 160. Kablosu bu 8 pinli header'a takılır: "
        "1. pinden VCC GND CS RESET A0 SDA SCK LED"
    ),
    "The page gives the logic IO as 3.3 V (TTL), so a 5 V board wants level shifting on CS, "
    "RESET, A0, SDA and SCK. CS and RESET are low-level enable and low-level reset; A0 "
    "selects register (high) or data (low); SDA is the SPI write-data line here, not I2C, "
    "and SCK its clock. LED is the backlight: high lights it, and it says to tie 3.3 V to "
    "it for always on. Match each lead to the name printed beside the module's pins, not to "
    "its place: sellers' boards are not all wired in the same order.": (
        "Sayfa mantık IO'yu 3,3 V (TTL) olarak verir; bu yüzden 5 V'luk bir kart CS, RESET, "
        "A0, SDA ve SCK üzerinde seviye çevirici ister. CS düşük seviyede etkin, RESET "
        "düşük seviyede sıfırlar; A0 register (yüksek) ya da veri (düşük) seçer; SDA burada "
        "I2C değil SPI yazma veri hattıdır, SCK onun saatidir. LED arka ışıktır: yüksek "
        "seviye yakar ve hep yanık kalması için ona 3,3 V bağlanmasını söyler. Her kabloyu "
        "yerine göre değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların "
        "kartları aynı sırayla bağlanmamıştır."
    ),
    "Adafruit RFM9x LoRa radio breakout (on a header)": (
        "Adafruit RFM9x LoRa radyo kartı (header üzerinde)"
    ),
    "LoRa packet radio (RFM95W, 868 or 915 MHz) on SPI. Its cable plugs into this 9-pin"
    " header: VIN GND EN G0 SCK MISO MOSI CS RST from pin 1": (
        "SPI üzerinden LoRa paket radyosu (RFM95W, 868 ya da 915 MHz). Kablosu bu 9 "
        "pinli header'a takılır: 1. pinden VIN GND EN G0 SCK MISO MOSI CS RST"
    ),
    "VIN takes 3.3 to 5.5 V by the board's silkscreen: a 3.3 V regulator makes the "
    "radio's supply, and EN is its enable, pulled up to VIN by a resistor on the board,"
    " so leave it unwired to keep the radio on. SCK, MOSI, CS and RST go through a "
    "level shifter on the board, so the silkscreen calls the SPI logic 3 to 5 V safe, "
    "and CS and RST are held high by resistors to VIN. MISO and G0 come straight from "
    "the radio at 3 V; G0 is its DIO0 line. The radio needs an antenna for its band: at"
    " 868 or 915 MHz a quarter-wave wire is about 8 cm. The same board is sold with an "
    "RFM69HCW radio, with this header, so check what is printed on yours. Match each "
    "lead to the name printed beside the module's pins, not to its place: sellers' "
    "boards are not all wired in the same order.": (
        "VIN, kartın baskısına göre 3,3 ile 5,5 V alır: kartın üzerindeki 3,3 V'luk bir"
        " regülatör radyonun beslemesini üretir, EN de onun etkinleştirme ucudur ve "
        "kartın üzerindeki bir dirençle VIN'e çekilmiştir; radyo açık kalsın diye boş "
        "bırakın. SCK, MOSI, CS ve RST kartın üzerindeki bir seviye çeviriciden geçer, "
        "bu yüzden baskı SPI mantığına 3 ile 5 V'ta güvenli der; CS ile RST de "
        "dirençlerle VIN'e çekilerek yüksek tutulur. MISO ve G0 doğrudan radyodan 3 "
        "V'luk olarak gelir; G0 onun DIO0 hattıdır. Radyonun bandına uygun bir anten "
        "gerekir: 868 ya da 915 MHz'de çeyrek dalga tel yaklaşık 8 cm'dir. Aynı kart bu"
        " header'la bir RFM69HCW radyosuyla da satılır, bu yüzden sizinkinin üzerinde "
        "ne yazdığına bakın. Her kabloyu yerine göre değil, modülün pinlerinin yanında "
        "yazan ada göre bağlayın: satıcıların kartları aynı sırayla bağlanmamıştır."
    ),
    "Nokia 5110 LCD module (on a header)": "Nokia 5110 LCD modülü (header üzerinde)",
    "84 x 48 monochrome LCD (PCD8544) on SPI. Its cable plugs into this 8-pin header: RST "
    "CE DC DIN CLK VCC LIGHT GND from pin 1": (
        "SPI üzerinde 84 x 48 tek renkli LCD (PCD8544). Kablosu bu 8 pinli header'a "
        "takılır: 1. pinden RST CE DC DIN CLK VCC LIGHT GND"
    ),
    "Feed VCC 3.3 V: the first page gives 2.7 to 3.3 V, and neither page says the signal "
    "pins tolerate 5 V, so a 5 V Arduino wants a divider or level shifter on RST, CE, DC, "
    "DIN and CLK. The boards print the backlight pin as LIGHT or BL, and the pages differ "
    "on it: Espruino wires it to GND for backlight on, the other says it lights when "
    "powered. Read your seller's note before you tie it. The second page numbers the pins "
    "from the other end, GND first. Match each lead to the name printed beside the module's "
    "pins, not to its place: sellers' boards are not all wired in the same order.": (
        "VCC pinine 3,3 V verin: ilk sayfa 2,7 ile 3,3 V verir ve iki sayfa da sinyal "
        "pinlerinin 5 V'a dayandığını söylemez; bu yüzden 5 V'luk bir Arduino RST, CE, DC, "
        "DIN ve CLK için bölücü ya da seviye çevirici ister. Kartlar arka ışık pinini LIGHT "
        "ya da BL diye basar ve sayfalar bu konuda ayrışır: Espruino arka ışık için onu "
        "GND'ye bağlar, diğeri besleme verilince yandığını söyler. Bağlamadan önce "
        "satıcınızın notunu okuyun. İkinci sayfa pinleri öbür uçtan, GND'den başlayarak "
        "numaralar. Her kabloyu yerine göre değil, modülün pinlerinin yanında yazan ada "
        "göre bağlayın: satıcıların kartları aynı sırayla bağlanmamıştır."
    ),
    "TTP223 touch module (on a header)": "TTP223 dokunmatik modülü (header üzerinde)",
    "Capacitive touch button on a 24 mm board: its output goes high while touched. Its "
    "cable plugs into this 3-pin header: GND VCC SIG from pin 1": (
        "24 mm'lik kart üzerinde kapasitif dokunma düğmesi: dokunulduğu sürece çıkışı "
        "yükselir. Kablosu bu 3 pinli header'a takılır: 1. pinden GND VCC SIG"
    ),
    "In AZ-Delivery's datasheet the output is low until the body touches the sensor and "
    "high while it does; with no touch for more than 12 s the sensor falls into its "
    "low-power mode, where it answers in 220 ms against 60 ms in fast mode. Other boards of "
    "the part may print its three pins in another order. Match each lead to the name "
    "printed beside the module's pins, not to its place: sellers' boards are not all wired "
    "in the same order.": (
        "AZ-Delivery'nin veri sayfasında çıkış, vücut sensöre dokunana kadar düşük, "
        "dokunduğu sürece yüksektir; 12 sn'den uzun süre dokunulmazsa sensör düşük güç "
        "kipine düşer ve hızlı kipteki 60 ms yerine 220 ms'de yanıt verir. Bu parçanın "
        "başka kartları üç pinini başka sırayla basabilir. Her kabloyu yerine göre değil, "
        "modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı "
        "sırayla bağlanmamıştır."
    ),
    "KY-009 RGB LED module, SMD (on a header)": "KY-009 RGB LED modülü, SMD (header üzerinde)",
    "RGB LED on a small board, one pin per colour and a common ground. Its cable plugs "
    "into this 4-pin header: GND G R B from pin 1": (
        "Küçük bir kart üzerinde RGB LED, renk başına bir pin ve ortak toprak. Kablosu bu "
        "4 pinli header'a takılır: 1. pinden GND G R B"
    ),
    "Green comes before red here: the KY-016 puts red first, so the two boards are not "
    "interchangeable on one header. The manual lists a series resistor for each colour, "
    "100 ohm for green and blue and 180 ohm for red, at 3.3 V and at 5 V: look at your "
    "board for resistors before driving it. Match each lead to the name printed beside "
    "the module's pins, not to its place: sellers' boards are not all wired in the same "
    "order.": (
        "Burada yeşil kırmızıdan önce gelir: KY-016 kırmızıyı öne koyar, yani iki kart "
        "aynı header'da birbirinin yerine kullanılamaz. Kılavuz her renk için bir seri "
        "direnç verir: 3,3 V'ta da 5 V'ta da yeşil ve mavi için 100 ohm, kırmızı için 180 "
        "ohm; sürmeden önce kartınızda direnç olup olmadığına bakın. Her kabloyu yerine "
        "göre değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların "
        "kartları aynı sırayla bağlanmamıştır."
    ),
    "KY-016 RGB LED module, 5 mm (on a header)": "KY-016 RGB LED modülü, 5 mm (header üzerinde)",
    "RGB 5 mm LED on a small board, one pin per colour and a common ground. Its cable "
    "plugs into this 4-pin header: GND R G B from pin 1": (
        "Küçük bir kart üzerinde 5 mm RGB LED, renk başına bir pin ve ortak toprak. "
        "Kablosu bu 4 pinli header'a takılır: 1. pinden GND R G B"
    ),
    "Red comes before green here: the KY-009 puts green first, so the two boards are not "
    "interchangeable on one header. The manual lists a series resistor for each colour, "
    "100 ohm for green and blue and 180 ohm for red, at 3.3 V and at 5 V: look at your "
    "board for resistors before driving it. Match each lead to the name printed beside "
    "the module's pins, not to its place: sellers' boards are not all wired in the same "
    "order.": (
        "Burada kırmızı yeşilden önce gelir: KY-009 yeşili öne koyar, yani iki kart aynı "
        "header'da birbirinin yerine kullanılamaz. Kılavuz her renk için bir seri direnç "
        "verir: 3,3 V'ta da 5 V'ta da yeşil ve mavi için 100 ohm, kırmızı için 180 ohm; "
        "sürmeden önce kartınızda direnç olup olmadığına bakın. Her kabloyu yerine göre "
        "değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları "
        "aynı sırayla bağlanmamıştır."
    ),
    "KY-011 / KY-029 two-colour LED module (on a header)": "KY-011 / KY-029 iki renkli LED modülü (header üzerinde)",
    "Red and green LED on a small board, one pin per colour and a common ground. Its "
    "cable plugs into this 3-pin header: G R GND from pin 1": (
        "Küçük bir kart üzerinde kırmızı ve yeşil LED, renk başına bir pin ve ortak "
        "toprak. Kablosu bu 3 pinli header'a takılır: 1. pinden G R GND"
    ),
    "KY-011 carries a 5 mm LED and KY-029 a 3 mm one; both are numbered the same. For the "
    "KY-011 the manual gives a series resistor of 120 ohm per colour at 3.3 V and 220 ohm "
    "per colour at 5 V: look at your board for resistors before driving it. Match each "
    "lead to the name printed beside the module's pins, not to its place: sellers' boards "
    "are not all wired in the same order.": (
        "KY-011 5 mm, KY-029 3 mm LED taşır; ikisi de aynı numaralanmıştır. KY-011 için "
        "kılavuz renk başına seri direnç olarak 3,3 V'ta 120 ohm, 5 V'ta 220 ohm verir: "
        "sürmeden önce kartınızda direnç olup olmadığına bakın. Her kabloyu yerine göre "
        "değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları "
        "aynı sırayla bağlanmamıştır."
    ),
    "KY-053 ADS1115 ADC module (on a header)": "KY-053 ADS1115 ADC modülü (header üzerinde)",
    "Four-input analog-to-digital converter board (ADS1115, 16 bit, I2C). Its cable plugs "
    "into this 10-pin header: VDD GND SCL SDA ADDR ALRT A0 A1 A2 A3 from pin 1": (
        "Dört girişli analog-sayısal çevirici kart (ADS1115, 16 bit, I2C). Kablosu bu 10 "
        "pinli header'a takılır: 1. pinden VDD GND SCL SDA ADDR ALRT A0 A1 A2 A3"
    ),
    "The pins are in the order the manual's photograph shows them down the board's edge, "
    "VDD at the top. ADDR and ALRT are not part of the I2C wiring: connect the supply, "
    "SCL and SDA first. Match each lead to the name printed beside the module's pins, not "
    "to its place: sellers' boards are not all wired in the same order.": (
        "Pinler, kılavuzdaki fotoğrafın kartın kenarı boyunca gösterdiği sırayla "
        "dizilidir; VDD en üsttedir. ADDR ve ALRT I2C bağlantısının parçası değildir: "
        "önce beslemeyi, SCL ve SDA'yı bağlayın. Her kabloyu yerine göre değil, modülün "
        "pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla "
        "bağlanmamıştır."
    ),
    "KY-051 level shifter module (on a header)": "KY-051 seviye çevirici modülü (header üzerinde)",
    "Four-channel voltage translator board with two supply sides, A and B. Its cable "
    "plugs into this 12-pin header: VCCb VCCa B1 A1 B2 A2 B3 A3 B4 A4 OE GND from pin 1": (
        "İki besleme tarafı (A ve B) olan dört kanallı gerilim çevirici kart. Kablosu bu "
        "12 pinli header'a takılır: 1. pinden VCCb VCCa B1 A1 B2 A2 B3 A3 B4 A4 OE GND"
    ),
    "The real board has its two rows of six on opposite edges, so this header is not its "
    "shape: it is only the twelve wires listed in pairs, VCCb with VCCa, B1 with A1 and "
    "so on. Wire each by its label. The board prints VCCa 1.2 to 3.6 V and VCCb 1.7 to "
    "5.5 V, and the manual says VCCb must be higher than or equal to VCCa. GND is on the "
    "A side: join it to yours. Match each lead to the name printed beside the module's "
    "pins, not to its place: sellers' boards are not all wired in the same order.": (
        "Gerçek kartın altışarlı iki sırası karşılıklı kenarlardadır; bu yüzden bu header "
        "kartın şekli değildir, yalnızca on iki telin çiftler halinde listesidir: VCCb "
        "ile VCCa, B1 ile A1 ve böyle sürer. Her teli etiketine göre bağlayın. Kart VCCa "
        "için 1,2 ila 3,6 V, VCCb için 1,7 ila 5,5 V basar; kılavuza göre VCCb, VCCa'dan "
        "yüksek ya da ona eşit olmalıdır. GND A tarafındadır: onu kendi toprağınıza "
        "bağlayın. Her kabloyu yerine göre değil, modülün pinlerinin yanında yazan ada "
        "göre bağlayın: satıcıların kartları aynı sırayla bağlanmamıştır."
    ),
    "RC522 RFID reader module (on a header)": "RC522 RFID okuyucu modülü (header üzerinde)",
    "13.56 MHz RFID reader on SPI. Its cable plugs into this 8-pin header: 3.3V RST GND IRQ "
    "MISO MOSI SCK SDA from pin 1": (
        "SPI üzerinden 13,56 MHz RFID okuyucu. Kablosu bu 8 pinli header'a takılır: 1. "
        "pinden 3.3V RST GND IRQ MISO MOSI SCK SDA"
    ),
    "Feed it 3.3 V, not 5 V: its supply pin is the one marked 3.3V. SDA is the SPI chip "
    "select here, not an I2C data line; MISO is also marked SCL and TX for the chip's other "
    "modes. IRQ may stay unconnected. Sellers print the same row from the other end, SDA "
    "first: read the names, not the place. Match each lead to the name printed beside the "
    "module's pins, not to its place: sellers' boards are not all wired in the same order.": (
        "Ona 5 V değil 3,3 V verin: besleme pini 3.3V yazan pindir. SDA burada SPI çip "
        "seçimidir, bir I2C veri hattı değil; MISO çipin diğer kipleri için SCL ve TX olarak "
        "da işaretlidir. IRQ bağlanmadan kalabilir. Satıcılar aynı sırayı öbür uçtan, önce "
        "SDA olacak şekilde basar: yere değil, adlara bakın. Her kabloyu yerine göre değil, "
        "modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı "
        "sırayla bağlanmamıştır."
    ),
    "L298N dual motor driver board (on a header)": "L298N çift motor sürücü kartı (header üzerinde)",
    "Dual H-bridge board for two DC motors. Its cable plugs into this 6-pin header: ENA IN1 "
    "IN2 IN3 IN4 ENB from pin 1": (
        "İki DC motor için çift H-köprü kartı. Kablosu bu 6 pinli header'a takılır: 1. "
        "pinden ENA IN1 IN2 IN3 IN4 ENB"
    ),
    "ENA and ENB enable the two channels and IN1 and IN2, IN3 and IN4 set each one's "
    "direction. The motors, the motor supply (the 12V terminal) and the 5V terminal are on "
    "the board's own screw terminals, not on this header: join the supply's GND to your "
    "logic ground. With the motor supply above 12 V take off the board's 5V jumper and feed "
    "your logic separately. Match each lead to the name printed beside the module's pins, "
    "not to its place: sellers' boards are not all wired in the same order.": (
        "ENA ve ENB iki kanalı etkinleştirir; IN1 ile IN2, IN3 ile IN4 her birinin yönünü "
        "belirler. Motorlar, motor beslemesi (12V ucu) ve 5V ucu bu header'da değil, kartın "
        "kendi vidalı klemenslerindedir: beslemenin GND ucunu mantık topraklamanıza bağlayın. "
        "Motor beslemesi 12 V'un üzerindeyse kartın 5V jumper'ını çıkarın ve mantığınızı ayrı "
        "besleyin. Her kabloyu yerine göre değil, modülün pinlerinin yanında yazan ada göre "
        "bağlayın: satıcıların kartları aynı sırayla bağlanmamıştır."
    ),
    "DC motor, 130 size, on two wires": "DC motor, 130 boy, iki telli",
    "Small brushed motor off the board on two wires: swap them and it turns the other way": (
        "Karttan ayrı, iki telli küçük fırçalı motor: telleri değiştirirseniz ters yöne döner"
    ),
    "Do not drive it from a pin: the FA-130 stalls at 2.1 A at 3 V, so put a transistor or a "
    "motor driver between them, and a diode across the motor with its banded end on the "
    "supply side. Measure yours stalled before you choose the transistor: kit motors "
    "differ.": (
        "Bir pinden sürmeyin: FA-130 3 V'ta tıkandığında 2,1 A çeker; bu yüzden araya bir "
        "transistör ya da motor sürücü koyun, motorun uçlarına da çizgili ucu besleme "
        "tarafında olacak şekilde bir diyot bağlayın. Transistörü seçmeden önce sizinkini "
        "tıkalıyken ölçün: kit motorları birbirinden farklıdır."
    ),
    "Piezo disc, 7BB-27-4, on two wires": "Piezo disk, 7BB-27-4, iki telli",
    "Bare piezo diaphragm off the board on two wires: it sounds from a tone on a pin and "
    "stays silent on DC": (
        "Karttan ayrı, iki telli çıplak piezo disk: bir pindeki ton ile ses verir, DC'de "
        "sessiz kalır"
    ),
    "The leads are red and black and Murata's catalog marks no polarity: either goes to "
    "either. A disc has no driver in it, so give it a tone (tone() on an Arduino), not DC: "
    "Murata says to avoid DC across it for long periods, and to put a 1 to 2 kohm resistor "
    "in series with the driving pin. Never press on the middle of the disc, which cracks "
    "the ceramic, and do not pull on its wires.": (
        "Telleri kırmızı ve siyahtır, Murata'nın kataloğu kutup belirtmez: biri ötekinin "
        "yerine bağlanabilir. Diskin içinde sürücü yoktur; ona DC değil bir ton verin "
        "(Arduino'da tone()): Murata, uzun süre DC uygulanmamasını ve sürücü pinine seri "
        "1 ila 2 kohm'luk bir direnç konmasını söyler. Diskin ortasına bastırmayın, "
        "seramik çatlar; tellerini de çekmeyin."
    ),
    "Reed switch, glass, 14 mm": "Reed anahtar, cam, 14 mm",
    "Glass capsule that closes when a magnet comes near, 14 mm long, legs 20.32 mm apart: no "
    "polarity": (
        "Mıknatıs yaklaşınca kapanan cam kapsül, 14 mm uzunlukta, bacaklar arası 20,32 mm: "
        "kutupsuz"
    ),
    "Bend the leads at least 2 mm from the glass, and clamp the lead with pliers between the "
    "glass and the bend, and again when you solder: Standex-Meder says mechanical and heat "
    "stress on the leads must be kept off the glass, and that bending them changes the "
    "switch's sensitivity, so test it with the magnet after it is soldered. A drop from "
    "more than 30 cm can change it or destroy it. The holes are 8 pitches (20.32 mm) apart "
    "for a 14 mm capsule, which leaves 3.16 mm of lead at each end.": (
        "Bacakları camdan en az 2 mm uzakta bükün; cam ile büküm arasındaki bacağı, lehim "
        "yaparken de, bir pensle tutun: Standex-Meder, bacaklardaki mekanik ve ısıl "
        "gerilimin cama geçmemesini ve bacakları bükmenin anahtarın duyarlılığını "
        "değiştirdiğini söyler; bu yüzden lehimledikten sonra mıknatısla deneyin. 30 cm'den "
        "yüksekten düşürmek duyarlılığı değiştirebilir ya da anahtarı bozabilir. 14 mm'lik "
        "kapsül için delikler 8 adım (20,32 mm) arayla durur; bu, her uçta 3,16 mm bacak "
        "bırakır."
    ),
    "LED bar graph, 10 segments":
        "LED çubuk gösterge, 10 parçalı",
    "Ten separate LEDs in one block, for a level or a scale: anodes down one side, cathodes down the other":
        "Tek gövdede on ayrı LED, seviye ya da ölçek göstermek için: anotlar bir yanda, katotlar öbür yanda",
    "Each segment needs its own resistor. Unbranded ten-segment bars are usually pinned the same, but which side is the anodes differs: light one segment with a 3 V coin cell before soldering.":
        "Her LED'e kendi direnci gerekir. Markasız on parçalı çubukların bacakları çoğunlukla aynıdır, ama anotların hangi yanda olduğu değişir: lehimlemeden önce bir parçasını 3 V'luk düğme pille yakın.",
    "DIP switch, 4 ways":
        "DIP anahtar, 4'lü",
    "DIP switch, 8 ways":
        "DIP anahtar, 8'li",
    "Four small switches in one block, for a setting that stays: each joins the two pins across from each other":
        "Tek gövdede dört küçük anahtar, kalıcı ayarlar için: her biri karşılıklı iki bacağı birleştirir",
    "Eight small switches in one block, for a setting that stays: each joins the two pins across from each other":
        "Tek gövdede sekiz küçük anahtar, kalıcı ayarlar için: her biri karşılıklı iki bacağı birleştirir",
    "Slid towards ON, a switch is closed. It is for signals, not for a supply: makers give the contacts some 25 mA. Find pin 1 by the number 1 beside its first switch.":
        "ON yönüne itilen anahtar kapalıdır, iletir. Besleme için değil sinyal içindir: üreticiler kontaklara 25 mA kadar verir. 1 numaralı bacağı ilk anahtarın yanındaki 1 sayısından bulun.",
    "SS-12D00 slide switch": "SS-12D00 kaydırmalı anahtar",
    "Small slide switch, one pole two positions: the lever joins the middle pin to one end "
    "or the other": (
        "Küçük kaydırmalı anahtar, tek kutuplu iki konumlu: kol orta pini uçlardan birine "
        "ya da ötekine bağlar"
    ),
    "Measure the lever's height and the body on yours: the lever is not in the height DRC "
    "checks, so a lid or a panel above the switch is yours to check, and other makers' "
    "SS-12D00s are a little larger than the Vimex drawing. The 2.5 mm pin pitch against "
    "2.54 puts the end pins 0.04 mm off their holes, inside what a 1 mm hole has to spare. "
    "Which end the lever's first position joins is not something this part can say: try "
    "the switch with a meter before you wire the two ends.": (
        "Sizinkinin kolunun yüksekliğini ve gövdesini ölçün: kol DRC'nin denetlediği "
        "yüksekliğe dahil değildir; bu yüzden anahtarın üstündeki kapak ya da panel sizin "
        "denetiminizdedir, ayrıca başka üreticilerin SS-12D00'ları Vimex çiziminden biraz "
        "büyüktür. 2,5 mm pin aralığı 2,54'e karşı uçtaki pinleri deliklerinden 0,04 mm "
        "kaydırır, 1 mm'lik bir deliğin payı içindedir. Kolun ilk konumunun hangi ucu "
        "bağladığını bu parça söyleyemez: iki ucu bağlamadan önce anahtarı ölçü aletiyle "
        "deneyin."
    ),
    "Crystal, low can HC-49/S (HC-49/US)": "Kristal, alçak kılıf HC-49/S (HC-49/US)",
    "Quartz crystal for a microcontroller's clock, the low can that comes in kits, 3.5 mm "
    "tall, legs 4.88 mm apart": (
        "Mikrodenetleyicinin saati için kuvars kristal, kitlerde bulunan alçak kılıf, 3,5 mm "
        "yüksekliğinde, bacaklar arası 4,88 mm"
    ),
    "This is the LOW can, 3.5 mm tall, the one in most kits (HC-49/S, HC-49/US); the tall "
    "HC-49/U, 13.46 mm, is the other entry. Its legs are 4.88 mm apart against the board's "
    "5.08 two holes over, so each ends 0.10 mm off its hole, 0.20 mm at the drawing's worst, "
    "inside the 0.27 mm a 0.457 mm leg has to spare in a 1 mm hole. Its frequency is printed "
    "on the can: put it in the value. Abracon sells an insulator tab as an option, so a bare "
    "can is metal: keep it off bare copper.": (
        "Bu ALÇAK kılıftır, 3,5 mm yüksekliğinde, çoğu kitte bulunan (HC-49/S, HC-49/US); "
        "13,46 mm'lik uzun HC-49/U öbür kayıttır. Bacakları 4,88 mm arayla durur, kartın iki "
        "delik ötedeki 5,08 mm'sine karşı her biri deliğinden 0,10 mm kayar, çizimin en kötü "
        "durumunda 0,20 mm; bu, 1 mm'lik bir delikte 0,457 mm'lik bir bacağın payı olan 0,27 "
        "mm'nin içindedir. Frekansı kılıfın üzerinde yazar: değer alanına yazın. Abracon "
        "seçenek olarak yalıtım pulu satar; yani çıplak kılıf metaldir: çıplak bakırdan uzak "
        "tutun."
    ),
    "Crystal, tall can HC-49/U": "Kristal, uzun kılıf HC-49/U",
    "Quartz crystal for a microcontroller's clock, the tall can, 13.46 mm tall, legs 4.88 mm "
    "apart": (
        "Mikrodenetleyicinin saati için kuvars kristal, uzun kılıf, 13,46 mm yüksekliğinde, "
        "bacaklar arası 4,88 mm"
    ),
    "This is the TALL can, 13.46 mm high. Most crystals in kits are the low one (HC-49/S, "
    "HC-49/US), 3.5 mm: if yours is that, take the other entry. Its legs are 4.88 mm apart "
    "against the board's 5.08 two holes over, so each ends 0.10 mm off its hole. Its "
    "frequency is printed on the can: put it in the value.": (
        "Bu UZUN kılıftır, 13,46 mm yüksekliğinde. Kitlerdeki kristallerin çoğu alçak olandır "
        "(HC-49/S, HC-49/US), 3,5 mm: sizinki oysa öbür kaydı seçin. Bacakları 4,88 mm arayla "
        "durur, kartın iki delik ötedeki 5,08 mm'sine karşı her biri deliğinden 0,10 mm kayar. "
        "Frekansı kılıfın üzerinde yazar: değer alanına yazın."
    ),
    "Optocoupler with the transistor's base brought out, CTR over 100 %, 5000 V isolation": (
        "Transistörün beyzi dışarı çıkarılmış optokuplör, akım aktarım oranı %100'ün üzerinde, "
        "5000 V yalıtım"
    ),
    "Pin 3 is not connected. Pin 6, the base, is brought out for those who want it: leave it "
    "open if you do not.": (
        "3. pin bağlı değildir. 6. pin, yani baz, isteyenler için dışarı çıkarılmıştır: "
        "kullanmayacaksanız açık bırakın."
    ),
    "CAN transceiver, 5 V, 1 Mbit/s": "CAN alıcı-verici, 5 V, 1 Mbit/s",
    "RS-485 transceiver, half duplex, 5 V": "RS-485 alıcı-verici, yarı çift yönlü, 5 V",
    "8-bit shift register, latched outputs": "8 bit kaydırmalı yazmaç, mandallı çıkışlar",
    "Seven Darlington sinks, 50 V, 500 mA, with flyback diodes": (
        "Yedi Darlington akım çekici, 50 V, 500 mA, serbest geçiş diyotlu"
    ),
    "Dual H-bridge, 600 mA, with clamp diodes": "Çift H köprüsü, 600 mA, kırpma diyotlu",
    "The four GND pins are also its heatsink: solder them to a copper area.": (
        "Dört GND pini aynı zamanda soğutucusudur: bir bakır alana lehimleyin."
    ),
    "CAN controller, SPI": "CAN denetleyici, SPI",
    "Octal bus transceiver (74HCT245 for 3.3 V in, 5 V out)": (
        "Sekizli veri yolu alıcı-vericisi (3,3 V giriş, 5 V çıkış için 74HCT245)"
    ),
    "8-bit AVR, the Arduino Uno's": "8 bit AVR, Arduino Uno'nunki",
    "Low-dropout regulator, +3.3 V, 800 mA": "Düşük düşümlü (LDO) regülatör, +3,3 V, 800 mA",
    "NOT pinned like a 7805: GND, OUT, IN, and the tab is the output. It needs 10 uF on "
    "the output to stay stable. The LM1117T-3.3 is pinned the same.": (
        "Bacak dizilişi 7805 gibi DEĞİL: GND, OUT, IN; tırnak çıkışa bağlıdır. Kararlı "
        "kalması için çıkışta 10 µF ister. LM1117T-3.3'ün dizilişi de aynıdır."
    ),
    "Dual JFET-input op-amp, low noise, for a split supply": (
        "Çift JFET girişli op-amp, düşük gürültülü, simetrik besleme için"
    ),
    "Not a rail-to-rail part: on one low supply its inputs and its output cannot come "
    "near either rail. The LM358 is the single-supply one.": (
        "Besleme hatlarına kadar çalışan (rail-to-rail) bir parça değildir: tek ve düşük "
        "bir beslemede girişleri de çıkışı da iki hatta da yaklaşamaz. Tek besleme için "
        "olanı LM358'dir."
    ),
    "Audio power amplifier, 0.3 to 1 W, gain 20 to 200": (
        "Ses güç yükselteci, 0,3 ile 1 W arası, kazanç 20 ile 200 arası"
    ),
    "Pins 1 and 8 are both GAIN: left open the gain is 20, and 10 uF between them makes "
    "it 200.": (
        "1 ve 8 numaralı pinlerin ikisi de GAIN'dir: boş bırakılırsa kazanç 20'dir, "
        "aralarına 10 µF konursa 200 olur."
    ),
    "8-bit AVR, 8 kB flash, five I/O pins": "8 bit AVR, 8 kB flash, beş G/Ç pini",
    "Real-time clock, I2C, with battery backup, 5 V": "Gerçek zamanlı saat, I2C, pil yedekli, 5 V",
    "X1 and X2 take a 32.768 kHz crystal made for 12.5 pF. With no coin cell, VBAT goes "
    "to GND.": (
        "X1 ve X2'ye 12,5 pF için yapılmış 32,768 kHz'lik bir kristal bağlanır. Düğme pil "
        "yoksa VBAT GND'ye bağlanır."
    ),
    "Quad op-amp, single supply": "Dörtlü op-amp, tek besleme",
    "VCC is pin 4 and GND pin 11, not the corners.": (
        "VCC 4, GND 11 numaralı pindir; köşelerdeki pinler değil."
    ),
    "Eight Darlington sinks, 50 V, 500 mA, with flyback diodes": (
        "Sekiz Darlington akım çekici, 50 V, 500 mA, serbest geçiş diyotlu"
    ),
    "LED display driver: eight 7-segment digits or an 8 x 8 matrix, serial in": (
        "LED gösterge sürücüsü: sekiz 7 segmentli hane ya da 8 × 8 matris, seri girişli"
    ),
    "Both GND pins have to be wired. A resistor from ISET to V+, 9.53k or more, sets the "
    "segment current. Its inputs ask for 3.5 V: most hear a 3.3 V controller, and one that does not needs a level shifter.": (
        "İki GND pini de bağlanmalıdır. ISET ile V+ arasındaki direnç (9,53k ya da daha "
        "büyük) segment akımını belirler. Girişleri 3,5 V ister: çoğu 3,3 V'luk bir denetleyiciyi de duyar, duymayanına seviye dönüştürücü gerekir."
    ),
    "NPN, 45 V, 800 mA, switching": "NPN, 45 V, 800 mA, anahtarlama",
    "PNP, 45 V, 800 mA, switching": "PNP, 45 V, 800 mA, anahtarlama",
    "Low-dropout regulator, +3.3 V, 250 mA, 1.6 uA quiescent": (
        "Düşük düşümlü (LDO) regülatör, +3,3 V, 250 mA, 1,6 µA boşta akım"
    ),
    "NOT pinned like a 78L05: GND, IN, OUT. Its input is 6 V at most, and it needs 1 uF "
    "on both sides.": (
        "Bacak dizilişi 78L05 gibi DEĞİL: GND, IN, OUT. Girişi en çok 6 V olabilir ve iki "
        "tarafında da 1 µF ister."
    ),
    "EEPROM, 256 kbit (32 kB), I2C": "I2C EEPROM bellek, 256 kbit (32 kB)",
    "WP to VSS lets it be written; A0-A2 set its address.": (
        "WP VSS'ye bağlıyken yazılabilir; A0-A2 adresini belirler."
    ),
    "8-bit shift register, parallel in, serial out": (
        "8 bit kaydırmalı yazmaç, paralel giriş, seri çıkış"
    ),
    "Pin 7 is QH inverted. The output to read, and to chain the next one from, is pin 9.": (
        "7 numaralı pin QH'nin tersidir. Okunacak çıkış, bir sonrakini zincirleyeceğiniz "
        "çıkış da 9 numaralı pindir."
    ),
    "Quad 2-input NOR gate, 3 to 18 V": "Dört adet 2 girişli VEYA DEĞİL kapısı, 3 ila 18 V",
    "Quad 2-input OR gate, 3 to 18 V": "Dört adet 2 girişli VEYA kapısı, 3 ila 18 V",
    "Quad 2-input AND gate, 3 to 18 V": "Dört adet 2 girişli VE kapısı, 3 ila 18 V",
    "Hex inverter, unbuffered: oscillators, small amplifiers, 3 to 18 V": "Altılı evirici, tamponsuz: osilatör, küçük yükselteç, 3 ila 18 V",
    "Decade counter that drives a 7-segment display itself, 3 to 18 V": "7 segment göstergeyi kendisi süren onluk sayıcı, 3 ila 18 V",
    "DEI high lights the display, and INH and RESET low let it count. It lights a common-cathode digit, one resistor to each segment. COUT is the clock of the next digit.":
        "DEI yüksekken gösterge yanar; INH ve RESET düşükken sayar. Ortak katotlu bir haneyi yakar, her segmente bir direnç gerekir. COUT bir sonraki hanenin saatidir.",
    "12-stage binary counter: divides a clock by up to 4096, 3 to 18 V": "12 kademeli ikili sayıcı: bir saati 4096'ya kadar böler, 3 ila 18 V",
    "It counts as CLK falls. RESET is active high: tie it low to count. The outputs are not in order round the package: Q1 is pin 9.":
        "CLK düşerken sayar. RESET yüksekken etkindir: sayması için düşüğe bağlayın. Çıkışlar kılıfın çevresinde sırayla değildir: Q1 9. bacaktır.",
    "8-bit shift register, latched outputs, 3 to 18 V": "8 bitlik kaydırmalı kaydedici, tutuculu çıkışlar, 3 ila 18 V",
    "OE and STROBE are active high: with OE low every output lets go. QS is the DATA of the next chip.":
        "OE ve STROBE yüksekken etkindir: OE düşükken bütün çıkışlar boşta kalır. QS bir sonraki çipin DATA girişidir.",
    "BCD to 7-segment decoder and driver with a latch, for common cathode, 3 to 18 V": "BCD'den 7 segmente çözücü ve sürücü, tutuculu, ortak katot için, 3 ila 18 V",
    "LT and BL are active low: tie both high, and LE low, and the display follows A to D. A is the ones, D the eights. One resistor to each segment.":
        "LT ve BL düşükken etkindir: ikisini yükseğe, LE'yi düşüğe bağlayın; gösterge A-D girişlerini izler. A birler, D sekizlerdir. Her segmente bir direnç gerekir.",
    "Quad 2-input NOR gate": "Dört adet 2 girişli VEYA DEĞİL kapısı",
    "Pin 1 is an output: the 74HC02 is not pinned like the 74HC00. Tie every unused input to the supply or to ground.":
        "1. bacak bir çıkıştır: 74HC02'nin bacakları 74HC00'ınki gibi değildir. Kullanılmayan her girişi beslemeye ya da toprağa bağlayın.",
    "Dual D flip-flop with set and clear": "Kurma ve silme girişli çift D flip-flop",
    "PRE and CLR are active low: tie both high on a flip-flop that should clock. Wire Q-bar back to D and it divides its clock by two.":
        "PRE ve CLR düşükken etkindir: saatle çalışacak flip-flop'ta ikisini de yükseğe bağlayın. Q'nun tersini D'ye geri bağlarsanız saatini ikiye böler.",
    "Quad buffer, each with its own output enable (74HCT125 for 3.3 V in, 5 V out)": "Dörtlü tampon, her birinin kendi çıkış izni var (3,3 V giriş, 5 V çıkış için 74HCT125)",
    "An output works while its OE is low: tie OE to ground for a buffer that is always on, and the OE and the input of one that is not used to the supply.":
        "Bir çıkış, OE'si düşükken çalışır: hep açık kalacak tamponun OE'sini toprağa, kullanılmayanın OE'sini ve girişini beslemeye bağlayın.",
    "8-bit shift register, serial in, parallel out": "8 bitlik kaydırmalı kaydedici, seri giriş, paralel çıkış",
    "A and B are two inputs of one gate: tie them together, or one of them high. CLR is active low: tie it high. It has no latch, so the outputs move while it shifts.":
        "A ve B aynı kapının iki girişidir: birbirine bağlayın ya da birini yükseğe alın. CLR düşükken etkindir: yükseğe bağlayın. Tutucusu yoktur, kaydırırken çıkışlar da değişir.",
    "Octal buffer in two groups of four (74HCT244 for 3.3 V in, 5 V out)": "Dörderli iki grup hâlinde sekizli tampon (3,3 V giriş, 5 V çıkış için 74HCT244)",
    "Each OE turns on its four outputs while it is low: tie both to ground for buffers that are always on. The two groups run in opposite directions round the package.":
        "Her OE düşükken kendi dört çıkışını açar: hep açık tamponlar için ikisini de toprağa bağlayın. İki grup kılıfın çevresinde ters yönlerde sıralanır.",
    "Dual 4-bit binary counter": "Çift 4 bitlik ikili sayıcı",
    "It counts as CLK falls. CLR is active high: tie it low to count. 1QD into 2CLK makes one counter of eight bits.":
        "CLK düşerken sayar. CLR yüksekken etkindir: sayması için düşüğe bağlayın. 1QD'yi 2CLK'ye bağlarsanız sekiz bitlik tek sayıcı olur.",
    "Octal latch, inputs on one side and outputs on the other": "Sekizli tutucu (latch), girişler bir yanda, çıkışlar öbür yanda",
    "OE low turns the outputs on. While LE is high they follow the inputs, and they keep what was there when it falls.":
        "OE düşükken çıkışlar açıktır. LE yüksekken girişleri izlerler, düştüğü andaki değeri tutarlar.",
    "BCD to 7-segment decoder and driver, for common anode, 5 V": "BCD'den 7 segmente çözücü ve sürücü, ortak anot için, 5 V",
    "Its outputs pull a segment low, so the display is a common-anode one, with a resistor to each segment. LT, BI/RBO and RBI are active low: leave them open or tie them high.":
        "Çıkışları segmenti toprağa çeker; bu yüzden gösterge ortak anotlu olmalı ve her segmentte bir direnç bulunmalıdır. LT, BI/RBO ve RBI düşükken etkindir: boş bırakın ya da yükseğe bağlayın.",
    "Two 555 timers in one package": "Tek kılıfta iki 555 zamanlayıcı",
    "Its pins are not a 555's twice over: timer 1 runs down the left side and timer 2 up the right one. Tie a RESET that is not used to VCC, and put 10 nF from CTRL to GND.":
        "Bacakları iki ayrı 555'inki gibi dizilmez: 1. zamanlayıcı sol yandan aşağı, 2. zamanlayıcı sağ yandan yukarı gider. Kullanmadığınız RESET'i VCC'ye bağlayın, CTRL ile GND arasına 10 nF koyun.",
    "CMOS timer: a 555 that runs from 2 V and hardly drains a battery": "CMOS zamanlayıcı: 2 V'tan çalışan, pili neredeyse hiç tüketmeyen 555",
    "It is pinned like the NE555 and takes 15 V at most. Its output sinks 100 mA and gives only 10 mA.":
        "Bacakları NE555 gibidir, en çok 15 V alır. Çıkışı toprağa 100 mA çeker, ama yalnızca 10 mA verir.",
    "JFET-input op-amp, low noise, for a split supply": "JFET girişli op-amp, düşük gürültülü, çift besleme için",
    "Not a rail-to-rail part: on one low supply its input and its output cannot come near either rail. Leave pins 1, 5 and 8 open.":
        "Raydan raya çalışmaz: tek ve düşük bir beslemede girişi ve çıkışı iki uca da yaklaşamaz. 1, 5 ve 8. bacakları boş bırakın.",
    "Quad JFET-input op-amp, low noise, for a split supply": "JFET girişli dörtlü op-amp, düşük gürültülü, çift besleme için",
    "V+ is pin 4 and V- pin 11, not the corners. On one low supply its inputs and its outputs cannot come near either rail. The LM324 is the single-supply one.":
        "V+ 4. bacak, V- 11. bacaktır; köşelerde değildir. Tek ve düşük bir beslemede girişleri ve çıkışları iki uca da yaklaşamaz. Tek beslemeyle çalışanı LM324'tür.",
    "Dot or bar display driver: ten LEDs show how high a voltage is": "Nokta ya da çubuk gösterge sürücüsü: on LED bir gerilimin ne kadar olduğunu gösterir",
    "The LEDs need no resistors: one from REFOUT to REFADJ sets their current, about 12.5 divided by it. MODE on V+ gives a bar, left open a dot. The LM3915 (decibels) and the LM3916 (VU) are pinned the same.":
        "LED'lere direnç gerekmez: akımlarını REFOUT ile REFADJ arasındaki tek direnç belirler, yaklaşık 12,5 bölü o direnç. MODE V+'ya bağlıysa çubuk, boştaysa nokta gösterir. LM3915 (desibel) ve LM3916 (VU) aynı bacaklıdır.",
    "Makes a negative voltage from a positive one with two capacitors, 20 mA or so": "İki kondansatörle artı gerilimden eksi gerilim üretir, 20 mA kadar",
    "VOUT is as far below ground as V+ is above it. 10 uF from CAP+ to CAP-, and 10 uF from VOUT to GND with its plus on GND. LV goes to GND below 3.5 V and is left open above.":
        "V+ toprağın ne kadar üstündeyse VOUT o kadar altındadır. CAP+ ile CAP- arasına 10 uF, VOUT ile GND arasına artısı GND'de olacak biçimde 10 uF koyun. LV 3,5 V'un altında GND'ye bağlanır, üstünde boş bırakılır.",
    "RS-232 to 5 V logic, two channels each way": "RS-232 ile 5 V lojik arasında çevirici, her yönde iki kanal",
    "It needs four 1 uF capacitors: C1+ to C1-, C2+ to C2-, VS+ to VCC and VS- to GND, whose plus is on GND. The RS-232 side swings well past 5 V: only the T-IN and R-OUT pins go to a controller.":
        "Dört adet 1 uF kondansatör ister: C1+ ile C1-, C2+ ile C2-, VS+ ile VCC ve artısı GND'de olmak üzere VS- ile GND arasına. RS-232 yanı 5 V'un çok dışına çıkar: denetleyiciye yalnızca T-IN ve R-OUT bacakları gider.",
    "Switching regulator: boost, buck or inverting, 3 to 40 V": "Anahtarlamalı regülatör: yükseltici, düşürücü ya da evirici, 3 ila 40 V",
    "It is one chip of a converter: the coil, a fast diode such as a 1N5819, the divider to FB (1.25 V) and the current resistor at IPK come from the datasheet's sums. Keep them close to it.":
        "Bir çeviricinin yalnızca çipidir: bobin, 1N5819 gibi hızlı bir diyot, FB'ye giden bölücü (1,25 V) ve IPK'deki akım direnci belgesindeki hesaplardan gelir. Hepsini çipe yakın koyun.",
    "8-bit AVR, 8 kB flash, eleven I/O pins": "8 bitlik AVR, 8 kB flash, on bir G/Ç bacağı",
    "VCC is pin 1 and GND pin 14: turned round it is powered backwards. It is programmed through PA4 (SCK), PA5 (MISO), PA6 (MOSI) and RESET.":
        "VCC 1. bacak, GND 14. bacaktır: ters takılırsa ters beslenir. PA4 (SCK), PA5 (MISO), PA6 (MOSI) ve RESET üzerinden programlanır.",
    "8-channel 12-bit ADC, SPI": "8 kanallı 12 bit ADC, SPI",
    "It is pinned like the MCP3008 and reads four times as fine, but its program is another: a library for the one does not read the other.":
        "Bacakları MCP3008 gibidir ve dört kat ince okur, ama programı ayrıdır: birinin kütüphanesi öbürünü okumaz.",
    "Digital potentiometer, 10 kohm, 256 steps, SPI": "Dijital potansiyometre, 10 kohm, 256 kademe, SPI",
    "PW0 is the wiper. The voltage on PA0, PW0 and PB0 has to stay between VSS and VDD, and 1 mA is the most through the wiper. It starts in the middle every time.":
        "PW0 orta uçtur. PA0, PW0 ve PB0'daki gerilim VSS ile VDD arasında kalmalıdır; orta uçtan en çok 1 mA geçer. Her açılışta ortadan başlar.",
    "8-bit I/O expander, I2C": "8 bitlik G/Ç genişletici, I2C",
    "RESET has no pull-up of its own: tie it to VDD or the chip stays in reset. A0-A2 set its address, from 0x20.":
        "RESET'in kendi çekme direnci yoktur: VDD'ye bağlayın, yoksa çip sıfırlamada kalır. A0-A2 adresini belirler, 0x20'den başlar.",
    "Decade counter with ten decoded outputs": "Onluk sayıcı, on çözülmüş çıkışlı",
    "The outputs are not in order round the package: Q0 is pin 3.": (
        "Çıkışlar kılıf etrafında sırayla dizilmez: Q0, 3 numaralı pindir."
    ),
    "8-bit I/O expander, I2C (the chip on an LCD's I2C backpack)": (
        "8 bit G/Ç genişletici, I2C (LCD'lerin I2C sırt kartındaki entegre)"
    ),
    "The PCF8574A is pinned the same and answers at another address (0x38-0x3F, not "
    "0x20-0x27).": (
        "PCF8574A'nın dizilişi aynıdır, başka bir adreste yanıt verir (0x20-0x27 değil, "
        "0x38-0x3F)."
    ),
    "8-channel 10-bit ADC, SPI": "8 kanallı 10 bit ADC, SPI",
    "16-bit I/O expander, I2C": "16 bit G/Ç genişletici, I2C",
    "RESET has no pull-up of its own: tie it to VDD or the chip stays in reset. GPA7 and "
    "GPB7 are outputs only.": (
        "RESET'in kendi pull-up'ı yoktur: VDD'ye bağlayın, yoksa entegre resette kalır. "
        "GPA7 ve GPB7 yalnızca çıkıştır."
    ),
    "ESP32-WROOM-32 dev board, 38 pins, rows 25.4 mm apart": (
        "ESP32-WROOM-32 geliştirme kartı, 38 pin, sıralar arası 25,4 mm"
    ),
    "ESP32-C3 dev board, 30 pins, rows 22.86 mm apart": (
        "ESP32-C3 geliştirme kartı, 30 pin, sıralar arası 22,86 mm"
    ),
    "ATmega328P board, 30 pins, rows 15.24 mm apart": (
        "ATmega328P kartı, 30 pin, sıralar arası 15,24 mm"
    ),
    "ATmega328P board, 24 pins, rows 15.24 mm apart: 5 V at 16 MHz or 3.3 V at 8 MHz": (
        "ATmega328P kartı, 24 pin, sıralar 15,24 mm arayla: 16 MHz'de 5 V ya da 8 MHz'de "
        "3,3 V"
    ),
    "A4 and A5 (I2C) and A6 and A7 are on two pairs of pads inside the RAW row, off the "
    "0.1 inch grid: wire them on their own. The six pads at the end are its FTDI "
    "programming header. RAW is the regulator's input and VCC its output, 5 V or 3.3 V "
    "by the version. Clones share the 24 header pins; A4–A7 and the FTDI pads may sit "
    "elsewhere, so wire those from the board in your hand. The height of what is on the "
    "board is an estimate, and so is its colour; the pins, the rows and the board outline "
    "are measured.": (
        "A4 ve A5 (I2C) ile A6 ve A7, RAW sırasının içindeki iki çift pedde ve 0,1 inçlik "
        "ızgaranın dışındadır: bunları ayrıca kablolayın. Uçtaki altı ped FTDI programlama "
        "header'ıdır. RAW regülatörün girişi, VCC çıkışıdır; sürüme göre 5 V ya da 3,3 V. "
        "Klonlarda 24 header pini aynıdır; A4–A7 ve FTDI pedleri başka yerde olabilir, "
        "bu yüzden bunları elinizdeki karta bakarak kablolayın. Kartın üzerindekilerin yüksekliği ve rengi tahmindir; pinler, sıralar ve kart "
        "çerçevesi ölçülmüştür."
    ),
    "ATmega32U4 board with USB, 24 pins, rows 15.24 mm apart: 5 V at 16 MHz or 3.3 V at "
    "8 MHz": (
        "USB'li ATmega32U4 kartı, 24 pin, sıralar 15,24 mm arayla: 16 MHz'de 5 V ya da 8 MHz'de "
        "3,3 V"
    ),
    "VCC is the regulator's output and RAW its input. VCC is 5 V on the 16 MHz board and "
    "3.3 V on the 8 MHz one, and clones print it as VCC or as 5V: read which yours is before "
    "a 3.3 V part is wired to it. RST, between GND and VCC on the right row, resets when tied "
    "to GND. D14, D15 and D16 are MISO, SCK and MOSI, in that order down the right row. The "
    "USB socket stands a little past the end of the board. Clones are sold with the same 24 "
    "header pins, but check the names printed on yours against these. The height of what is "
    "on the board is an estimate, and so is its colour; the pins, the rows and the board "
    "outline are measured.": (
        "VCC regülatörün çıkışı, RAW girişidir. VCC, 16 MHz kartta 5 V, 8 MHz kartta 3,3 V'tur "
        "ve klonlar bunu VCC ya da 5V diye basar: 3,3 V'luk bir parçayı ona bağlamadan önce "
        "sizdekinin hangisi olduğuna bakın. Sağ sıradaki GND ile VCC arasındaki RST, GND'ye "
        "bağlandığında sıfırlar. D14, D15 ve D16 sırasıyla MISO, SCK ve MOSI'dir; sağ sırada "
        "yukarıdan aşağıya bu sırayla dizilirler. USB soketi kartın ucundan biraz taşar. "
        "Klonlar aynı 24 header pini ile satılır, ama üzerlerinde basılı isimleri bunlarla "
        "karşılaştırın. Kartın üzerindekilerin yüksekliği ve rengi tahmindir; pinler, sıralar "
        "ve kart çerçevesi ölçülmüştür."
    ),
    "Four channels between two logic levels, both ways: 12 pins, rows 10.16 mm apart": (
        "İki mantık seviyesi arasında iki yönlü dört kanal: 12 pin, sıralar 10,16 mm arayla"
    ),
    "HV takes the higher supply and LV the lower (5 V and 3.3 V, say), with GND; then "
    "HV1 is LV1 at the other level, and so on for all four. Each channel is a BSS138 "
    "with a 10k pull-up to each side, so a rising edge is only as quick as that 10k "
    "makes it. The height of what is on the board is an estimate, and so is its colour; "
    "the pins, the rows and the board outline are measured.": (
        "HV yüksek beslemeye, LV düşük beslemeye bağlanır (örneğin 5 V ve 3,3 V), GND ile "
        "birlikte; böylece HV1, LV1'in öbür seviyedeki karşılığıdır, dört kanalın hepsinde "
        "de böyle. Her kanal, iki yanında birer 10k pull-up olan bir BSS138'dir; yükselen "
        "kenar ancak o 10k'nın izin verdiği kadar hızlıdır. Kartın üzerindekilerin "
        "yüksekliği ve rengi tahmindir; pinler, sıralar ve kart çerçevesi ölçülmüştür."
    ),
    "Current, voltage and power on I2C, through a 0.1 ohm shunt: up to 26 V and ±3.2 A": (
        "I2C üzerinden akım, gerilim ve güç, 0,1 ohm'luk şönt üzerinden: en çok 26 V ve "
        "±3,2 A"
    ),
    "The board prints pin 1 as VIN: it is VCC, the logic supply, 3 to 5 V. The current "
    "to measure goes in at VIN+ and out at VIN-, on these pins or on the terminal "
    "block, which carries the same two. Its address is 0x40 until A0 or A1 is bridged "
    "on the back, and the two STEMMA QT sockets carry the same I2C. The height of what "
    "is on the board is an estimate, and so is its colour; the pins, the rows and the "
    "board outline are measured.": (
        "Kart 1. pinin yanına VIN yazar: bu pin VCC'dir, 3-5 V'luk mantık beslemesi. "
        "Ölçülecek akım VIN+ pininden girer, VIN- pininden çıkar; bu pinlerde ya da aynı "
        "ikisini taşıyan klemenste. Arkadaki A0 ya da A1 köprülenene kadar adresi 0x40'tır; "
        "iki STEMMA QT soketi de aynı I2C hattını taşır. Kartın üzerindekilerin yüksekliği "
        "ve rengi tahmindir; pinler, sıralar ve kart çerçevesi ölçülmüştür."
    ),
    "VCC is the logic supply, 3 to 5 V. The current to measure goes in at VIN+ and out "
    "at VIN-, on these pins or on the terminal block, which carries the same two. Its "
    "address is 0x40 until A0 or A1 is bridged. Clones such as the purple CJMCU-219 "
    "usually keep this header order; measure your board's size and header position "
    "before placing. The height of what is on the board is an estimate, and so is its "
    "colour; the pins, the rows and the board outline are measured.": (
        "VCC, 3-5 V'luk mantık beslemesidir. Ölçülecek akım VIN+ pininden girer, VIN- "
        "pininden çıkar; bu pinlerde ya da aynı ikisini taşıyan klemenste. A0 ya da A1 "
        "köprülenene kadar adresi 0x40'tır. Mor CJMCU-219 gibi klonlar genellikle bu header "
        "sırasını korur; yerleştirmeden önce kartınızın boyutunu ve header'ın yerini ölçün. "
        "Kartın üzerindekilerin yüksekliği ve rengi tahmindir; pinler, sıralar ve kart "
        "çerçevesi ölçülmüştür."
    ),
    "ESP8266 board, 30 pins, rows 22.86 mm apart": (
        "ESP8266 kartı, 30 pin, sıralar arası 22,86 mm"
    ),
    "Its pins are 3.3 V logic. VIN is the 5 V rail: USB feeds it through a Schottky "
    "diode, or feed it yourself. D3, D4 and D8 are GPIO0, GPIO2 and GPIO15, which "
    "choose how it boots: nothing may hold D3 or D4 low, or D8 high, as it starts. SD0 "
    "to SD3, CMD and CLK are the module's flash: leave them free. LoLin's wider \"V3\", "
    "rows 27.94 mm apart, is another board. The height of what is on the board is an "
    "estimate, and so is its colour; the pins, the rows and the board outline are "
    "measured.": (
        "Pinleri 3,3 V mantık seviyesindedir. VIN 5 V hattıdır: USB onu bir Schottky diyot "
        "üzerinden besler, ya da siz besleyin. D3, D4 ve D8, kartın nasıl açılacağını seçen "
        "GPIO0, GPIO2 ve GPIO15'tir: açılırken hiçbir şey D3'ü ya da D4'ü low'a, D8'i "
        "high'a çekmemelidir. SD0-SD3, CMD ve CLK modülün flash hattıdır: bunları boş "
        "bırakın. LoLin'in daha geniş \"V3\" kartı, sıraları 27,94 mm arayla, başka bir "
        "karttır. Kartın üzerindekilerin yüksekliği ve rengi tahmindir; pinler, sıralar ve "
        "kart çerçevesi ölçülmüştür."
    ),
    "Temperature, humidity and pressure on I2C or SPI, 3 to 5 V": (
        "I2C ya da SPI üzerinden sıcaklık, nem ve basınç, 3-5 V"
    ),
    "Temperature and pressure on I2C or SPI, 3 to 5 V": (
        "I2C ya da SPI üzerinden sıcaklık ve basınç, 3-5 V"
    ),
    "VIN takes 3 to 5 V and 3Vo gives out the board's 3.3 V. For I2C, SCK is SCL and "
    "SDI is SDA, with CS left alone: the address is 0x77, or 0x76 with SDO to GND. For "
    "SPI, SDO is the data out. The height of what is on the board is an estimate, and "
    "so is its colour; the pins, the rows and the board outline are measured.": (
        "VIN 3-5 V alır, 3Vo kartın 3,3 V'unu verir. I2C için SCK SCL, SDI SDA'dır; CS'ye "
        "dokunmayın: adres 0x77'dir, SDO GND'ye bağlıysa 0x76. SPI için SDO veri çıkışıdır. "
        "Kartın üzerindekilerin yüksekliği ve rengi tahmindir; pinler, sıralar ve kart "
        "çerçevesi ölçülmüştür."
    ),
    "VIN takes 3 to 5 V and 3Vo gives out the board's 3.3 V. For I2C, SCK is SCL and "
    "SDI is SDA, with CS left alone: the address is 0x77, or 0x76 with SDO to GND. For "
    "SPI, SDO is the data out. The two STEMMA QT sockets carry the same I2C. The height "
    "of what is on the board is an estimate, and so is its colour; the pins, the rows "
    "and the board outline are measured.": (
        "VIN 3-5 V alır, 3Vo kartın 3,3 V'unu verir. I2C için SCK SCL, SDI SDA'dır; CS'ye "
        "dokunmayın: adres 0x77'dir, SDO GND'ye bağlıysa 0x76. SPI için SDO veri çıkışıdır. "
        "İki STEMMA QT soketi de aynı I2C hattını taşır. Kartın üzerindekilerin yüksekliği "
        "ve rengi tahmindir; pinler, sıralar ve kart çerçevesi ölçülmüştür."
    ),
    "Adafruit BME280 (original)": (
        "Adafruit BME280 (orijinal)"
    ),
    "Adafruit BMP280 (original)": (
        "Adafruit BMP280 (orijinal)"
    ),
    "ESP32-WROOM-32 dev board, 30 pins, rows 25.4 mm apart": (
        "ESP32-WROOM-32 geliştirme kartı, 30 pin, sıralar arası 25,4 mm"
    ),
    "Sold by many makers: the 30 pins and their order are fixed, the parts' places vary "
    "from one to the next, and this drawing is one of them to about half a millimetre. "
    "The 38-pin ESP32-DevKitC is a different board with its own entry: count your pins. "
    "Its pins are 3.3 V; VIN takes 5 V. VP, VN, D34 and D35 are inputs only, and "
    "nothing may hold D12 high as it starts (it sets the flash voltage). The height of "
    "what is on the board is an estimate, and so is its colour; the pins, the rows and "
    "the board outline are measured.": (
        "Birçok üretici satar: 30 pin ve sıraları sabittir, parçaların yeri birinden "
        "ötekine değişir ve bu çizim yaklaşık yarım milimetreyle onlardan biridir. 38 pinli "
        "ESP32-DevKitC başka bir karttır ve kendi girdisi vardır: pinlerinizi sayın. "
        "Pinleri 3,3 V'tur; VIN 5 V alır. VP, VN, D34 ve D35 yalnızca giriştir; açılırken "
        "hiçbir şey D12'yi high'a çekmemelidir (flash gerilimini o seçer). Kartın "
        "üzerindekilerin yüksekliği ve rengi tahmindir; pinler, sıralar ve kart çerçevesi "
        "ölçülmüştür."
    ),
    "STM32 board, 40 pins, rows 15.24 mm apart": "STM32 kartı, 40 pin, sıralar arası 15,24 mm",
    "The board prints A0 for PA0, B12 for PB12 and C13 for PC13, and G, 3.3, R and VB for GND, 3V3, RST and the clock's battery. Its pins give 3.3 V. PA0 to PA7, PB0, PB1, PB5 and PC13 to PC15 take no more than that; the others take 5 V as inputs. PC13 is the board's own LED, lit while the pin is low. The 5V pin is wired straight to the USB: never feed both. A new one takes its program from an ST-Link on its four end pins. The height of what is on the board is an estimate, and so is its colour; the pins, the rows and the board outline are measured.": "Kartın üzerinde PA0 yerine A0, PB12 yerine B12, PC13 yerine C13 yazar; GND, 3V3, RST ve saat pili için de G, 3.3, R ve VB. Pinleri 3,3 V verir. PA0–PA7, PB0, PB1, PB5 ve PC13–PC15 bundan fazlasını kaldırmaz; ötekiler giriş olarak 5 V alabilir. PC13 kartın kendi LED'idir, pin düşükken yanar. 5V pini doğrudan USB'ye bağlıdır: ikisini birden beslemeyin. Yeni bir kart programını uçtaki dört pinden, bir ST-Link ile alır. Kartın üzerindekilerin yüksekliği ve rengi tahminidir; pinler, sıralar ve kart ölçüsü ölçülmüştür.",
    "Programmed over its own four end pins, with an ST-Link. In the Arduino IDE it is ST's STM32 core.": "Programı, uçtaki dört pininden bir ST-Link ile yüklenir. Arduino IDE'de ST'nin STM32 çekirdeği kullanılır.",
    "RP2040 board, 40 pins, rows 17.78 mm apart": "RP2040 kartı, 40 pin, sıralar arası 17,78 mm",
    "ESP8266 board, 16 pins, rows 22.86 mm apart": (
        "ESP8266 kartı, 16 pin, sıralar arası 22,86 mm"
    ),
    "Stepper motor driver, 8-35 V, 1 A per coil (2 A with cooling), rows 12.7 mm apart": (
        "Step motor sürücüsü, 8-35 V, bobin başına 1 A (soğutmayla 2 A), sıralar arası 12,7 mm"
    ),
    "Set the current limit with the trimmer before a motor is connected. The red and green "
    "StepStick boards sold as A4988 have these pins and not this layout. The height of what "
    "is on the board is an estimate, and so is its colour; the pins, the rows and the board "
    "outline are measured.": (
        "Motor bağlanmadan önce akım sınırını trimerle ayarlayın. A4988 adıyla satılan kırmızı "
        "ve yeşil StepStick kartlarında bu pinler var, bu yerleşim yok. Kartın üstündekilerin "
        "yüksekliği tahmindir, rengi de öyle; pinler, sıralar ve kart çevresi ölçülmüştür."
    ),
    "Stepper motor driver, 8.2-45 V, 1.5 A per coil (2.2 A with cooling), rows 12.7 mm "
    "apart": (
        "Step motor sürücüsü, 8,2-45 V, bobin başına 1,5 A (soğutmayla 2,2 A), sıralar arası "
        "12,7 mm"
    ),
    "Set the current limit with the trimmer before a motor is connected. The height of what "
    "is on the board is an estimate, and so is its colour; the pins, the rows and the board "
    "outline are measured.": (
        "Motor bağlanmadan önce akım sınırını trimerle ayarlayın. Kartın üstündekilerin "
        "yüksekliği tahmindir, rengi de öyle; pinler, sıralar ve kart çevresi ölçülmüştür."
    ),
    "ESP32-C3 board, 14 pins, rows 15.24 mm apart": (
        "ESP32-C3 kartı, 14 pin, sıralar arası 15,24 mm"
    ),
    "The USB-C socket stands about 1.8 mm past the end of the board. The height of what is "
    "on the board is an estimate, and so is its colour; the pins, the rows and the board "
    "outline are measured.": (
        "USB-C soketi kartın ucundan yaklaşık 1,8 mm taşar. Kartın üstündekilerin yüksekliği "
        "tahmindir, rengi de öyle; pinler, sıralar ve kart çevresi ölçülmüştür."
    ),
    "ESP32-S3 dev board, 44 pins, rows 22.86 mm apart": (
        "ESP32-S3 geliştirme kartı, 44 pin, sıralar arası 22,86 mm"
    ),
    "The pins are the same on revision 1.0 and 1.1; the RGB LED is on IO48 on 1.0 and IO38 "
    "on 1.1. Clones with a USB-C socket or fewer pins are other boards. The height of what "
    "is on the board is an estimate, and so is its colour; the pins, the rows and the board "
    "outline are measured.": (
        "Pinler 1.0 ve 1.1 sürümlerinde aynıdır; RGB LED 1.0'da IO48'e, 1.1'de IO38'e bağlıdır. "
        "USB-C soketli veya daha az pinli klonlar başka kartlardır. Kartın üstündekilerin "
        "yüksekliği tahmindir, rengi de öyle; pinler, sıralar ve kart çevresi ölçülmüştür."
    ),
    "RP2040 board, 14 pins, rows 15.24 mm apart": (
        "RP2040 kartı, 14 pin, sıralar arası 15,24 mm"
    ),
    "The USB-C socket stands about 1.4 mm past the end of the board. The height of what is "
    "on the board is an estimate, and so is its colour; the pins, the rows and the board "
    "outline are measured.": (
        "USB-C soketi kartın ucundan yaklaşık 1,4 mm taşar. Kartın üstündekilerin yüksekliği "
        "tahmindir, rengi de öyle; pinler, sıralar ve kart çevresi ölçülmüştür."
    ),
    "Humidity and temperature sensor, 20-90 %RH, 0-50 degrees C, single wire": (
        "Nem ve sıcaklık sensörü, %20-90 bağıl nem, 0-50 derece, tek hat"
    ),
    "Humidity and temperature sensor, 0-100 %RH, -40 to 80 degrees C, single wire": (
        "Nem ve sıcaklık sensörü, %0-100 bağıl nem, -40 ile 80 derece arası, tek hat"
    ),
    "Also sold on a small board with three pins, in more than one order: on one of those, "
    "go by what the board itself has printed beside each pin.": (
        "Üç pinli küçük bir kart üzerinde de satılır ve pin sırası birden fazladır: öyle "
        "birindeyse her pinin yanında kartın kendi üstünde yazana göre bağlayın."
    ),
    "KiCad's AM2302 symbol calls pin 3 GND; Aosong's datasheet says it is not connected, "
    "and so does this. Also sold on a small board with three pins: on one of those, go by "
    "what the board itself has printed.": (
        "KiCad'in AM2302 sembolü 3. pine GND der; Aosong'un veri sayfası bağlı olmadığını "
        "söyler, burada da öyle. Üç pinli küçük bir kart üzerinde de satılır: öyle "
        "birindeyse kartın kendi üstünde yazana göre bağlayın."
    ),
    "The height of what is on the board is an estimate, and so is its colour; the "
    "pins, the rows and the board outline are measured.": (
        "Kartın üstündekilerin yüksekliği tahmindir, rengi de öyle; pinler, sıralar ve "
        "kart çevresi ölçülmüştür."
    ),
    "Clones called 'ESP32 DevKit' come with 30 or 38 pins and more than one row "
    "spacing: count your pins and measure across the rows. The height of what is on "
    "the board is an estimate, and so is its colour; the pins, the rows and the board "
    "outline are measured.": (
        "'ESP32 DevKit' adıyla satılan klonlar 30 ya da 38 pinli ve birden çok sıra "
        "aralığıyla gelir: pinlerinizi sayın ve sıralar arasını ölçün. Kartın "
        "üstündekilerin yüksekliği tahmindir, rengi de öyle; pinler, sıralar ve kart "
        "çevresi ölçülmüştür."
    ),
    "The 6-pin ICSP header, if fitted, stands taller. The height of what is on the "
    "board is an estimate, and so is its colour; the pins, the rows and the board "
    "outline are measured.": (
        "6 pinli ICSP başlığı takılıysa daha yüksekte durur. Kartın üstündekilerin "
        "yüksekliği tahmindir, rengi de öyle; pinler, sıralar ve kart çevresi ölçülmüştür."
    ),
    # -- the step bar (ui/workflow.py) -----------------------------------------
    "Circuit": "Devre",
    "Placement": "Yerleşim",
    "Wiring": "Kablolama",
    "Checks": "Kontrol",
    "Build": "Montaj",
    "Menus: File, Edit, View and the rest. Alt opens them too.": (
        "Menüler: Dosya, Düzen, Görünüm ve diğerleri. Alt tuşu da açar."
    ),
    "Not saved": "Kaydedilmedi",
    "Drawing &Tools": "Çi&zim Araçları",
    "Align and Distri&bute": "&Hizala ve Dağıt",
    "Alig&n on Board": "Kartta &Hizala ve Dağıt",
    "Line up the selected parts' left edges on the board.": "Seçili parçaların sol kenarlarını kartta hizalar.",
    "Line up the selected parts' right edges on the board.": "Seçili parçaların sağ kenarlarını kartta hizalar.",
    "Line up the selected parts' top edges on the board.": "Seçili parçaların üst kenarlarını kartta hizalar.",
    "Line up the selected parts' bottom edges on the board.": "Seçili parçaların alt kenarlarını kartta hizalar.",
    "Space the selected parts evenly left to right on the board.": "Seçili parçaları kartta soldan sağa eşit aralıklı dağıtır.",
    "Space the selected parts evenly top to bottom on the board.": "Seçili parçaları kartta yukarıdan aşağıya eşit aralıklı dağıtır.",
    "Aligned {count} parts": "{count} parça hizalandı",
    "Distributed {count} parts": "{count} parça dağıtıldı",
    "Align &Left": "&Sola Hizala",
    "Align &Right": "Sa&ğa Hizala",
    "Align &Top": "&Üste Hizala",
    "Align &Bottom": "&Alta Hizala",
    "Distribute &Horizontally": "&Yatay Dağıt",
    "Distribute &Vertically": "&Dikey Dağıt",
    "Line up the selected symbols' left edges on the sheet.": (
        "Şemada seçili sembollerin sol kenarlarını hizalar."
    ),
    "Line up the selected symbols' right edges on the sheet.": (
        "Şemada seçili sembollerin sağ kenarlarını hizalar."
    ),
    "Line up the selected symbols' top edges on the sheet.": (
        "Şemada seçili sembollerin üst kenarlarını hizalar."
    ),
    "Line up the selected symbols' bottom edges on the sheet.": (
        "Şemada seçili sembollerin alt kenarlarını hizalar."
    ),
    "Space the selected symbols evenly left to right on the sheet.": (
        "Şemada seçili sembolleri soldan sağa eşit aralıklı dağıtır."
    ),
    "Space the selected symbols evenly top to bottom on the sheet.": (
        "Şemada seçili sembolleri yukarıdan aşağıya eşit aralıklı dağıtır."
    ),
    "Ren&umber Parts": "Parçaları Yeniden N&umaralandır",
    "Renumber every part left to right, top to bottom on the sheet in one undo step.": (
        "Şemadaki bütün parçaları soldan sağa, yukarıdan aşağıya tek adımda yeniden numaralandırır."
    ),
    "Export Schematic": "Şemayı Dışa Aktar",
    "Page size": "Sayfa boyutu",
    "Auto (fit drawing)": "Otomatik (çizime sığdır)",
    "Include title block": "Başlık bloğunu ekle",
    "Title": "Başlık",
    "Revision": "Sürüm",
    "Date": "Tarih",
    "Sheet": "Sayfa",
    "Export…": "Dışa Aktar…",
    "R&otate": "Dö&ndür",
    "Fl&ip": "&Çevir",
    "&Place on the Board": "Karta &Yerleştir",
    "Float the &Panel": "Paneli Ayı&r",
    "Back to the &Window": "Pencereye &Geri Al",
    "Zoom In": "Yakınlaştır",
    "Zoom Out": "Uzaklaştır",
    "Search Commands…": "Komut Ara…",
    "Search or run a command…": "Komut arayın ya da çalıştırın…",
    "Every command by its name, and any part or net (Ctrl+K).": (
        "Her komut adıyla; her parça ve net de (Ctrl+K)."
    ),
    "Type a command, a part or a net…": "Bir komut, parça ya da net yazın…",
    "Recent Commands": "Son kullanılan komutlar",
    "Recent Files": "Son açılan dosyalar",
    # Settings (ui/settings.py) and the menus it took the preferences from.
    "Settings": "Ayarlar",
    "Settin&gs…": "Ayar&lar…",
    "Every preference of the window in one place, each said in a sentence, with a search.": "Pencerenin bütün tercihleri tek yerde; her biri bir cümleyle anlatılır, aranarak bulunur.",
    "Search settings…": "Ayarlarda ara…",
    "Ctrl+, opens Settings from anywhere.": "Ctrl+, Ayarları her yerden açar.",
    "Settings matching “{text}”": "“{text}” ile eşleşen ayarlar",
    "Nothing matches. Try another word, in English or Turkish.": "Eşleşen ayar yok. Türkçe ya da İngilizce başka bir sözcük deneyin.",
    "Go to": "Git",
    "Canvas": "Tuval",
    "Start on &Home": "Açılışta &Ana Sayfayı Göster",
    "Open on Home, with the examples and the boards you had open last.": "Uygulama ana sayfada, örneklerle ve son açtığınız kartlarla açılır.",
    "General": "Genel",
    "The language, how the window opens and what the wheel does.": "Dil, pencerenin nasıl açıldığı ve tekerleğin ne yaptığı.",
    "Appearance": "Görünüş",
    "Kept on this computer, the same for every board.": "Bu bilgisayarda saklanır; her kartta aynıdır.",
    "Shown on the Board": "Kartta Gösterilenler",
    "The same switches as the Show button in the board's corner.": "Kartın köşesindeki Göster düğmesiyle aynı anahtarlar.",
    "How Auto-wire wires every board you open on this computer.": "Otomatik kablolamanın bu bilgisayarda açtığınız her kartı nasıl kabloladığı.",
    "Files and Updates": "Dosyalar ve Güncellemeler",
    "Saving, and whether to look for a new version.": "Kaydetme ve yeni bir sürüm olup olmadığına bakılması.",
    "At next start": "Yeniden açılınca",
    "Language": "Dil",
    "The language of the menus, the tips and the build guide.": "Menülerin, ipuçlarının ve montaj rehberinin dili.",
    "Start on Home": "Açılışta Ana Sayfa",
    "Zoom with the wheel, or scroll with it and zoom with Ctrl+wheel.": "Tekerlekle yakınlaştırın ya da tekerlekle kaydırıp Ctrl+tekerlekle yakınlaştırın.",
    "The window's colours. Changes at once.": "Pencerenin renkleri. Hemen değişir.",
    "Reduce Motion": "Hareketi Azalt",
    "Panels, menus and the board appear in place, without sliding or fading.": "Paneller, menüler ve kart kaymadan, solmadan yerinde belirir.",
    "Board Colour": "Kart Rengi",
    "Draw every board in this colour in this window; the file keeps its own.": "Bu pencerede her kart bu renkte çizilir; dosyadaki renk değişmez.",
    "The lines between pins that still have to be joined.": "Henüz birleştirilmesi gereken pinler arasındaki çizgiler.",
    "The letters and numbers along the board's edges.": "Kartın kenarları boyunca yazan harfler ve sayılar.",
    "Not chosen yet": "Henüz seçilmedi",
    "Hidden Update": "Gizlenen Güncelleme",
    "You hid version {version}, so it is not offered again.": "{version} sürümünü gizlediniz; bu yüzden yeniden önerilmiyor.",
    "Offer It Again": "Yeniden Öner",
    "Suggested for {step}": "{step} için öneriler",
    "Suggested": "Öneriler",
    "Commands": "Komutlar",
    "to move": "ile gezinin",
    "to run": "ile çalıştırın",
    "to close": "ile kapatın",
    "Run": "Çalıştır",
    "Part on the board": "Karttaki parça",
    "Part in the design": "Tasarımdaki parça",
    "Properties": "Özellikler",
    "{count} selected": "{count} seçili",
    "{count} pins": "{count} pin",
    "Placing a part": "Parça yerleştiriliyor",
    "Click the board where pin 1 goes. Esc cancels.": (
        "1. pinin gideceği yere tıklayın. Esc iptal eder."
    ),
    "{cols} × {rows} holes": "{cols} × {rows} delik",
    "More": "Diğer",
    "Everything a right-click on the selection offers.": (
        "Seçimde sağ tıklamanın sunduğu her şey."
    ),
    "Connect": "Bağla",
    "Rearrange": "Yeniden Diz",
    # What an accepting button says, rather than OK.
    "Use This Board": "Bu Kartı Kullan",
    "Use This Part": "Bu Parçayı Kullan",
    "Create Project": "Projeyi Oluştur",
    "Redo Their Wiring…": "Kablolamalarını Yeniden Yap…",
    "Wire Beside It": "Eskisinin Yanına Kablola",
    "3D": "3D",
    "Everything the three checks found, worst first (Ctrl+7).": (
        "Üç denetimin bulduğu her şey, en ciddisi önce (Ctrl+7)."
    ),
    "No problems": "Sorun yok",
    "Ready to build": "Montaja hazır",
    "{count} ring of wires, each over another's end: none can go in first": (
        "her biri bir başkasının ucunun üzerinden geçen {count} tel halkası: hiçbiri önce "
        "döşenemez"
    ),
    "{count} rings of wires, each over another's end: none can go in first": (
        "her biri bir başkasının ucunun üzerinden geçen {count} tel halkası: hiçbiri önce "
        "döşenemez"
    ),
    "{count} place a wire lies over a pin": "bir telin bir pinin üzerinden geçtiği {count} yer",
    "{count} places a wire lies over a pin": "bir telin bir pinin üzerinden geçtiği {count} yer",
    "{count} place a wire lies over where other copper ends": (
        "bir telin başka bir bakırın bittiği yerin üzerinden geçtiği {count} yer"
    ),
    "{count} places a wire lies over where other copper ends": (
        "bir telin başka bir bakırın bittiği yerin üzerinden geçtiği {count} yer"
    ),
    "{count} wire stacked three or more deep": "üç ya da daha çok kat üst üste binen {count} tel",
    "{count} wires stacked three or more deep": "üç ya da daha çok kat üst üste binen {count} tel",
    "{count} wire": "{count} tel",
    "{count} wires": "{count} tel",
    "{count} bend": "{count} büküm",
    "{count} bends": "{count} büküm",
    "{count} solder trace": "{count} lehim yolu",
    "{count} solder traces": "{count} lehim yolu",
    "{count} pin": "{count} pin",
    "{count} end of other copper": "başka bakırın {count} ucu",
    "{count} ends of other copper": "başka bakırın {count} ucu",
    "{count} crossing": "{count} kesişme",
    "{count} crossings": "{count} kesişme",
    "stacked over {count} wire": "{count} telin üstünde",
    "stacked over {count} wires": "{count} telin üstünde",
    "Select these wires on the board.": "Bu telleri kartta seçer.",
    "Redo Wiring Without This Wire": "Bu Tel Olmadan Yeniden Kablola",
    "Try every wiring style…": "Her kablolama tarzını deneyin…",
    "Wires the board once in each style and offers the one easiest to build. It takes several times as long as Auto-wire; Cancel keeps the best found so far.": (
        "Kartı her tarzda bir kez kablolar ve yapması en kolay olanı önerir. Otomatik "
        "Kablolamadan birkaç kat uzun sürer; İptal o ana kadar bulunan en iyisini tutar."
    ),
    "It is the wiring already on the board, so nothing changed.": (
        "Bu, kartta zaten olan kablolama; hiçbir şey değişmedi."
    ),
    "Wire the board in “{style}”?": "Kart “{style}” tarzında kablolansın mı?",
    "Use This Wiring": "Bu Kablolamayı Kullan",
    "Wiring in “{style}”": "“{style}” tarzında kablolama",
    "Wiring in “{style}” ({number} of {total})…": "“{style}” tarzında kablolanıyor ({number}/{total})…",
    "stopped after {count} of {total} styles": "{total} tarzın {count} tanesinden sonra durduruldu",
    "Wires this net again, keeping clear of the holes this wire lies across, so the same wire cannot come back.": (
        "Bu neti yeniden kablolar ve bu telin üzerinden geçtiği deliklerden uzak durur; "
        "böylece aynı tel geri gelemez."
    ),
    "Without the wire {start} → {end}: nothing new lies across its holes.": (
        "{start} → {end} teli olmadan: yeni bakırın hiçbiri onun deliklerinin üzerinden geçmez."
    ),
    "{count} connection could not be wired without it.": "Bu tel olmadan {count} bağlantı kablolanamadı.",
    "{count} connections could not be wired without it.": "Bu tel olmadan {count} bağlantı kablolanamadı.",
    "Wire every connection not wired yet, in the Wiring Style. The copper already there "
    "stays, and one Ctrl+Z takes back what it lays. When everything is wired, it offers to "
    "wire it all again.": (
        "Henüz kablolanmamış her bağlantıyı Kablolama Tarzı'na göre kablolar. Var olan bakır "
        "yerinde kalır; döşediğini tek bir Ctrl+Z geri alır. Her şey zaten kabloluysa hepsini "
        "yeniden kablolamayı önerir."
    ),
    "Wire only the connections of the parts or nets selected, and leave the rest.": (
        "Yalnızca seçili parçaların ya da netlerin bağlantılarını kablolar, gerisine dokunmaz."
    ),
    "What Auto-wire reaches for first: solder traces, wires, bent legs, or a balance of "
    "them.": (
        "Otomatik kablolamanın önce neye başvurduğu: lehim yolları, teller, bükülmüş bacaklar "
        "ya da bunların dengesi."
    ),
    "What a solder trace does where it meets copper it may not cross.": (
        "Lehim yolunun geçemeyeceği bir bakırla karşılaştığında ne yaptığı."
    ),
    "Take up the wiring of the selected parts or nets and lay it again. Asked first; one "
    "Ctrl+Z puts it back.": (
        "Seçili parçaların ya da netlerin kablolamasını söküp yeniden döşer. Önce sorar; tek "
        "bir Ctrl+Z geri getirir."
    ),
    "Take up copper joined to nothing: what a moved part leaves behind at its old pins.": (
        "Hiçbir şeye bağlı olmayan bakırı söker: taşınan bir parçanın eski pinlerinde "
        "bıraktığı bakır."
    ),
    "Co&mpare With Before": "Ö&ncesiyle Karşılaştır",
    "Draw the wiring as it was before the last Auto-wire or Redo Wiring, dashed, over the "
    "wiring there now.": (
        "Son Otomatik Kablolama ya da Kablolamayı Yeniden Yap öncesindeki kablolamayı, şimdiki "
        "kablolamanın üzerine kesikli çizer."
    ),
    "Dashed: the wiring before the last Auto-wire or Redo Wiring. Wiring ▸ Compare With "
    "Before again hides it.": (
        "Kesikli çizgiler: son Otomatik Kablolama ya da Kablolamayı Yeniden Yap öncesindeki "
        "kablolama. Kablolama ▸ Öncesiyle Karşılaştır yeniden seçilince gizlenir."
    ),
    "Of the copper on these nets: {kept} left exactly as it is, {gone} taken up, {laid} "
    "laid new. Copper with no net assigned is left alone.": (
        "Bu netlerin bakırından {kept} parça olduğu gibi kalır, {gone} parça sökülür, {laid} "
        "parça yeniden döşenir. Neti atanmamış bakıra dokunulmaz."
    ),
    "{gone} taken up, {laid} laid, {kept} unchanged": (
        "{gone} söküldü, {laid} döşendi, {kept} değişmedi"
    ),
    "In “{style}”, for these nets only.": "“{style}” tarzında, yalnızca bu netler için.",
    "The style the whole board is wired in.": "Bütün kartın kablolandığı tarz.",
    "This net only. The Wiring Style menu stays as it is.": (
        "Yalnızca bu net. Kablolama Tarzı menüsü olduğu gibi kalır."
    ),
    "{count} wire to look at": "bakılacak {count} tel",
    "{count} wires to look at": "bakılacak {count} tel",
    "Not wrong: wiring that works and is harder to build than it has to be. Click a row to select its wires.": (
        "Yanlış değil: çalışan ama gerektiğinden zor kurulan kablolama. Tellerini seçmek "
        "için bir satıra tıklayın."
    ),
    "Faces": "Yüzler",
    "{count} net off its face": "{count} net başka yüzde",
    "{count} nets off their face": "{count} net başka yüzde",
    "Not a problem: a face a net prefers is a price, not a rule, and Auto-wire gave it up where it had to. Click a row to light its net.": (
        "Sorun değil: bir netin tercih ettiği yüz bir kural değil, bir bedeldir; Otomatik "
        "Kablola ondan gerektiği yerde vazgeçti. Netini yakmak için bir satıra tıklayın."
    ),
    "{count} net wired off the face it prefers: why is in Problems": (
        "{count} net tercih ettiği yüzün dışında kablolandı: nedeni Sorunlar'da"
    ),
    "{count} nets wired off the face they prefer: why is in Problems": (
        "{count} net tercih ettiği yüzün dışında kablolandı: nedenleri Sorunlar'da"
    ),
    "{count} to wire": "{count} kablolanacak",
    "Matches the circuit: {matched} of {total} nets": "Devreyle uyuşan net: {matched}/{total}",
    "{matched}/{total} nets match": "{matched}/{total} net uyuşuyor",
    "{count} to look at": "bakılacak {count}",
    "{count} at the bench": "tezgâhta {count} kontrol",
    "Select and move parts. Esc comes back to it from any tool.": (
        "Parçaları seçin ve taşıyın. Esc her araçtan buraya döner."
    ),
    "Show": "Göster",
    "What the board shows: the connections still missing, hole addresses, pin names, values.": (
        "Kartta görünenler: eksik bağlantılar, delik adresleri, pin adları, değerler."
    ),
    "Save the board (Ctrl+S).": "Kartı kaydedin (Ctrl+S).",
    "Add a Part…": "Parça Ekle…",
    "Choose a Board…": "Kart Seç…",
    "Connect the Pins": "Pinleri Bağla",
    # -- a net's class and state in the Nets panel -------------------------------------
    "signal": "sinyal",
    "ground": "toprak",
    "power": "güç",
    "not placed": "yerleşmedi",
    "Connect {pin} to {net}": "{pin} pinini {net} netine bağla",
    "Connect {pin} to a Net by Name…": "{pin} pinini adıyla bir nete bağla…",
    # -- empty panels (ui/emptystate.py): what will be here, and how it gets here ------
    "No nets yet": "Henüz net yok",
    "Join two pins with Connect, on the schematic or the board. Pins joined together make "
    "a net.": (
        "İki pini Bağla ile birleştirin, şemada ya da kartta. Birbirine bağlı pinler bir net "
        "olur."
    ),
    "No parts yet": "Henüz parça yok",
    "Parts you add show up here with their values. It becomes your shopping list.": (
        "Eklediğiniz parçalar değerleriyle burada görünür. Alışveriş listeniz olur."
    ),
    "Draw your circuit here": "Devrenizi buraya çizin",
    "Add parts from the Library, then join their pins with Connect. The board comes later.": (
        "Kütüphaneden parça ekleyin, sonra pinlerini Bağla ile birleştirin. Kart sonra gelir."
    ),
    "Open an Example…": "Örnek Aç…",
    "The guide writes itself": "Rehber kendini yazar",
    "Once parts are on the board, this becomes the soldering order, one step at a time.": (
        "Parçalar karta yerleşince burası lehimleme sırası olur, adım adım."
    ),
    "{count} part is not on the board yet": "{count} parça henüz kartta değil",
    "{count} parts are not on the board yet": "{count} parça henüz kartta değil",
    "{count} part is waiting for a board": "{count} parça bir kart bekliyor",
    "{count} parts are waiting for a board": "{count} parça bir kart bekliyor",
    "The blue button at the top right puts them on it: Place on the Board.": (
        "Sağ üstteki mavi düğme onları karta koyar: Karta Yerleştir."
    ),
    "The blue button at the top right takes them there: Choose a Board, then Place on the "
    "Board.": (
        "Sağ üstteki mavi düğme onları oraya götürür: önce Kart Seç, sonra Karta Yerleştir."
    ),
    "The board comes after the circuit": "Kart devreden sonra gelir",
    "Draw the circuit on the schematic first (Ctrl+2). The next step then finds a board you "
    "can buy.": (
        "Önce devreyi şemada çizin (Ctrl+2). Sonraki adım satın alabileceğiniz bir kart bulur."
    ),
    "Or drag a part here from the Library.": "Ya da Kütüphaneden buraya bir parça sürükleyin.",
    # -- the empty board --------------------------------------------------------------
    "{count} part is in the design: {catalog} known from the catalog, {kicad} matched by its KiCad footprint, {guess} guessed from its reference. Next: choose a board and place it.": "{count} parça tasarımda: {catalog} tanesi katalogdan tanındı, {kicad} tanesi KiCad kılıfından eşleşti, {guess} tanesi referansından tahmin edildi. Sıradaki: bir kart seçip parçayı yerleştirin.",
    "{count} parts are in the design: {catalog} known from the catalog, {kicad} matched by their KiCad footprint, {guess} guessed from their reference — check those. Next: choose a board and place them.": "{count} parça tasarımda: {catalog} tanesi katalogdan tanındı, {kicad} tanesi KiCad kılıfından eşleşti, {guess} tanesi referansından tahmin edildi — onları kontrol edin. Sıradaki: bir kart seçip parçaları yerleştirin.",
    # -- help (ui/helpcards.py): F1, What's This and the glossary say one text -----------
    "Help for What's Under the &Pointer": "İmlecin Altındakinin &Yardımı",
    "What's &This?": "Bu &Nedir?",
    "&Glossary…": "&Sözlük…",
    "Point at a panel or a tool and press F1 to read what it is.": (
        "Bir panelin ya da aracın üzerine gelip F1'e basın; ne olduğunu okuyun."
    ),
    "Then click on anything to read what it is.": (
        "Sonra herhangi bir şeye tıklayın; ne olduğunu okuyun."
    ),
    "The words this window and the build guide use, explained.": (
        "Bu pencerenin ve montaj rehberinin kullandığı kelimeler, açıklamalarıyla."
    ),
    "Help": "Yardım",
    "Help ▸ Glossary explains the words. Ctrl+/ lists the shortcuts.": (
        "Yardım ▸ Sözlük kelimeleri açıklar. Ctrl+/ kısayolları listeler."
    ),
    "Point at a panel or a tool and press F1 to read what it is. Shift+F1 lets you click "
    "on anything instead. Help ▸ Glossary explains the words; Ctrl+/ lists the keyboard "
    "shortcuts.": (
        "Bir panelin ya da aracın üzerine gelip F1'e basın; ne olduğunu okuyun. Shift+F1 "
        "ile bunun yerine herhangi bir şeye tıklayabilirsiniz. Yardım ▸ Sözlük kelimeleri "
        "açıklar; Ctrl+/ klavye kısayollarını listeler."
    ),
    "Glossary": "Sözlük",
    "Find a word…": "Kelime ara…",
    "Word": "Kelime",
    "What it means": "Anlamı",
    "The next step": "Sıradaki adım",
    "The board's tools": "Kartın araçları",
    "Tools that work on the board, one at a time; Esc goes back to Select. A button with a "
    "small triangle in its corner holds more than one tool of its kind: hold it or right-click "
    "it to pick another, and it keeps the last one picked.": (
        "Kart üzerinde çalışan araçlar, her seferinde biri; Esc Seç'e döner. Köşesinde küçük bir "
        "üçgen olan düğme aynı türden birden çok aracı taşır: başka birini seçmek için basılı "
        "tutun ya da sağ tıklayın; düğme son seçileni hatırlar."
    ),
    "The schematic's tools": "Şemanın araçları",
    "Tools that work on the schematic, one at a time; Esc goes back to Select. A button with a "
    "small triangle in its corner holds more than one tool of its kind: hold it or right-click "
    "it to pick another.": (
        "Şema üzerinde çalışan araçlar, her seferinde biri; Esc Seç'e döner. Köşesinde küçük bir "
        "üçgen olan düğme aynı türden birden çok aracı taşır: başka birini seçmek için basılı "
        "tutun ya da sağ tıklayın."
    ),
    "How the board is shown": "Kartın nasıl gösterildiği",
    "What the board shows, which side is up and how near it is. Nothing here changes the board.": (
        "Kartta neyin göründüğü, hangi yüzün üstte olduğu ve ne kadar yakın olduğu. Buradaki "
        "hiçbir şey kartı değiştirmez."
    ),
    "How the schematic is shown": "Şemanın nasıl gösterildiği",
    "How near the schematic is, and fitting it to the window. Nothing here changes the "
    "circuit.": (
        "Şemanın ne kadar yakın olduğu ve pencereye sığdırılması. Buradaki hiçbir şey devreyi "
        "değiştirmez."
    ),
    "The guide's tools": "Rehberin araçları",
    "The first step not ticked off yet, shown on the board; every tick cleared; and the guide "
    "written out to files to print or keep beside the bench. Nothing here changes the board.": (
        "Henüz işaretlenmemiş ilk adım, kartta gösterilir; bütün işaretlerin kaldırılması; ve "
        "yazdırmak ya da tezgâhın yanında tutmak için rehberin dosyalara yazılması. Buradaki "
        "hiçbir şey kartı değiştirmez."
    ),
    "What the selection can do": "Seçimle neler yapılabilir",
    "What can be done to the selected parts, right where they are. The last button holds "
    "everything a right-click offers.": (
        "Seçili parçalarla, tam bulundukları yerde yapılabilecekler. Son düğme sağ tıklamanın "
        "sunduğu her şeyi taşır."
    ),
    "Always the one thing to do next, from drawing the circuit to opening the build guide. "
    "Pressing it is the whole workflow; the menus hold the same commands.": (
        "Her zaman yapılacak sıradaki tek şey: devreyi çizmekten montaj rehberini açmaya "
        "kadar. Ona basmak iş akışının tamamıdır; menüler aynı komutları içerir."
    ),
    "Every part you can add. Drag one onto the circuit or the board, or pick it and click "
    "where it goes. The filter finds a part by name, value or package.": (
        "Ekleyebileceğiniz bütün parçalar. Birini devreye ya da karta sürükleyin veya "
        "seçip gideceği yere tıklayın. Süzgeç bir parçayı adından, değerinden ya da "
        "kılıfından bulur."
    ),
    "What is in this design, with values: the list to buy from. Click one to find it on "
    "the board or the sheet.": (
        "Bu tasarımdaki parçalar, değerleriyle: alışveriş listesi. Birine tıklayın; kartta "
        "ya da şemada bulunsun."
    ),
    "A net is a group of pins that must all be joined, like GND or +5V. The last column "
    "counts the connections in it still to wire; double-click a net to wire just that one.": (
        "Net, hepsi birbirine bağlanması gereken bir pin grubudur: GND ya da +5V gibi. Son "
        "sütun, içinde henüz kablolanmamış bağlantıları sayar; yalnızca o neti kablolamak "
        "için nete çift tıklayın."
    ),
    "What the three checks found. The circuit check (ERC) looks at the circuit itself, the "
    "board check (DRC) at whether the board can be built, and Matches circuit (LVS) at "
    "whether the copper joins what the circuit says. Click a row to see it on the board.": (
        "Üç denetimin bulduğu her şey. Devre denetimi (ERC) devrenin kendisine, kart "
        "denetimi (DRC) kartın yapılıp yapılamayacağına, devreyle uyum (LVS) ise bakırın "
        "devrenin söylediğini bağlayıp bağlamadığına bakar. Kartta görmek için bir satıra "
        "tıklayın."
    ),
    "The board from the component side (Ctrl+1). Flip shows the solder side, where the traces "
    "and bare wires are; on a board with pads on both faces, what you draw goes on the face "
    "you are looking at. A hole is named like C7: column letter, row number.": (
        "Kart, parça yüzünden (Ctrl+1). Çevir, lehim yollarının ve çıplak tellerin "
        "bulunduğu lehim yüzünü gösterir; iki yüzünde ped olan bir kartta çizdiğiniz bakır, "
        "baktığınız yüze gider. Bir delik C7 gibi adlandırılır: sütun harfi, satır "
        "numarası."
    ),
    "The circuit as a drawing (Ctrl+2): the parts, and what connects to what. Clicking a "
    "symbol selects the same part on the board.": (
        "Devrenin çizimi (Ctrl+2): parçalar ve neyin neye bağlandığı. Bir sembole tıklamak "
        "aynı parçayı kartta da seçer."
    ),
    "The board as it will look, parts and all (Ctrl+3). Drag to turn it: it is the "
    "quickest way to see a part that stands too tall or too close.": (
        "Kartın, parçalarıyla birlikte bitince nasıl görüneceği (Ctrl+3). Döndürmek için "
        "sürükleyin: fazla yüksek ya da fazla yakın duran bir parçayı görmenin en hızlı "
        "yolu budur."
    ),
    "The soldering order, one step at a time: lowest parts first, ICs last. Tick a step as "
    "you finish it and the next one lights up on the board and in 3D.": (
        "Lehimleme sırası, adım adım: önce en alçak parçalar, entegreler en son. "
        "Bitirdiğiniz adımı işaretleyin; sıradaki kartta ve 3D'de yanar."
    ),
    "Solder trace": "Lehim yolu",
    "A line of solder joining neighbouring pads on the underside. It only goes straight "
    "from pad to pad: solder bridges the 0.6 mm gap to the next pad, not the 1.7 mm "
    "diagonal one.": (
        "Alt yüzde komşu pedleri birleştiren bir lehim çizgisi. Yalnızca pedden pede düz "
        "gider: lehim yandaki pede olan 0,6 mm boşluğu kapatır, çaprazdaki 1,7 mm boşluğu "
        "kapatmaz."
    ),
    "Reinforced solder trace": "Telli lehim yolu",
    "Solder over a bare wire laid along the pads: about ten times less resistance, and "
    "long runs stop lifting pads. For power and ground.": (
        "Pedler boyunca yatırılmış çıplak bir telin üzerine lehim: yaklaşık on kat az "
        "direnç ve uzun yollar pedleri kaldırmaz. Güç ve toprak için."
    ),
    "Bare wire": "Çıplak tel",
    "Uninsulated wire on the underside, soldered at its two ends. It may not cross other "
    "copper.": (
        "Alt yüzde yalıtımsız tel, iki ucundan lehimlenir. Başka bakırın üzerinden geçemez."
    ),
    "Insulated wire": "İzoleli tel",
    "Wire with insulation, on the underside. It can cross anything; stripping its ends is "
    "the cost.": (
        "Alt yüzde izoleli tel. Her şeyin üzerinden geçebilir; bedeli uçlarını soymaktır."
    ),
    "Jumper over the parts": "Parçaların üstünden jumper",
    "An insulated wire on the component side, hopping over everything below. It takes room a "
    "part would use, so no part may stand on it.": (
        "Parça yüzünde, alttaki her şeyin üstünden atlayan izoleli tel. Bir parçanın "
        "kullanacağı yeri kaplar; bu yüzden üstünde parça duramaz."
    ),
    "Click a pin, then the pin it joins. They become one net: the one either pin is on "
    "already, or a new one.": (
        "Bir pine, sonra bağlanacağı pine tıklayın. İkisi tek bir net olur: pinlerden "
        "birinin zaten bulunduğu net ya da yeni bir net."
    ),
    "Lays solder traces, wires and jumpers for every connection still missing, in the "
    "style chosen under Wiring. It only adds: after moving parts, Redo All Wiring starts "
    "again from nothing.": (
        "Eksik her bağlantı için, Kablolama altında seçilen tarzda lehim yolları, teller "
        "ve jumperlar döşer. Yalnızca ekler: parçaları taşıdıktan sonra Bütün Kablolamayı "
        "Yeniden Yap sıfırdan başlar."
    ),
    "Moves the unlocked parts so their connections get shorter and more of them can be "
    "solder traces. It shows the result before applying it.": (
        "Kilitsiz parçaları, bağlantıları kısalsın ve daha çoğu lehim yolu olabilsin diye "
        "taşır. Sonucu uygulamadan önce gösterir."
    ),
    "Missing connections": "Eksik bağlantılar",
    "Dashed lines between pins the circuit joins and the board does not yet — KiCad calls "
    "them the ratsnest. They go as the wiring is laid.": (
        "Devrenin bağladığı ama kartın henüz bağlamadığı pinler arasındaki kesikli "
        "çizgiler — KiCad bunlara ratsnest der. Kablolama döşendikçe kaybolurlar."
    ),
    "Turns the board over to the solder side and back, mirrored exactly as it is with the "
    "board in your hand.": (
        "Kartı lehim yüzüne çevirir ve geri getirir; kart elinizdeyken nasılsa tam öyle "
        "aynalanmış olarak."
    ),
    "A group of pins that must all be joined: GND, +5V, OUT.": (
        "Hepsi birbirine bağlanması gereken pin grubu: GND, +5V, OUT."
    ),
    "A part's leg, numbered as its datasheet numbers it.": (
        "Parçanın bacağı; datasheet'te nasıl numaralandıysa öyle numaralanır."
    ),
    "Pin (leg)": "Pin (bacak)",
    "Pad": "Ped",
    "The copper ring round a hole, where a joint is soldered.": (
        "Deliğin etrafındaki, lehimin yapıldığı bakır halka."
    ),
    "Hole address": "Delik adresi",
    "A hole named by its column letter and row number, like C7.": (
        "Sütun harfi ve satır numarasıyla adlandırılan delik, C7 gibi."
    ),
    "A part's body and leg spacing: TO-220, DIP-8, a 5 mm LED.": (
        "Parçanın gövdesi ve bacak aralığı: TO-220, DIP-8, 5 mm LED."
    ),
    "A part's short name on the board and in the guide: R1, C3, U2.": (
        "Parçanın kartta ve rehberdeki kısa adı: R1, C3, U2."
    ),
    "What to buy: 10k, 100nF, NE555.": "Ne alınacağı: 10k, 100nF, NE555.",
    "A line of solder joining neighbouring pads, straight steps only.": (
        "Komşu pedleri birleştiren lehim çizgisi; yalnızca düz adımlar."
    ),
    "A solder trace laid over a bare wire, for power and ground.": (
        "Çıplak bir telin üzerine çekilen lehim yolu; güç ve toprak için."
    ),
    "Uninsulated wire on the underside. It may not cross other copper.": (
        "Alt yüzde yalıtımsız tel. Başka bakırın üzerinden geçemez."
    ),
    "Wire with insulation, on the underside. It may cross anything.": (
        "Alt yüzde izoleli tel. Her şeyin üzerinden geçebilir."
    ),
    "An insulated wire on the component side, over everything below.": (
        "Parça yüzünde, alttaki her şeyin üstünden geçen izoleli tel."
    ),
    "Bent leg": "Bükülen bacak",
    "A part's own leg folded to a nearby hole: the cheapest connection.": (
        "Parçanın kendi bacağının yakındaki bir deliğe bükülmesi: en ucuz bağlantı."
    ),
    "Component side": "Parça yüzü",
    "The side the parts stand on.": "Parçaların durduğu yüz.",
    "Solder side": "Lehim yüzü",
    "The side the joints, traces and bare wires are on.": (
        "Lehim noktalarının, lehim yollarının ve çıplak tellerin bulunduğu yüz."
    ),
    "Stripboard": "Şeritli kart",
    "A board whose rows are joined strips of copper, cut where they must stop.": (
        "Satırları birleşik bakır şeritlerden oluşan, durması gereken yerde kesilen kart."
    ),
    "Breadboard": "Lehimsiz breadboard",
    "A plug-in board for trying a circuit with no solder.": (
        "Bir devreyi lehimsiz denemek için takmalı kart."
    ),
    "Rail": "Ray",
    "A long run for power or ground; on a breadboard, the edge rows.": (
        "Güç ya da toprak için uzun hat; breadboard'da kenar sıraları."
    ),
    "Checks the circuit itself — power, polarity, pins left open — before any board.": (
        "Devrenin kendisini denetler — besleme, kutup, boşta pinler — daha kart yokken."
    ),
    "Checks the board can be built: nothing overlaps, sits too close or hangs off the edge.": (
        "Kartın yapılabildiğini denetler: çakışan, fazla yakın duran ya da kenardan taşan "
        "bir şey yok."
    ),
    "Checks the copper joins exactly what the circuit says: nothing missing, nothing extra.": (
        "Bakırın tam olarak devrenin söylediğini bağladığını denetler: eksik yok, fazla "
        "yok."
    ),
    "Pins the circuit joins and the board does not yet, drawn as dashed lines (the "
    "ratsnest).": (
        "Devrenin bağladığı ama kartın henüz bağlamadığı pinler, kesikli çizgilerle "
        "(ratsnest)."
    ),
    "Switches the circuit or the wired board on: LEDs light, buttons press, voltages can be "
    "read. A model, not a measurement. F9.": (
        "Devreyi ya da kablolanmış kartı çalıştırır: LED'ler yanar, butonlara basılır, "
        "gerilimler okunur. Ölçüm değil, modeldir. F9."
    ),
    "Netlist": "Netlist (devre listesi)",
    "A circuit as a list of parts and what connects to what; KiCad writes one as a .net "
    "file.": (
        "Parçaların ve neyin neye bağlandığının listesi olarak bir devre; KiCad bunu .net "
        "dosyası olarak yazar."
    ),
    "Phenolic": "Pertinaks",
    "The brown paper-based board. Its pads lift easily, so the guide solders it cooler.": (
        "Kahverengi, kâğıt tabanlı kart. Pedleri kolay kalkar; bu yüzden rehber onu daha "
        "düşük sıcaklıkta lehimletir."
    ),
    # -- Home (ui/home.py): the page before there is a board ---------------------------
    # The sentences speak to the builder as "siz"; the buttons are command names and keep
    # the bare form, except the first door, which is an invitation with "your" in it.
    "Design it on screen. Solder it from the guide.": (
        "Ekranda tasarlayın. Rehberden lehimleyin."
    ),
    "Draw the circuit. The app picks a board you can buy, lays the parts out and wires "
    "them, then writes the soldering steps for you.": (
        "Devreyi çizin. Uygulama satın alabileceğiniz bir kart seçer, parçaları dizer ve "
        "kablolar, sonra lehimleme adımlarını sizin için yazar."
    ),
    "Draw Your First Circuit": "İlk Devrenizi Çizin",
    "New Circuit": "Yeni Devre",
    "Open…": "Aç…",
    "A board you saved (.perf).": "Kaydettiğiniz bir kart (.perf).",
    "Import from KiCad…": "KiCad'den İçe Aktar…",
    "New here?": "Yeni misiniz?",
    "Take the 1-minute tour": "1 dakikalık turu başlatın",
    "Opens a circuit that is already drawn and walks through it: board, placement, wiring, "
    "checks, guide.": (
        "Önceden çizilmiş bir devreyi açar ve adım adım üzerinden geçer: kart, yerleşim, "
        "kablolama, kontrol, rehber."
    ),
    "Start the Tour": "Turu Başlat",
    # -- the tour (ui/tour.py): the five presses of the next button ----------------------
    "Getting Started T&our": "&Başlangıç Turu",
    "This copy has no examples to tour.": "Bu kopyada tur için örnek yok.",
    "Skip Tour": "Turu Geç",
    "Finish": "Bitir",
    "The circuit is already drawn. This blue button is always your next step. Press it: "
    "Choose a Board.": (
        "Devre zaten çizili. Bu mavi düğme her zaman sıradaki adımınızdır. Basın: Kart Seç."
    ),
    "Every board you can buy was tried with this circuit; the one chosen is the smallest that "
    "wires well. Next: Place on the Board.": (
        "Satın alabileceğiniz her kart bu devreyle denendi; seçilen, iyi kablolanan en "
        "küçüğüdür. Sıradaki: Karta Yerleştir."
    ),
    "The parts are arranged for you. Drag any of them if you like. Next: Auto-wire.": (
        "Parçalar sizin için dizildi. İsterseniz herhangi birini sürükleyin. Sıradaki: "
        "Otomatik Kablola."
    ),
    "Wired: every connection is a wire or a line of solder, whichever is easier to make "
    "there. The checks ran by themselves; what they found is below. Next: open the build "
    "guide.": (
        "Kablolandı: her bağlantı bir tel ya da lehim yolu, orada hangisi kolaysa. Denetimler "
        "kendiliğinden çalıştı; bulduklarını aşağıda görürsünüz. Sıradaki: montaj rehberini açın."
    ),
    "This is what you build from: the soldering order, lowest parts first. Tick a step and "
    "the next one lights up on the board. To try the circuit before you solder it, press F9.": (
        "Kuracağınız şey bu: lehimleme sırası, önce en alçak parçalar. Bir adımı işaretleyin, "
        "sıradaki kartta yanar. Lehimlemeden önce devreyi denemek için F9'a basın."
    ),
    "Welcome back": "Tekrar hoş geldiniz",
    "Recent": "Son açılanlar",
    "Each opens as an untitled copy. Nothing you change touches the original.": (
        "Her biri adsız bir kopya olarak açılır. Yaptığınız değişiklik aslına dokunmaz."
    ),
    "Show All Examples": "Bütün Örnekleri Göster",
    "Start here": "Buradan başlayın",
    "Start on the home page": "Açılışta ana sayfayı göster",
    # What each example is, in words.
    "A 555 blinker, drawn and not built": "Çizilmiş, kurulmamış 555 flaşör",
    "555 LED flasher": "555 LED flaşör",
    "Two LEDs taking turns (no chip)": "Sırayla yanan iki LED (entegresiz)",
    "Night light": "Gece lambası",
    "Parking sensor (Arduino Nano)": "Park sensörü (Arduino Nano)",
    "Room thermometer with a display (Arduino Nano)": "Ekranlı oda termometresi (Arduino Nano)",
    "Adjustable supply (LM317)": "Ayarlı güç kaynağı (LM317)",
    "Arduino I/O shield": "Arduino giriş/çıkış kartı",
    "Guitar booster pedal": "Gitar booster pedalı",
    "Arduino Nano relay switch": "Arduino Nano röle anahtarı",
    "LED heart (Arduino Nano)": "LED kalp (Arduino Nano)",
    "Battery LED heart (555 + 4017)": "Pilli LED kalp (555 + 4017)",
    "ATmega328 relay controller": "ATmega328 röle kontrolcüsü",
    "Relay driver and its supply, two boards": "Röle sürücüsü ve beslemesi, iki kart",
    # The shipped examples' own names, said in the window's language when one is opened
    # (``main._example_names``).
    "Arduino I/O Shield": "Arduino Giriş/Çıkış Kartı",
    "ATmega328 Relay Board": "ATmega328 Röle Kartı",
    "LM317 Adjustable Supply": "LM317 Ayarlı Güç Kaynağı",
    "One-Transistor Guitar Booster": "Tek Transistörlü Gitar Booster'ı",
    "Arduino Nano Relay Driver": "Arduino Nano Röle Sürücüsü",
    "Arduino Nano LED Heart": "Arduino Nano LED Kalp",
    "Battery LED Heart (555 + 4017)": "Pilli LED Kalp (555 + 4017)",
    "NE555 Astable": "NE555 Astabil",
    "NE555 Blinker": "NE555 Flaşör",
    "Relay Driver and Its Supply": "Röle Sürücüsü ve Beslemesi",
    "Relay driver": "Röle sürücüsü",
    "Supply": "Besleme",
    # An empty board of a system (``workflow.WorkflowFacts.empty_board``).
    "Show the Empty Board": "Boş Kartı Göster",
    "{board} is empty": "{board} boş",
    "{board} has nothing on it. Move parts to it: right-click a part on another board, Move "
    "to Board. Or remove it in its Properties.": (
        "{board} üzerinde hiçbir şey yok. Ona parça taşıyın: başka bir karttaki parçaya sağ "
        "tıklayın, Karta Taşı. Ya da Özellikler'den kaldırın."
    ),
    # -- the welcome dialog --------------------------------------------------------
    "Examples": "Örnekler",
    "Start on the sheet: add parts and join their pins. The board comes after.": (
        "Şemadan başlayın: parçaları ekleyin ve pinlerini bağlayın. Kart ondan sonra gelir."
    ),
    "A circuit drawn in KiCad: its parts and connections come in as the design.": (
        "KiCad'de çizilmiş bir devre: parçaları ve bağlantıları tasarım olarak gelir."
    ),
    # -- the board dialogs' pictures and their one line of numbers -----------------
    "Show Problems": "Sorunları Göster",
    "Open the Build Guide": "Montaj Rehberini Aç",
    "Save the Board…": "Kartı Kaydet…",
    "Take It to Perfboard…": "Perfboard'a Taşı…",
    "no parts yet": "henüz parça yok",
    # Real plurals (i18n.counted): English has two forms, Turkish the singular after a number.
    "{parts} part on a board of {size}": "{size} kart üzerinde {parts} parça",
    "{parts} parts on a board of {size}": "{size} kart üzerinde {parts} parça",
    "{parts} parts on {boards} boards, {size} each": "{boards} kart üzerinde {parts} parça, her biri {size}",
    "{parts} parts on {boards} boards": "{boards} kart üzerinde {parts} parça",
    "{parts} part, drawn and not yet placed": "{parts} parça, çizilmiş ama henüz yerleşmemiş",
    "{parts} parts, drawn and not yet placed": "{parts} parça, çizilmiş ama henüz yerleşmemiş",
    "power and ground drawn as {count} rail symbol": "güç ve toprak {count} ray simgesi olarak çizildi",
    "power and ground drawn as {count} rail symbols": "güç ve toprak {count} ray simgesi olarak çizildi",
    "{count} problem": "{count} sorun",
    "{count} problems": "{count} sorun",
    "{count} pin not wired yet": "{count} pin henüz bağlanmadı",
    "{count} pins not wired yet": "{count} pin henüz bağlanmadı",
    "{count} part": "{count} parça",
    "{count} parts": "{count} parça",
    "{count} net": "{count} net",
    "{count} nets": "{count} net",
    "nothing to place": "yerleştirilecek parça yok",
    "{placed}/{total} on the board": "{placed}/{total} kartta",
    "nothing to wire yet": "henüz bağlanacak bir şey yok",
    "{count} connection to wire": "{count} bağlantı kaldı",
    "{count} connections to wire": "{count} bağlantı kaldı",
    "all wired": "hepsi bağlı",
    "nothing to check yet": "henüz denetlenecek bir şey yok",
    "{count} error": "{count} hata",
    "{count} errors": "{count} hata",
    "{count} warning": "{count} uyarı",
    "{count} warnings": "{count} uyarı",
    "guide ready": "rehber hazır",
    "e.g. 470, 10k": "ör. 470, 10k",
    "e.g. 10k": "ör. 10k",
    "e.g. 100nF, 10µF": "ör. 100nF, 10µF",
    "e.g. 10µH, 100µH": "ör. 10µH, 100µH",
    "We picked the smallest stock board your parts fit on. Pick another if you have "
    "one.": "Parçalarınızın sığdığı en küçük hazır kartı seçtik. Elinizde başka bir kart varsa onu seçin.",
    "ready to build": "montaja hazır",
    "What the board is: its parts and what joins them. Drawn on the sheet, or by placing "
    "parts on the board and connecting their pins. The circuit check (ERC) runs as it is "
    "drawn: a chip with no supply is an error before any board is chosen.": (
        "Kartın ne olduğu: parçaları ve onları neyin birleştirdiği. Şemada çizilir ya da "
        "parçalar karta konup pinleri bağlanarak girilir. Devre denetimi (ERC) devre "
        "çizilirken çalışır: beslemesi olmayan bir entegre, daha kart seçilmeden hatadır."
    ),
    "Which perfboard it goes on. Chosen before the parts go down, while the size is "
    "still free: every stock size is tried with your circuit laid out on it.": (
        "Devrenin hangi delikli karta gideceği. Parçalar yerleşmeden, boyut hâlâ serbestken "
        "seçilir: satılan her boy, devreniz üzerine gerçekten yerleştirilerek denenir."
    ),
    "Where each part goes. Arranged for you, then yours to move. Once every part is on the "
    "board, click here to compare other arrangements.": (
        "Her parçanın nereye gideceği. Sizin için dizilir, sonra istediğiniz gibi taşırsınız. "
        "Bütün parçalar karttayken başka yerleşimleri karşılaştırmak için buraya tıklayın."
    ),
    "What joins the pins on the board: solder traces, wires and jumpers. Auto-wire lays "
    "them; the board's tools lay them by hand.": (
        "Karttaki pinleri neyin birleştirdiği: lehim yolları, teller ve jumper'lar. "
        "Otomatik Kablola bunları döşer; kartın araçlarıyla elle döşenir."
    ),
    "Whether it can be built as drawn (the board check, DRC) and whether the board matches "
    "the circuit (LVS).": (
        "Çizildiği gibi kurulup kurulamayacağı (kart denetimi, DRC) ve kartın devreyle "
        "aynı olup olmadığı (LVS)."
    ),
    "The soldering guide, step by step, with the board in 3D beside it.": (
        "Adım adım lehimleme rehberi, yanında kartın 3D görünümüyle."
    ),
    # -- the step, in Properties with nothing selected (inspector._StepCard) ----------
    "Step {number} of 6": "Adım {number} / 6",
    "Board Settings…": "Kart Ayarları…",
    "The board's name, its size and type, and what a case asks of it.": (
        "Kartın adı, boyutu ve türü, ve bir kutunun ondan istedikleri."
    ),
    "The circuit has a mistake to put right first. Show Problems says what and where.": (
        "Devrede önce düzeltilmesi gereken bir hata var. Sorunları Göster neyin nerede "
        "olduğunu söyler."
    ),
    "Join the parts on the board: press C, then click a pin and the pin it connects to. "
    "Every pin that should be joined needs a connection.": (
        "Karttaki parçaları birleştirin: C'ye basın, sonra bir pine ve bağlandığı pine "
        "tıklayın. Birleşmesi gereken her pinin bir bağlantısı olmalı."
    ),
    "Join the parts on the sheet: press C, then click a pin and the pin it connects to. "
    "Every pin that should be joined needs a line.": (
        "Şemadaki parçaları birleştirin: C'ye basın, sonra bir pine ve bağlandığı pine tıklayın. "
        "Birleşmesi gereken her pinin bir çizgisi olmalı."
    ),
    "Start with the parts. Type a part's name in the Library and press Enter: it goes on "
    "the sheet, ready to be joined to the others.": (
        "Parçalarla başlayın. Kütüphanede bir parçanın adını yazıp Enter'a basın: parça, "
        "diğerlerine bağlanmaya hazır olarak şemaya gelir."
    ),
    "Pick the perfboard it goes on. Every stock size is tried with your circuit on it, and "
    "the smallest that fits is suggested.": (
        "Devrenin gideceği delikli kartı seçin. Satılan her boy devreniz üzerine "
        "yerleştirilerek denenir ve sığdığı en küçük kart önerilir."
    ),
    "Put the parts on the board. They are arranged for you; drag any of them afterwards.": (
        "Parçaları karta yerleştirin. Sizin için dizilirler; sonra istediğinizi "
        "sürükleyebilirsiniz."
    ),
    "Join the pins on the board. Auto-wire lays the wires on the solder side, under the "
    "board; Ctrl+F turns the board over to see them.": (
        "Karttaki pinleri birleştirin. Otomatik Kablola telleri lehim yüzüne, kartın altına "
        "döşer; onları görmek için Ctrl+F kartı çevirir."
    ),
    "Something on the board needs a look. Show Problems lists each one and where it is.": (
        "Kartta bakılması gereken bir şey var. Sorunları Göster her birini ve yerini listeler."
    ),
    "The board is ready to build. The build guide takes you through it one part at a "
    "time.": (
        "Kart yapılmaya hazır. Montaj rehberi size her seferinde bir parça olmak üzere yol "
        "gösterir."
    ),
    "Ready to build. {count} wire is worth a look if you like, once it is open.": (
        "Montaja hazır. İsterseniz açtıktan sonra {count} tele bakabilirsiniz."
    ),
    "Ready to build. {count} wires are worth a look if you like, once it is open.": (
        "Montaja hazır. İsterseniz açtıktan sonra {count} tele bakabilirsiniz."
    ),
    "Ready to build. {count} wire is worth a look if you like, back on the board.": (
        "Montaja hazır. İsterseniz karta döndüğünüzde {count} tele bakabilirsiniz."
    ),
    "Ready to build. {count} wires are worth a look if you like, back on the board.": (
        "Montaja hazır. İsterseniz karta döndüğünüzde {count} tele bakabilirsiniz."
    ),
    "Last opened": "Son açılan",
    "Welcome to Perfboard Studio": "Perfboard Studio'ya hoş geldiniz",
    "Home": "Ana Sayfa",
    "&Home": "Ana Sayfaya &Git",
    "Open now": "Şu an açık",
    "Home: your boards and the examples. This board stays open (Alt+Home).":
        "Ana Sayfa: kartlarınız ve örnekler. Bu kart açık kalır (Alt+Home).",
    "Your boards and the examples. This board stays open, and Continue comes back to it.":
        "Kartlarınız ve örnekler. Bu kart açık kalır; Devam Et ile ona dönersiniz.",
    "Tour": "Tur",
    "Theme": "Tema",
    "Switch to the dark theme.": "Koyu temaya geçin.",
    "Switch to the light theme.": "Açık temaya geçin.",
    "Open a board or a project from disk (Ctrl+O).": (
        "Diskten bir kart ya da proje açın (Ctrl+O)."
    ),
    "Show All": "Tümünü Göster",
    "Saved today": "Bugün kaydedildi",
    "Saved yesterday": "Dün kaydedildi",
    "Saved {count} days ago": "{count} gün önce kaydedildi",
    "Saved {date}": "{date} tarihinde kaydedildi",
    "Continue": "Devam Et",
    "Ready to build. {count} wire is worth a look if you like: Worth a look, below, "
    "shows it.": (
        "Montaja hazır. İsterseniz {count} tele bakabilirsiniz: aşağıdaki “Bakmaya değer” "
        "bağlantısı onu gösterir."
    ),
    "Ready to build. {count} wires are worth a look if you like: Worth a look, below, "
    "lists them.": (
        "Montaja hazır. İsterseniz {count} tele bakabilirsiniz: aşağıdaki “Bakmaya değer” "
        "bağlantısı onları listeler."
    ),
    "Worth a look, if you like": "Bakmaya değer, isterseniz",
    "Not needed to build the board; each count selects its wires.": "Kartı yapmak için gerekmez; her sayı kendi tellerini seçer.",
    "optional: {count} wire to look at": "isteğe bağlı: bakılacak {count} tel",
    "optional: {count} wires to look at": "isteğe bağlı: bakılacak {count} tel",
    # -- what the engine says it did (ui/engine_text.py) ---------------------------
    "Place {parts} part and {links} connection": "{parts} parça ve {links} bağlantı yerleştir",
    "Place {parts} part and {links} connections": "{parts} parça ve {links} bağlantı yerleştir",
    "Place {parts} parts and {links} connection": "{parts} parça ve {links} bağlantı yerleştir",
    "Place {parts} parts and {links} connections": "{parts} parça ve {links} bağlantı yerleştir",
    "Place and arrange {count} part from the schematic": "Şemadaki {count} parçayı karta yerleştir ve diz",
    "Place and arrange {count} parts from the schematic": "Şemadaki {count} parçayı karta yerleştir ve diz",
    "Place {count} part on the board": "{count} parçayı karta yerleştir",
    "Place {count} parts on the board": "{count} parçayı karta yerleştir",
    "Place {ref} at {hole}": "{ref} parçasını {hole} deliğine yerleştir",
    "Move {count} component": "{count} parçayı taşı",
    "Move {count} components": "{count} parçayı taşı",
    "Turn {count} part together": "{count} parçayı birlikte döndür",
    "Turn {count} parts together": "{count} parçayı birlikte döndür",
    "Mirror {count} part together": "{count} parçayı birlikte aynala",
    "Mirror {count} parts together": "{count} parçayı birlikte aynala",
    "Align left on the board": "Kartta sola hizala",
    "Align right on the board": "Kartta sağa hizala",
    "Align top on the board": "Kartta üste hizala",
    "Align bottom on the board": "Kartta alta hizala",
    "Distribute horizontally on the board": "Kartta yatay dağıt",
    "Distribute vertically on the board": "Kartta dikey dağıt",
    "Rotate {count} component": "{count} parçayı döndür",
    "Rotate {count} components": "{count} parçayı döndür",
    "Mirror {count} component": "{count} parçayı aynala",
    "Mirror {count} components": "{count} parçayı aynala",
    "Update {count} component": "{count} parçayı güncelle",
    "Update {count} components": "{count} parçayı güncelle",
    "Lock {count} component": "{count} parçayı kilitle",
    "Lock {count} components": "{count} parçayı kilitle",
    "Unlock {count} component": "{count} parçanın kilidini aç",
    "Unlock {count} components": "{count} parçanın kilidini aç",
    "Delete {count} component and {conductors} conductor": "{count} parçayı ve {conductors} iletkeni sil",
    "Delete {count} component and {conductors} conductors": "{count} parçayı ve {conductors} iletkeni sil",
    "Delete {count} components and {conductors} conductor": "{count} parçayı ve {conductors} iletkeni sil",
    "Delete {count} components and {conductors} conductors": "{count} parçayı ve {conductors} iletkeni sil",
    "Delete {count} component": "{count} parçayı sil",
    "Delete {count} components": "{count} parçayı sil",
    "Move {count} symbol on the sheet": "Şemada {count} sembolü taşı",
    "Move {count} symbols on the sheet": "Şemada {count} sembolü taşı",
    "Move {ref} label on the sheet": "{ref} etiketini şemada taşı",
    "Move {ref} on the sheet": "{ref} sembolünü şemada taşı",
    "Add {ref} to the sheet at ({x}, {y})": "{ref} sembolünü şemaya ekle ({x}, {y})",
    "Move {ref} to {hole}": "{ref} parçasını {hole} deliğine taşı",
    "Move {ref} beside the board": "{ref} parçasını kartın yanına taşı",
    "Put {ref} back beside its wires": "{ref} parçasını tellerinin yanına geri koy",
    "Move {ref} to Solder Side: its rows of pins swapped sides, so its wiring needs redoing":
        "{ref} parçasını lehim yüzüne taşı: bacak sıraları yer değiştirdi, kablolamasını yeniden yapmanız gerekir",
    "Move {ref} to Solder Side: its pins moved to other holes, so its wiring needs redoing":
        "{ref} parçasını lehim yüzüne taşı: bacakları başka deliklere geçti, kablolamasını yeniden yapmanız gerekir",
    "Move {ref} to Component Side: its rows of pins swapped sides, so its wiring needs redoing":
        "{ref} parçasını parça yüzüne taşı: bacak sıraları yer değiştirdi, kablolamasını yeniden yapmanız gerekir",
    "Move {ref} to Component Side: its pins moved to other holes, so its wiring needs redoing":
        "{ref} parçasını parça yüzüne taşı: bacakları başka deliklere geçti, kablolamasını yeniden yapmanız gerekir",
    "Move {ref} to Solder Side": "{ref} parçasını lehim yüzüne taşı",
    "Move {ref} to Component Side": "{ref} parçasını parça yüzüne taşı",
    "Move {count} component to another side": "{count} parçayı öbür yüze taşı",
    "Move {count} components to another side": "{count} parçayı öbür yüze taşı",
    "Rotate {ref} to {degrees} degrees": "{ref} parçasını {degrees} dereceye döndür",
    "Unmirror {ref}": "{ref} parçasının aynalamasını kaldır",
    "Mirror {ref}": "{ref} parçasını aynala",
    "Take {ref} off the board": "{ref} parçasını karttan kaldır",
    "Paste {parts} part and {links} connection": "{parts} parça ve {links} bağlantı yapıştır",
    "Paste {parts} part and {links} connections": "{parts} parça ve {links} bağlantı yapıştır",
    "Paste {parts} parts and {links} connection": "{parts} parça ve {links} bağlantı yapıştır",
    "Paste {parts} parts and {links} connections": "{parts} parça ve {links} bağlantı yapıştır",
    "Paste {parts} part": "{parts} parça yapıştır",
    "Paste {parts} parts": "{parts} parça yapıştır",
    "Paste {links} connection": "{links} bağlantı yapıştır",
    "Paste {links} connections": "{links} bağlantı yapıştır",
    "{what} at {hole}": "{hole} deliğine {what}",
    "Auto-place {count} component": "{count} parçayı otomatik yerleştir",
    "Auto-place {count} components": "{count} parçayı otomatik yerleştir",
    "Auto-place (no change)": "Otomatik yerleşim (değişiklik yok)",
    "Rearrange {count} part": "{count} parçayı yeniden diz",
    "Rearrange {count} parts": "{count} parçayı yeniden diz",
    "Rearrange {count} part and rewire": "{count} parçayı yeniden diz ve yeniden kablola",
    "Rearrange {count} parts and rewire": "{count} parçayı yeniden diz ve yeniden kablola",
    "Add {count} imported part": "İçe aktarılan {count} parçayı ekle",
    "Add {count} imported parts": "İçe aktarılan {count} parçayı ekle",
    "Update {count} part from netlist": "Netlist'ten {count} parçayı güncelle",
    "Update {count} parts from netlist": "Netlist'ten {count} parçayı güncelle",
    "Update {count} part": "{count} parçayı güncelle",
    "Update {count} parts": "{count} parçayı güncelle",
    "Place {count} imported part": "İçe aktarılan {count} parçayı yerleştir",
    "Place {count} imported parts": "İçe aktarılan {count} parçayı yerleştir",
    "Add {count} part to the schematic": "Şemaya {count} parça ekle",
    "Add {count} parts to the schematic": "Şemaya {count} parça ekle",
    "Add {ref} {value} to the schematic": "Şemaya {ref} {value} ekle",
    "Add {ref} to the schematic": "Şemaya {ref} ekle",
    "Delete {ref} and its {count} connection": "{ref} parçasını ve {count} bağlantısını sil",
    "Delete {ref} and its {count} connections": "{ref} parçasını ve {count} bağlantısını sil",
    "Delete {count} parts from the schematic": "Şemadan {count} parçayı sil",
    "Turn {count} symbol on the sheet": "Şemada {count} sembolü döndür",
    "Turn {count} symbols on the sheet": "Şemada {count} sembolü döndür",
    "Flip {count} symbol on the sheet": "Şemada {count} sembolü çevir",
    "Flip {count} symbols on the sheet": "Şemada {count} sembolü çevir",
    "Lay {count} symbol out automatically": "{count} sembolü otomatik diz",
    "Lay {count} symbols out automatically": "{count} sembolü otomatik diz",
    "Lay the whole sheet out automatically": "Bütün şemayı otomatik diz",
    "Arrange {count} symbol on the sheet": "Şemadaki {count} sembolü düzenle",
    "Arrange {count} symbols on the sheet": "Şemadaki {count} sembolü düzenle",
    "Arrange the sheet": "Şemayı düzenle",
    "Paste {count} part on the sheet": "Şemaya {count} parça yapıştır",
    "Paste {count} parts on the sheet": "Şemaya {count} parça yapıştır",
    "Paste on the sheet": "Şemaya yapıştır",
    "Duplicate on the sheet": "Şemada çoğalt",
    "Align left on the sheet": "Şemada sola hizala",
    "Align right on the sheet": "Şemada sağa hizala",
    "Align top on the sheet": "Şemada üste hizala",
    "Align bottom on the sheet": "Şemada alta hizala",
    "Distribute horizontally on the sheet": "Şemada yatay dağıt",
    "Distribute vertically on the sheet": "Şemada dikey dağıt",
    "Renumber {count} part on the sheet": "Şemadaki {count} parçayı yeniden numaralandır",
    "Renumber {count} parts on the sheet": "Şemadaki {count} parçayı yeniden numaralandır",
    "Put the ground {net} on the sheet": "Şemaya {net} toprak sembolü koy",
    "Put the ground {net} on {count} pins": "{count} pine {net} toprak sembolü koy",
    "Put the ground {net} on {pin}": "{pin} pinine {net} toprak sembolü koy",
    "Wire {pin} to the ground {net}": "{pin} pinini {net} toprak sembolüne tel ile bağla",
    "Move the ground {net} on the sheet": "{net} toprak sembolünü şemada taşı",
    "Rub out the ground {net} on the sheet": "{net} toprak sembolünü şemadan sil",
    "Delete the ground {net} on the sheet": "{net} toprak sembolünü bağlantısıyla sil",
    "Put the supply {net} on the sheet": "Şemaya {net} besleme sembolü koy",
    "Put the supply {net} on {count} pins": "{count} pine {net} besleme sembolü koy",
    "Put the supply {net} on {pin}": "{pin} pinine {net} besleme sembolü koy",
    "Wire {pin} to the supply {net}": "{pin} pinini {net} besleme sembolüne tel ile bağla",
    "Move the supply {net} on the sheet": "{net} besleme sembolünü şemada taşı",
    "Rub out the supply {net} on the sheet": "{net} besleme sembolünü şemadan sil",
    "Delete the supply {net} on the sheet": "{net} besleme sembolünü bağlantısıyla sil",
    "Put the label {net} on the sheet": "Şemaya {net} etiketi koy",
    "Put the label {net} on {count} pins": "{count} pine {net} etiketi koy",
    "Put the label {net} on {pin}": "{pin} pinine {net} etiketi koy",
    "Wire {pin} to the label {net}": "{pin} pinini {net} etiketine tel ile bağla",
    "Move the label {net} on the sheet": "{net} etiketini şemada taşı",
    "Rub out the label {net} on the sheet": "{net} etiketini şemadan sil",
    "Delete the label {net} on the sheet": "{net} etiketini bağlantısıyla sil",
    "Rub out {count} ports on the sheet": "Şemadan {count} portu sil",
    "Delete {count} ports on the sheet": "Şemadan {count} portu bağlantılarıyla sil",
    "Wire {a} onto the wire from {b} to {c}, joining {old} into {new}": "{a} pinini {b}–{c} teline bağla; {old} netini {new} netine kat",
    "Wire {a} to {b}, joining {old} into {new}": "{a} pinini {b} pinine tel ile bağla; {old} netini {new} netine kat",
    "Wire {a} onto the wire from {b} to {c}": "{a} pinini {b}–{c} teline bağla",
    "Wire {a} to {b}": "{a} pinini {b} pinine tel ile bağla",
    "Rub out {count} wire on the sheet and {branches} branch off it": "Şemadaki {count} teli ve ondan çıkan {branches} dalı sil",
    "Rub out {count} wire on the sheet and {branches} branches off it": "Şemadaki {count} teli ve ondan çıkan {branches} dalı sil",
    "Rub out {count} wires on the sheet and {branches} branch off them": "Şemadaki {count} teli ve onlardan çıkan {branches} dalı sil",
    "Rub out {count} wires on the sheet and {branches} branches off them": "Şemadaki {count} teli ve onlardan çıkan {branches} dalı sil",
    "Rub out {count} wire on the sheet": "Şemadaki {count} teli sil",
    "Rub out {count} wires on the sheet": "Şemadaki {count} teli sil",
    "Rub out the wire from {a} to {b} and {branches} branch off it": "{a}–{b} telini ve ondan çıkan {branches} dalı sil",
    "Rub out the wire from {a} to {b} and {branches} branches off it": "{a}–{b} telini ve ondan çıkan {branches} dalı sil",
    "Rub out the wire from {a} to {b}": "{a}–{b} telini sil",
    "Delete the wire from {a} to {b}": "{a}–{b} telini sil",
    "Reshape the wire from {a} to {b}": "{a}–{b} telini yeniden biçimlendir",
    "Move the wire from {a} off {b} onto {c}": "{a}–{b} telinin ucunu {b} pininden {c} pinine taşı",
    "Delete {count} wire on the sheet": "Şemadaki {count} teli sil",
    "Delete {count} wires on the sheet": "Şemadaki {count} teli sil",
    "Draw a wire from {pin}": "{pin} pininden tel çiz",
    "Draw a wire on the sheet": "Şemaya tel çiz",
    "Reshape a wire on the sheet": "Şemadaki teli yeniden biçimlendir",
    "Extend a wire on the sheet": "Şemadaki teli uzat",
    "Draw a {shape} on the sheet": "Şemaya bir {shape} çiz",
    "Write “{text}” on the sheet": "Şemaya “{text}” yaz",
    "Edit a note on the sheet": "Şemadaki bir notu düzenle",
    "Delete {count} note from the sheet": "Şemadan {count} notu sil",
    "Delete {count} notes from the sheet": "Şemadan {count} notu sil",
    "Import netlist ({count} nets)": "Netlist içe aktar ({count} net)",
    "Add {netclass} net {name} with {count} pin": "{count} pinli {netclass} neti {name} ekle",
    "Add {netclass} net {name} with {count} pins": "{count} pinli {netclass} neti {name} ekle",
    "Add {netclass} net {name}": "{netclass} neti {name} ekle",
    "Rename net {old} to {new}": "{old} netinin adını {new} yap",
    "Update net {name}": "{name} netini güncelle",
    "Make {name} a {netclass} net": "{name} netini {netclass} neti yap",
    "Delete net {name} (1 conductor keeps its copper)": "{name} netini sil (1 iletken bakırını korur)",
    "Delete net {name} ({count} conductors keep their copper)": "{name} netini sil ({count} iletken bakırını korur)",
    "Delete net {name}": "{name} netini sil",
    "Join net {old} into {new}": "{old} netini {new} netine kat",
    "{net}: only one pin, so it is drawn as a stub": "{net}: tek pini var, bu yüzden kısa bir uç olarak çizildi",
    "{net}: no pin of this net could be drawn": "{net}: bu netin hiçbir pini çizilemedi",
    "{net}: {ref} pin {pin_no} is not on the sheet": "{net}: {ref} parçasının {pin_no} numaralı pini şemada yok",
    "{ref}: wired by a net, but neither on the board nor in the design": "{ref}: bir nete bağlı, ama ne kartta ne tasarımda var",
    "{ref}: footprint '{footprint}' is not in the registry": "{ref}: '{footprint}' kılıfı kayıtlı değil",
    "{ref}: the netlist names pin(s) {numbers}, which {footprint} does not have": "{ref}: net listesi {numbers} pinlerini adlandırıyor, ama {footprint} kılıfında bunlar yok",
    "{ref}: names pin(s) {numbers}, which {footprint} does not have": "{ref}: {numbers} pinlerini adlandırıyor, ama {footprint} kılıfında bunlar yok",
    "{ref}: roles for {covered} of {count} pins, drawn as a numbered box": "{ref}: {count} pinin yalnızca {covered} tanesinin görevi var, numaralı kutu olarak çizildi",
    "{ref}: a role for pin {pin_no}, which the package does not have, drawn as a numbered box": "{ref}: kılıfta olmayan {pin_no}. pine görev verilmiş, numaralı kutu olarak çizildi",
    "{ref}: a role for pins {pinlist}, which the package does not have, drawn as a numbered box": "{ref}: kılıfta olmayan {pinlist} pinlerine görev verilmiş, numaralı kutu olarak çizildi",
    "{count} part(s) have no place on this sheet yet and are parked at the right-hand edge: {refs_listed}": "{count} parçanın bu şemada henüz yeri yok, sağ kenarda bekliyor: {refs_listed}",
    "1 wire on the sheet ends on nothing and joins no net": "Şemadaki 1 telin ucu boşta ve hiçbir nete bağlanmıyor",
    "{count} wires on the sheet end on nothing and join no net": "Şemadaki {count} telin ucu boşta ve hiçbir nete bağlanmıyor",
    "{pins} and {count} more": "{pins} ve {count} tane daha",
    "{old} joined {new}: {pins} is on {new} now.": "{old}, {new} netine katıldı: {pins} artık {new} netinde.",
    "{old} joined {new}: {pins} are on {new} now.": "{old}, {new} netine katıldı: {pins} artık {new} netinde.",
    "Its copper on the board is {new}'s too; the link still to wire shows on the board.": (
        "Karttaki bakırı da artık {new} netinin; kablolanacak bağlantı kartta görünür."
    ),
    "Ctrl+Z separates them again.": "Ctrl+Z onları yeniden ayırır.",
    "{net_a} and {net_b} are a supply and a ground: joining them would short one to the other. To move a single pin across, disconnect it from its net first.": (
        "{net_a} ile {net_b} bir besleme ile bir toprak: birleştirmek birini ötekine kısa "
        "devre eder. Tek bir pini taşımak için önce onu netinden ayırın."
    ),
    "Connect {count} pins to {net}": "{count} pini {net} netine bağla",
    "Disconnect {count} pins from {net}": "{count} pini {net} netinden ayır",
    "Disconnect {pin} from {net}": "{pin} pinini {net} netinden ayır",
    "Add {kind} {start} to {end}": "{start} → {end} arası {kind} ekle",
    "Add {kind}": "{kind} ekle",
    "Add {count} conductor": "{count} iletken ekle",
    "Add {count} conductors": "{count} iletken ekle",
    "Reshape {kind} {start} to {end}": "{start} → {end} iletkenini ({kind}) yeniden biçimlendir",
    "Reroute conductor {id}": "{id} iletkenini yeniden döşe",
    "Delete {kind} {start} to {end}": "{start} → {end} iletkenini ({kind}) sil",
    "Delete {kind} {id}": "{id} iletkenini ({kind}) sil",
    "Delete {count} conductor": "{count} iletkeni sil",
    "Delete {count} conductors": "{count} iletkeni sil",
    "Remove all wiring": "Bütün kablolamayı kaldır",
    "Remove the wiring of {count} nets": "{count} netin kablolamasını kaldır",
    "Remove the wiring of {name}": "{name} netinin kablolamasını kaldır",
    "Use the current package on {count} parts": "{count} parçada güncel kılıfı kullan",
    "Remove {count} stale conductor": "Eskimiş {count} iletkeni kaldır",
    "Remove {count} stale conductors": "Eskimiş {count} iletkeni kaldır",
    "Replace {removed} conductor with {added}": "{removed} iletkeni {added} iletkenle değiştir",
    "Replace {removed} conductors with {added}": "{removed} iletkeni {added} iletkenle değiştir",
    "Route {net} ({count} connection)": "{net} netini kablola ({count} bağlantı)",
    "Route {net} ({count} connections)": "{net} netini kablola ({count} bağlantı)",
    "Autoroute {nets} nets ({count} connection)": "{nets} neti otomatik kablola ({count} "
                                                  "bağlantı)",
    "Autoroute {nets} nets ({count} connections)": "{nets} neti otomatik kablola ({count} "
                                                   "bağlantı)",
    "Autoroute (no matching nets)": "Otomatik kablolama (eşleşen net yok)",
    "Autoroute (no netlist imported)": "Otomatik kablolama (netlist yok)",
    "Re-route {count} net":
        "{count} neti yeniden kablola",
    "Re-route {count} nets":
        "{count} neti yeniden kablola",
    "Re-route {net}": "{net} netini yeniden kablola",
    "Autoroute stripboard: {cuts} cut, {links} link":
        "Şeritli kartı otomatik kablola: {cuts} kesim, {links} köprü",
    "Autoroute stripboard: {cuts} cut, {links} links":
        "Şeritli kartı otomatik kablola: {cuts} kesim, {links} köprü",
    "Autoroute stripboard: {cuts} cuts, {links} link":
        "Şeritli kartı otomatik kablola: {cuts} kesim, {links} köprü",
    "Autoroute stripboard: {cuts} cuts, {links} links":
        "Şeritli kartı otomatik kablola: {cuts} kesim, {links} köprü",
    "Cut track at {hole}": "{hole} deliğinde şeridi kes",
    "Cut {cuts} track and fit {links} link": "{cuts} şerit kes, {links} köprü tak",
    "Cut {cuts} track and fit {links} links": "{cuts} şerit kes, {links} köprü tak",
    "Cut {cuts} tracks and fit {links} link": "{cuts} şerit kes, {links} köprü tak",
    "Cut {cuts} tracks and fit {links} links": "{cuts} şerit kes, {links} köprü tak",
    "Autoroute breadboard: {count} jumper":
        "Breadboard'u otomatik kablola: {count} jumper",
    "Autoroute breadboard: {count} jumpers":
        "Breadboard'u otomatik kablola: {count} jumper",
    "Fit {count} jumper": "{count} jumper tak",
    "Fit {count} jumpers": "{count} jumper tak",
    "Remove cut {id}": "{id} kesimini kaldır",
    "Set board to {cols}x{rows} {material}": "Kartı {cols} × {rows} {material} yap",
    "Use a {cols}x{rows} {material} board": "{cols} × {rows} {material} kart kullan",
    "Use a {points}-point breadboard": "{points} noktalı breadboard kullan",
    "Use a {points}-point solderable breadboard": "{points} noktalı lehimlenebilir breadboard kullan",
    "Use a {preset} board": "{preset} kart kullan",
    '{ref}: {hole} -> {to}, turned to {degrees} deg': '{ref}: {hole} → {to}, {degrees}° konumuna döndürüldü',
    '{ref}: {hole} -> {to}': '{ref}: {hole} → {to}',
    '... and {count} more': '... ve {count} tane daha',
    '{pin} ({net}) and {pin_b} ({net_b}) share the strip through {hole} and there is no free hole between them to cut. Move one of the parts.': '{pin} ({net}) ile {pin_b} ({net_b}), {hole} deliğinden geçen şeridi paylaşıyor ve aralarında kesilecek boş delik yok. Parçalardan birini taşıyın.',
    '{pin} ({net}) and {pin_b} ({net_b}) are in one clip, {hole} and {hole_b}: the breadboard joins them and nothing can be cut. Move one of the parts.': '{pin} ({net}) ile {pin_b} ({net_b}) aynı klipste, {hole} ve {hole_b}: breadboard onları birleştiriyor ve hiçbir şey kesilemez. Parçalardan birini taşıyın.',
    '{count} pin(s) of {net} could not be found on the board: the part is not placed, its footprint is not in the library, or the netlist names a pin the footprint does not have. Nothing was linked to them.': "{net} netinin {count} pini kartta "
                                                                                                                                                                                                                 "bulunamadı: parça yerleştirilmemiş, "
                                                                                                                                                                                                                 "kılıf kütüphanede yok ya da netlist "
                                                                                                                                                                                                                 "kılıfında olmayan bir pin adlandırıyor. "
                                                                                                                                                                                                                 "Onlara hiçbir şey bağlanmadı.",
    '{count} part(s) of {net} stand where the breadboard has no hole, so nothing was linked to them. Move them onto the holes.': "{net} netinin {count} parçası breadboard'un deliği olmayan bir yerinde duruyor, bu yüzden onlara hiçbir şey bağlanmadı. Onları deliklerin üzerine taşıyın.",
    '{pin} is in the {edge} {sign} rail at {hole}, which is for {netclass}, and this is a pin no net declares. Move the part off the rail.': '{pin}, {hole} deliğinde, {edge} {sign} rayında; bu ray {netclass} içindir, bu pin ise hiçbir netin bildirmediği bir pin. Parçayı raydan çıkarın.',
    '{pin} is in the {edge} {sign} rail at {hole}, which is for {netclass}, and this is a {netclass_b} net. Move the part off the rail.': '{pin}, {hole} deliğinde, {edge} {sign} rayında; bu ray {netclass} içindir, bu ise bir {netclass_b} neti. Parçayı raydan çıkarın.',
    'Part of {net} (at {holes}) cannot be reached: every hole of its clip already has a lead in it. Move a part so its clip has a hole free for a jumper.': '{net} netinin bir bölümüne ({holes}) ulaşılamıyor: klipsinin her deliğinde zaten bir bacak var. Klipste jumper için bir delik boşalsın diye bir parçayı taşıyın.',
    'Part of {net} (at {holes}) cannot be reached: its strip has no hole left that a link can be soldered into. Move a part so the strip has a free hole.': '{net} netinin bir bölümüne ({holes}) ulaşılamıyor: şeridinde köprünün lehimlenebileceği delik kalmadı. Şeritte boş delik kalsın diye bir parçayı taşıyın.',
    'No route found from {hole} to {to}. No wire is allowed by the current crossing policy, so only a solder trace was tried.': '{hole} ile {to} arasında yol bulunamadı. Geçerli kesişme ayarı tele izin vermiyor, bu yüzden yalnızca lehim yolu denendi.',
    'No route found from {hole} to {to}. Every strategy was blocked — try moving a part, or allow a top jumper.': "{hole} ile {to} arasında yol bulunamadı. Her yol tıkalıydı — bir parçayı taşımayı ya da üst yüz jumper'a izin vermeyi deneyin.",
    '{hole} has no pad to solder to — a mounting bore or an edge-connector finger is there. Move the part.': '{hole} deliğinde lehimlenecek ped yok — orada bir montaj deliği ya da kenar konnektörü parmağı var. Parçayı taşıyın.',
    'Endpoint is outside the board.': 'Uç kartın dışında.',
    'Start and end are the same hole.': 'Başlangıç ve bitiş aynı delik.',
    'The router found no route.': "Kablolama aracı bir yol bulamadı.",
    'Skipped {count} unconnected nets': '{count} bağlantısız net atlandı',
    'Skipped {count} unconnected net': '{count} bağlantısız net atlandı',
    "its footprint is surface-mount, which a perfboard cannot take":
        "kılıfı yüzey montaj; perfboard'a takılamaz",
    "its footprint is surface-mount, so it goes on a DIP adapter, numbered pin for pin":
        "kılıfı yüzey montaj; pin numaraları aynı kalarak bir DIP adaptörüne takılır",
    "left out: a mounting hole, fiducial or logo is nothing to solder":
        "alınmadı: montaj deliği, hizalama işareti ya da logo lehimlenecek bir parça değildir",
    "a resistor stood on end with its leads off the 0.1 inch grid has no footprint here; it was laid flat":
        "bacakları 0,1 inçlik ızgaraya oturmayan dik direncin burada kılıfı yok; yatık yerleştirildi",
    "a diode stood on end with its leads off the 0.1 inch grid has no footprint here; it was laid flat":
        "bacakları 0,1 inçlik ızgaraya oturmayan dik diyodun burada kılıfı yok; yatık yerleştirildi",
    "relay pinouts differ between makers; replace it with one that matches the relay in hand":
        "röle pinleri üreticiden üreticiye değişir; elinizdeki röleye uyan bir parçayla değiştirin",
    "only the 6 mm and 12 mm four-leg push buttons are here; this one was guessed":
        "burada yalnızca 6 mm ve 12 mm dört bacaklı butonlar var; bunun kılıfı tahmin edildi",
    "a module's KiCad footprint numbers its pins down one side and up the other, this program's across its rows, and its value names no module in the catalog; give it one (\"Arduino Nano\", \"Raspberry Pi Pico\") and its pins are renumbered by name":
        'KiCad modülün pinlerini bir yandan aşağı, öbür yandan yukarı numaralar, bu program ise sıra sıra; değeri de katalogdaki bir modülün adı değil. Değerine modülün adını yazın ("Arduino Nano", "Raspberry Pi Pico"), pinleri adlarına göre yeniden numaralanır',
    "only the upright three-leg TO-220 is here; a flat or five-leg one is not":
        "burada yalnızca üç bacaklı dik TO-220 var; yatık ya da beş bacaklısı yok",
    "no footprint in the schematic; it was guessed from the reference":
        "şemada kılıfı yok; adına bakılarak tahmin edildi",
    "pins renumbered to the part's own: {renumbered}":
        "pinler parçanın kendi numaralarına çevrildi: {renumbered}",
    "{count} pins renumbered to the part's own numbers, by their names":
        "{count} pin, adlarına bakılarak parçanın kendi numaralarına çevrildi",
    "{miswired} -- the board would be wired for the wrong pinout":
        "{miswired}. Kart yanlış pin dizilimine göre kablolanır",
    "pins numbered here, with their names on the part: {numbered}":
        "pinlere burada numara verildi, adları parçanın üzerinde: {numbered}",
    "{count} pins numbered here, with their names on the part":
        "{count} pine burada numara verildi, adları parçanın üzerinde",
    "{pin} is pin {to}":
        "{pin} → {to}. pin",
    "{pin} ({name}) is its pin {to}":
        "{pin} ({name}) → parçanın {to}. pini",
    "pin {pin} is {name} in the schematic but {other_name} on the part":
        "{pin}. pin şemada {name}, parçada {other_name}",
    'Component "{ref}" has no footprint; one will be guessed from its reference':
        "{ref} parçasının kılıfı yok; adına bakılarak bir kılıf seçilecek",
    'Skipped a component with no "ref" field':
        "Adı olmayan bir parça atlandı",
    'Skipped a node with missing "ref"/"pin" in net "{name}"':
        "{name} netinde parçası ya da pini yazılmamış bir uç atlandı",
    'net "{name}" has only {count} nodes':
        "{name} netinde yalnızca {count} uç var",
    'net "{name}" has only {count} node':
        "{name} netinde yalnızca {count} uç var",
    'Net "{name}" has no "code" field; using a positional id':
        "{name} netinin numarası yok; sırasına göre numara verildi",
    'Net "{name}" shares its code with another net; imported as "{new}"':
        "{name} neti başka bir netle aynı numarayı taşıyor; {new} olarak alındı",
    'Symbol "{ref}" references missing lib_symbol "{lib}"':
        "{ref} sembolünün çizimi ({lib}) dosyada yok",
    'Component "{ref}" is marked "exclude from board" in KiCad and was left out':
        "{ref} parçası KiCad'de karta konmayacak diye işaretli; alınmadı",
    'Skipped a symbol "{lib}" with no Reference property':
        "Adı olmayan bir sembol atlandı: {lib}",
    'Sub-sheet "{sheet}" has no Sheetfile property; skipped':
        "{sheet} alt sayfasının dosyası belirtilmemiş; atlandı",
    'Sub-sheet "{sheet}" was not found and was skipped':
        "{sheet} alt sayfası bulunamadı, atlandı",
    'Sub-sheet "{sheet}" could not be parsed: {detail}':
        "{sheet} alt sayfası okunamadı: {detail}",
    'Sub-sheet "{sheet}" is not a valid (kicad_sch ...) file':
        "{sheet} alt sayfası bir KiCad şeması değil",
    'Sub-sheet "{sheet}" exceeds maximum hierarchy depth ({count})':
        "{sheet} alt sayfası çok derinde; en çok {count} kat okunur",
    'Circular sub-sheet reference skipped: "{sheet}"':
        "Kendini içeren alt sayfa atlandı: {sheet}",
    'Net "{name}" merges multiple labels: {labels}':
        "{name} netinde birden çok etiket birleşiyor: {labels}",
    'Unknown property "{field}" was ignored.':
        "Tanınmayan bir özellik atlandı: {field}",
    'Reference "{ref}" is used by more than one component. Every net node names a part by reference, so the wiring cannot tell them apart.':
        "{ref} adı birden çok parçada kullanılmış. Netler parçaları adıyla andığı için kablolama bunları ayırt edemez.",
    'Reference "{ref}" is used by more than one part or component, so the wiring cannot tell them apart.':
        "{ref} adı birden çok parçada kullanılmış; kablolama bunları ayırt edemez.",
    '"{field}" is on the solder side but not mirrored; it was mirrored, since a part put in from underneath has its pins reflected.':
        "{field} lehim yüzünde ama aynalanmamıştı; alttan takılan parçanın pinleri ters döndüğü için aynalandı.",
    'The sheet places a symbol for "{id}", which is not a part or a component in this document. Ignored.':
        "Şemada, bu devrede olmayan bir parçanın ({id}) sembolü var. Atlandı.",
    'The sheet places the symbol for "{id}" more than once; only the first is kept.':
        "Şemada {id} parçasının sembolü birden çok kez yer alıyor; yalnızca ilki tutuldu.",
    '"{field}" is more than {count} m away, so it was left out.':
        "{field} {count} metreden uzakta duruyor; dışarıda bırakıldı.",
    "{field}: {detail} The document still loaded -- this will be reported by DRC.":
        "{field}: Lehim yolu bitişik delikler boyunca gitmiyor. Kart yine de açıldı; sorun, Sorunlar listesinde görünür. ({detail})",
    "A printed legend needs at least one run, such as A-Z or 1-60.": (
        "Basılı bir numaralandırmanın en az bir dizisi olmalı, örneğin A-Z ya da 1-60."
    ),
    '"{piece}" is not a run: it needs a first label, as in A-Z.': (
        '"{piece}" bir dizi değil: bir ilk etiketle başlamalı, örneğin A-Z.'
    ),
    "{first}–{last} cannot be printed: it counts backwards.": (
        "{first}–{last} basılamaz: geriye doğru sayıyor."
    ),
    "{first}–{last} cannot be printed: a run is capital letters to capital letters (A–Z) "
    "or a number to a number (1–60), one kind to a run.": (
        "{first}–{last} basılamaz: bir dizi ya büyük harften büyük harfe (A–Z) ya da "
        "sayıdan sayıya (1–60) gider, ikisini karıştırmadan."
    ),
    # -- refusals, said where they are shown (engine_text) ---------------------------
    'Move refused: {reason}': 'Taşıma reddedildi: {reason}',
    # -- DRC and LVS findings, said where they are shown (engine_text) --------------
    '{ref} uses footprint "{footprint_id}", which is not in the library and cannot be generated, so it cannot be drawn or built.': "{ref} \"{footprint_id}\" kılıfını "
                                                                                                                                   "kullanıyor; bu kılıf kütüphanede yok ve "
                                                                                                                                   "üretilemiyor, bu yüzden ne çizilebilir "
                                                                                                                                   "ne yapılabilir.",
    'Component {ref} (anchored at {hole}) and {ref_b} (anchored at {hole_b}) have overlapping body outlines.': '{ref} ({hole} deliğinde) ile {ref_b} ({hole_b} deliğinde) parçalarının gövdeleri üst üste biniyor.',
    'Component {ref} (anchored at {hole}) and {ref_b} (anchored at {hole_b}) have overlapping bodies.': '{ref} ({hole} deliğinde) ile {ref_b} ({hole_b} deliğinde) parçalarının gövdeleri üst üste biniyor.',
    'Component {ref} (anchored at {hole}) and {ref_b} (anchored at {hole_b}) are {mm} mm apart, closer than the {mm_b} mm body clearance this design asks for.': '{ref} ({hole} deliğinde) ile {ref_b} ({hole_b} deliğinde) arasında {mm} mm var; bu tasarımın istediği {mm_b} mm gövde aralığından az.',
    'Component {ref} (anchored at {hole}) has a pin under the body of {ref_b} (anchored at {hole_b}).': '{ref} parçasının ({hole} deliğinde) bir bacağı {ref_b} parçasının ({hole_b} deliğinde) gövdesinin altında kalıyor.',
    'Component {ref} is {whole} off the board: {count} of its {total} pin hole(s) fall outside the {cols}x{rows} grid (e.g. {hole}).': '{ref} {whole} kartın dışında: {total} pin deliğinden {count} tanesi {cols}x{rows} ızgaranın dışına düşüyor (ör. {hole}).',
    'Component {ref} (anchored at {hole}) hangs {mm} mm past the {edges} of the board: its pins are in holes but part of its body is over nothing. {advice}': '{ref} ({hole} deliğinde) kartın {edges} {mm} mm taşıyor: pinleri deliklerde ama gövdesinin bir kısmı boşlukta. {advice}',
    'The part is larger than the board in that direction.': 'Parça o yönde karttan büyük.',
    'Moving it {count} hole(s) in from the {edges} clears it; a part overhanging on purpose -- a TO-220 reaching a heatsink off the edge -- can stay.': 'Kartın {edges} {count} delik içeri almak sorunu çözer; bilerek taşan bir parça -- kart dışındaki soğutucuya uzanan bir TO-220 gibi -- kalabilir.',
    'Screw terminal {ref} (anchored at {hole}) takes its wires in from the {side}, and {names} {verb} in front of the entries ({ref_b} {mm} mm from them; a wire needs {mm_b} mm clear to go in straight). Turn {ref_c} to face a clear side -- a board edge is best -- or move what is in the way.': "{ref} klemensi ({hole} deliğinde) "
                                                                                                                                                                                                                                                                                                      "tellerini {side} taraftan alıyor ve "
                                                                                                                                                                                                                                                                                                      "girişlerin önünde {names} {verb} "
                                                                                                                                                                                                                                                                                                      "({ref_b} onlara {mm} mm uzakta; bir "
                                                                                                                                                                                                                                                                                                      "telin düz girmesi için {mm_b} mm boşluk "
                                                                                                                                                                                                                                                                                                      "gerekir). {ref_c} parçasını boş bir "
                                                                                                                                                                                                                                                                                                      "tarafa çevirin -- en iyisi kart kenarı "
                                                                                                                                                                                                                                                                                                      "-- ya da yoldakini taşıyın.",
    'Screw terminal {ref} (anchored at {hole}) stands on the {on} edge{plural} of the board but takes its wires in from the {side}: every wire has to come in from outside and double back over the board to reach it. Turn {ref_b} so its entries face the {edge} edge.': "{ref} klemensi ({hole} deliğinde) "
                                                                                                                                                                                                                                                                           "kartın {on} kenar{plural} duruyor ama "
                                                                                                                                                                                                                                                                           "tellerini {side} taraftan alıyor: her "
                                                                                                                                                                                                                                                                           "tel dışarıdan gelip kartın üstünden "
                                                                                                                                                                                                                                                                           "geri dönerek ona ulaşmak zorunda. "
                                                                                                                                                                                                                                                                           "{ref_b} parçasını girişleri {edge} "
                                                                                                                                                                                                                                                                           "kenara bakacak şekilde çevirin.",
    'Hole {hole} has more than one component pin landing on it: {names}.': '{hole} deliğine birden fazla parça pini düşüyor: {names}.',
    '{ref} ({archetype}, at {hole}) sits {mm} mm from {ref_b} ({archetype_b}, at {hole_b}), inside the {mm_b} mm heat clearance. An electrolytic loses roughly half its rated life for every 10 °C it runs hotter — move it, turn the tab away, or expect to replace it.': "{ref} ({archetype}, {hole} deliğinde) "
                                                                                                                                                                                                                                                                           "{ref_b} parçasına ({archetype_b}, "
                                                                                                                                                                                                                                                                           "{hole_b} deliğinde) {mm} mm uzakta; "
                                                                                                                                                                                                                                                                           "{mm_b} mm ısı mesafesinin içinde. Bir "
                                                                                                                                                                                                                                                                           "elektrolitik her 10 °C daha sıcak "
                                                                                                                                                                                                                                                                           "çalıştığında ömrünün kabaca yarısını "
                                                                                                                                                                                                                                                                           "kaybeder — onu taşıyın, soğutucu "
                                                                                                                                                                                                                                                                           "sırtını öbür yana çevirin ya da "
                                                                                                                                                                                                                                                                           "değiştirmeyi göze alın.",
    '{ref} ({footprint}, at {hole}) stands {mm} mm above the board, over the {mm_b} mm of clear height this build declares. Lay it down, choose a lower-profile part, or raise the limit if the case turned out to be deeper.': "{ref} ({footprint}, {hole} deliğinde) "
                                                                                                                                                                                                                                "karttan {mm} mm yükseliyor; bu yapının "
                                                                                                                                                                                                                                "belirttiği {mm_b} mm boş yüksekliğin "
                                                                                                                                                                                                                                "üstünde. Yatırın, daha alçak bir parça "
                                                                                                                                                                                                                                "seçin ya da kutu daha derin çıktıysa "
                                                                                                                                                                                                                                "sınırı yükseltin.",
    '{ref} ({mm} mm tall) stands in front of the USB socket of {ref_b}, which faces the {side}: a cable passes only over what is lower than {mm_b} mm there. Turn {ref_c} so that its socket faces a board edge, or move {ref_d}.':
        "{ref} ({mm} mm boyunda), {ref_b} modülünün {side} tarafa bakan USB girişinin önünde duruyor: "
        "orada kablo yalnızca {mm_b} mm'den alçak parçaların üstünden geçer. {ref_c} modülünü USB girişi bir kart "
        "kenarına bakacak şekilde çevirin ya da {ref_d} parçasını taşıyın.",
    '{ref} ({mm} mm tall) sits under {ref_b}, whose board is {mm_b} mm up: fit it first; it cannot be reached afterwards without lifting the module.': "{ref} ({mm} mm boyunda) {ref_b} "
                                                                                                                                                       "modülünün altında kalıyor ve modülün "
                                                                                                                                                       "kartı {mm_b} mm yukarıda: önce onu "
                                                                                                                                                       "takın, çünkü sonradan modülü çıkarmadan "
                                                                                                                                                       "ona ulaşılamaz.",
    "Conductor {wire} ({hole} to {hole_b}) lies across mounting hole {mount} at {hole_c}, where the screw goes through. Lay it round the screw.": "{wire} iletkeni ({hole} – {hole_b}), {hole_c} deliğindeki {mount} montaj deliğinin üstünden geçiyor; vida tam oradan geçecek. Teli vidanın çevresinden dolaştırın.",
    "Conductor {wire} ({hole} to {hole_b}) lies under the {mm} mm screw head or nut of mounting hole {mount} at {hole_c}. The screw cannot be fitted without pressing on the wire. Lay it round the screw.": "{wire} iletkeni ({hole} – {hole_b}), {hole_c} deliğindeki {mount} montaj deliğinin {mm} mm vida başının ya da somununun altında kalıyor. Vida tele bastırmadan takılamaz. Teli vidanın çevresinden dolaştırın.",
    "Mounting hole {mount} at {hole} breaks out through the edge of the board, {mm} mm past it: it is a notch and not a hole, and does not hold a screw. Move it in from the edge.": "{hole} deliğindeki {mount} montaj deliği kart kenarını {mm} mm aşıyor: bu bir delik değil çentik olur ve vidayı tutmaz. Deliği kenardan içeri alın.",
    '{ref} extends under the {mm} mm screw head of mounting hole {mount} at {hole}. The screw cannot be fitted without pressing on the part.': '{ref}, {hole} deliğindeki {mount} montaj deliğinin {mm} mm vida başının altına uzanıyor. Vida parçaya bastırmadan takılamaz.',
    "Pin {pin_no} of {ref} (net '{net}') is not connected to anything: no conductor touches it and it shares no hole with another pin.": "{ref} parçasının {pin_no}. pini ('{net}' neti) hiçbir şeye bağlı değil: ona hiçbir iletken değmiyor ve başka bir pinle delik paylaşmıyor.",
    '{ref} pin {pin_no} sits at {hole}, where mounting hole {mount} has removed the pad. There is nothing there to solder to — move the part, or move the mounting hole.': "{ref} pin {pin_no}, {hole} deliğinde; "
                                                                                                                                                                           "orada {mount} montaj deliği pedi "
                                                                                                                                                                           "götürmüş. Lehimlenecek bir şey yok — "
                                                                                                                                                                           "parçayı ya da montaj deliğini taşıyın.",
    '{ref} pin {pin_no} sits at {hole}, which is part of edge connector {connector}. A finger is solid copper with no hole through it, so the lead cannot be fitted there — move the part, or shorten the connector.': "{ref} pin {pin_no}, {hole} deliğinde; "
                                                                                                                                                                                                                       "burası {connector} kenar konnektörünün "
                                                                                                                                                                                                                       "parçası. Parmak deliksiz düz bakırdır, "
                                                                                                                                                                                                                       "bacak oraya takılamaz — parçayı taşıyın "
                                                                                                                                                                                                                       "ya da konnektörü kısaltın.",
    '{ref} pin {pin_no} is at {hole}, where the breadboard has no hole — move the part onto the holes.': "{ref} pin {pin_no}, {hole} konumunda; "
                                                                                                         "breadboard'ın orada deliği yok — "
                                                                                                         "parçayı deliklerin üstüne taşıyın.",
    '{ref} pin {pin_no} sits at {hole}, where the track has been cut. The cut took the pad with it, so there is nothing there to solder to — move the part, or move the cut.': "{ref} pin {pin_no}, {hole} deliğinde, "
                                                                                                                                                                               "şeridin kesildiği yerde. Kesim pedi de "
                                                                                                                                                                               "götürdü, lehimlenecek bir şey yok — "
                                                                                                                                                                               "parçayı ya da kesimi taşıyın.",
    '{ref} pin {pin_no} is in the {rail} {sign} rail at {hole}, which is for {railclass}, and it is on {netwhat}. It works, but the board then says {sign_b} over it — move the part off the rail.': "{ref} pin {pin_no}, {hole} deliğinde, "
                                                                                                                                                                                                     "{rail} {sign} rayında; bu ray "
                                                                                                                                                                                                     "{railclass} için, pin ise {netwhat}. "
                                                                                                                                                                                                     "Çalışır ama kartın üstünde {sign_b} "
                                                                                                                                                                                                     "yazar — parçayı raydan çıkarın.",
    'Conductor {wire} is {whole} off the board: {count} of its {total} hole(s) fall outside the {cols}x{rows} grid (e.g. {hole}).': '{wire} iletkeni {whole} kartın dışında: {total} deliğinden {count} tanesi {cols}x{rows} ızgaranın dışına düşüyor (ör. {hole}).',
    'Conductor {wire} ({kind}) and conductor {wire_b} ({kind_b}) cross each other near {hole} on the {face} side, between holes rather than at one. Neither kind can cross: on perfboard they would touch and short. Reroute one of them, or make it an insulated wire — which may cross — or let the router lay an insulated hop just over the crossing.': "{wire} ({kind}) ile {wire_b} ({kind_b}) "
                                                                                                                                                                                                                                                                                                                                                            "iletkenleri {hole} yakınında, {face} "
                                                                                                                                                                                                                                                                                                                                                            "üzerinde, bir delikte değil delikler "
                                                                                                                                                                                                                                                                                                                                                            "arasında kesişiyor. İkisi de kesişemez: "
                                                                                                                                                                                                                                                                                                                                                            "perfboard'da birbirine değip kısa devre "
                                                                                                                                                                                                                                                                                                                                                            "yaparlar. Birini yeniden kablolayın, "
                                                                                                                                                                                                                                                                                                                                                            "izoleli tele çevirin — o kesişebilir — "
                                                                                                                                                                                                                                                                                                                                                            "ya da kablolama aracının kesişmenin "
                                                                                                                                                                                                                                                                                                                                                            "hemen üstüne izoleli bir köprü atmasına "
                                                                                                                                                                                                                                                                                                                                                            "izin verin.",
    'Conductor {wire} ({kind}) and conductor {wire_b} ({kind_b}) both occupy hole {hole} on the {face} side without being part of the same electrical net — this is a physical short. Reroute one of them, or replace it with an insulated conductor that can safely cross.': "{wire} ({kind}) ve {wire_b} ({kind_b}) "
                                                                                                                                                                                                                                                                              "iletkenleri {face} üzerinde aynı {hole} "
                                                                                                                                                                                                                                                                              "deliğini kullanıyor ama aynı elektrik "
                                                                                                                                                                                                                                                                              "netinde değiller — bu fiziksel bir kısa "
                                                                                                                                                                                                                                                                              "devre. Birini yeniden kablolayın ya da "
                                                                                                                                                                                                                                                                              "güvenle kesişebilen izoleli bir "
                                                                                                                                                                                                                                                                              "iletkenle değiştirin.",
    'Solder trace {wire} has an invalid path: {reason}': '{wire} lehim yolunun güzergâhı geçersiz: {reason}',
    'Conductor {wire} is a {kind} on the {face} side; on a solderless breadboard nothing is soldered and nothing runs underneath — use a jumper wire.': "{wire} iletkeni {face} üzerinde bir "
                                                                                                                                                        "{kind}; lehimsiz breadboard'da hiçbir "
                                                                                                                                                        "şey lehimlenmez ve altından bir şey "
                                                                                                                                                        "geçmez — bir atlama teli kullanın.",
    "Pure solder trace {wire} spans {count} pads on {board_material} (phenolic) board — beyond the {limit}-pad threshold. Phenolic pads lift under sustained soldering heat far more readily than FR-4; add a wire spine ('solder-trace-wired') or split the run.": "Saf lehim yolu {wire}, {board_material} "
                                                                                                                                                                                                                                                                    "(pertinaks) kartta {count} ped boyunca "
                                                                                                                                                                                                                                                                    "uzanıyor — {limit} pedlik eşiğin "
                                                                                                                                                                                                                                                                    "ötesinde. Pertinaks pedler uzun süren "
                                                                                                                                                                                                                                                                    "lehim ısısında FR-4'ten çok daha kolay "
                                                                                                                                                                                                                                                                    "kalkar; telli lehim yoluna çevirin "
                                                                                                                                                                                                                                                                    "('solder-trace-wired') ya da yolu bölün.",
    "Pure solder trace {wire} spans {count} pads, beyond the {limit}-pad feasibility threshold. Long pure-solder runs are mechanically unreliable and hard to reflow evenly; consider a wire spine ('solder-trace-wired').": "Saf lehim yolu {wire} {count} ped "
                                                                                                                                                                                                                             "boyunca uzanıyor; {limit} pedlik "
                                                                                                                                                                                                                             "uygulanabilirlik eşiğinin ötesinde. "
                                                                                                                                                                                                                             "Uzun saf lehim yolları mekanik olarak "
                                                                                                                                                                                                                             "güvenilmez ve eşit eritilmesi zordur; "
                                                                                                                                                                                                                             "telli lehim yolunu düşünün "
                                                                                                                                                                                                                             "('solder-trace-wired').",
    "{wirekind} {wire} is AWG {awg}{why}, {dia} mm of copper, and this board's holes are drilled {drill} mm: its ends will not go through them. Lap-solder it onto the pad faces instead, or bring this current onto the board on a terminal rated for it.": "{wirekind} {wire} AWG {awg}{why}, {dia} "
                                                                                                                                                                                                                                                             "mm bakır; bu kartın delikleri {drill} "
                                                                                                                                                                                                                                                             "mm delinmiş: uçları deliklerden geçmez. "
                                                                                                                                                                                                                                                             "Bunun yerine pedlerin yüzeyine "
                                                                                                                                                                                                                                                             "yatırarak lehimleyin ya da bu akımı "
                                                                                                                                                                                                                                                             "karta ona uygun bir klemensle getirin.",
    'Lead bend on {ref} pin {pin_no} spans {count} holes ({hole} to {hole_b}), beyond the {limit}-hole reliability threshold. A long bent lead is mechanically fragile — use a wire instead.': "{ref} pin {pin_no} üzerindeki bacak "
                                                                                                                                                                                               "bükme {count} delik boyunca uzanıyor "
                                                                                                                                                                                               "({hole}–{hole_b}); {limit} deliklik "
                                                                                                                                                                                               "güvenilirlik eşiğinin ötesinde. Uzun "
                                                                                                                                                                                               "bükülmüş bir bacak mekanik olarak "
                                                                                                                                                                                               "kırılgandır — bunun yerine tel kullanın.",
    'Conductor {wire} is soldered at {hole}, where mounting hole {mount} has removed the pad.': '{wire} iletkeni {hole} deliğinde lehimli; orada {mount} montaj deliği pedi götürmüş.',
    'Conductor {wire} is soldered at {hole}, which is part of edge connector {connector} and has no hole through it.': '{wire} iletkeni {hole} deliğinde lehimli; burası {connector} kenar konnektörünün parçası ve deliği yok.',
    'Conductor {wire} ends at {hole}, where the breadboard has no hole.': "{wire} iletkeni {hole} konumunda bitiyor; breadboard'ın orada deliği yok.",
    'Conductor {wire} is soldered at {hole}, where the track has been cut and the pad is gone.': '{wire} iletkeni {hole} deliğinde lehimli; orada şerit kesilmiş ve ped yok.',
    'Top jumper {wire} passes under {ref}, which is {height} and covers {hole}. Push in the jumper before fitting {ref_b}, or the part has to come off to reach it.': (
        "Üst yüz jumper {wire}, {ref} altından geçiyor; o {height} ve {hole} deliğini örtüyor. "
        "Jumper'ı {ref_b} takılmadan önce yerine takın, yoksa ona ulaşmak için parçayı sökmek "
        "gerekir."
    ),
    'Top jumper {wire} passes under {ref}, which is {height} and covers {hole}. Solder the jumper before fitting {ref_b}, or the part has to come off to reach it.': "Üst yüz jumper {wire}, {ref} altından "
                                                                                                                                                                     "geçiyor; o {height} ve {hole} deliğini "
                                                                                                                                                                     "örtüyor. Jumper'ı {ref_b} takılmadan "
                                                                                                                                                                     "önce lehimleyin, yoksa ona ulaşmak için "
                                                                                                                                                                     "parçayı sökmek gerekir.",
    "{wirekind} {wire} runs under {ref}, which is on the solder side and covers {hole}. Lay it before fitting {ref_b}, or the part has to come off to reach it.": "{wirekind} {wire}, {ref} altından geçiyor; parça lehim yüzünde ve {hole} deliğini örtüyor. Onu {ref_b} takılmadan önce döşeyin, yoksa ona ulaşmak için parçayı sökmek gerekir.",
    "{wirekind} {wire} runs under {ref} on the component side and covers {hole}. Copper on the component side is laid after the parts, so it cannot be laid there once {ref_b} is fitted: route it clear of {ref_c}.": "{wirekind} {wire}, parça yüzünde {ref} altından geçiyor ve {hole} deliğini örtüyor. Parça yüzündeki bakır parçalardan sonra döşenir; {ref_b} takıldıktan sonra oraya döşenemez. Onu {ref_c} parçasından uzak geçirin.",
    "{wirekind} {wire} is on the component side, where this board has no pads to solder to. Lay it on the solder side.": "{wirekind} {wire} parça yüzünde, ama bu kartın o yüzde lehimlenecek pedi yok. Lehim yüzüne döşeyin.",
    "{wirekind} {wire} is soldered at {hole}, {ref}'s pin, on the component side, where {ref_b}'s body sits on the board over the pad: the joint cannot be made. Lay it on the solder side.": "{wirekind} {wire}, parça yüzünde {ref} parçasının pini olan {hole} deliğine lehimleniyor; orada {ref_b} gövdesi pedin üstünde karta oturur: lehim noktası yapılamaz. Onu lehim yüzüne döşeyin.",
    "{wirekind} {wire} is soldered at {hole}, {ref}'s pin, on the component side, under {ref_b}'s body. Fit {ref_c} with its leads left about {mm} mm long so the iron reaches the pad, or lay it on the solder side.": "{wirekind} {wire}, parça yüzünde {ref} parçasının pini olan {hole} deliğine, {ref_b} gövdesinin altında lehimleniyor. Havya pede ulaşsın diye {ref_c} parçasını bacaklarını yaklaşık {mm} mm uzun bırakarak takın ya da onu lehim yüzüne döşeyin.",
    "{wirekind} {wire} is soldered at {hole}, {ref}'s pin, on the solder side, where {ref_b}'s body sits on the board over the pad: the joint cannot be made. Lay it on the component side.": "{wirekind} {wire}, lehim yüzünde {ref} parçasının pini olan {hole} deliğine lehimleniyor; orada {ref_b} gövdesi pedin üstünde karta oturur: lehim noktası yapılamaz. Onu parça yüzüne döşeyin.",
    "{wirekind} {wire} is soldered at {hole}, {ref}'s pin, on the solder side, under {ref_b}'s body. Fit {ref_c} with its leads left about {mm} mm long so the iron reaches the pad, or lay it on the component side.": "{wirekind} {wire}, lehim yüzünde {ref} parçasının pini olan {hole} deliğine, {ref_b} gövdesinin altında lehimleniyor. Havya pede ulaşsın diye {ref_c} parçasını bacaklarını yaklaşık {mm} mm uzun bırakarak takın ya da onu parça yüzüne döşeyin.",
    "The solder on the fingers {hole} to {hole_b} is joined to no hole of the board, so it carries nothing. Bridge a finger to the hole beside it.": "{hole} ile {hole_b} arasındaki parmaklardaki lehim kartın hiçbir deliğine bağlı değil, bu yüzden hiçbir şey taşımaz. Bir parmağı yanındaki deliğe köprüleyin.",
    "Solder trace {wire} crosses {mm} mm of bare board between {hole} and {hole_b}, wider than solder spans ({mm_b} mm). Lay it over a wire spine ('solder-trace-wired').": "{wire} lehim yolu {hole} ile {hole_b} arasında {mm} mm çıplak karttan geçiyor; bu, lehimin köprüleyebildiğinden ({mm_b} mm) geniş. Onu telli lehim yolu olarak döşeyin ('solder-trace-wired').",
    "{ref}'s joint at {hole} is under {ref_b}, on the solder side. Solder {ref_c} before fitting {ref_d}, or the joint cannot be reached or reworked.": "{ref} parçasının {hole} deliğindeki lehim noktası, lehim yüzündeki {ref_b} altında kalıyor. {ref_c} parçasını {ref_d} takılmadan önce lehimleyin, yoksa o noktaya ulaşılamaz ve düzeltilemez.",
    "{ref}'s joint at {hole} is under {ref_b}, on the component side. Solder {ref_c} before fitting {ref_d}, or the joint cannot be reached or reworked.": "{ref} parçasının {hole} deliğindeki lehim noktası, parça yüzündeki {ref_b} altında kalıyor. {ref_c} parçasını {ref_d} takılmadan önce lehimleyin, yoksa o noktaya ulaşılamaz ve düzeltilemez.",
    "{ref} is on the solder side of a single-sided board, so its leads are soldered on the solder side, and its body sits on the board over its joints ({holes}): the iron cannot reach them. Put it on the component side, or use a double-sided board.": "{ref} tek yüzlü bir kartın lehim yüzünde; bu yüzden bacakları lehim yüzünde lehimlenir ve gövdesi kartın üstüne, lehim noktalarının üzerine oturur ({holes}): havya onlara ulaşamaz. Onu parça yüzüne koyun ya da çift yüzlü bir kart kullanın.",
    "{ref} is on the solder side of a single-sided board, so its leads are soldered on the solder side, under its own body ({holes}). Leave the leads about {mm} mm long so the iron reaches the pads, or use a double-sided board.": "{ref} tek yüzlü bir kartın lehim yüzünde; bu yüzden bacakları lehim yüzünde, kendi gövdesinin altında lehimlenir ({holes}). Havyanın pedlere ulaşması için bacakları yaklaşık {mm} mm uzun bırakın ya da çift yüzlü bir kart kullanın.",
    '{wirekind} {wire} lies across {hole}, where {soldered} is soldered on another net. The netlist joins a wire only at its ends, but bare copper resting on a solder joint is a short at the bench. Route it clear of {hole_b}, or use insulated wire, which may pass over.': "{wirekind} {wire}, {hole} deliğinin "
                                                                                                                                                                                                                                                                                "üstünden geçiyor; orada başka bir nette "
                                                                                                                                                                                                                                                                                "{soldered} lehimli. Netlist bir teli "
                                                                                                                                                                                                                                                                                "yalnızca uçlarından bağlar ama bir "
                                                                                                                                                                                                                                                                                "lehim noktasına yaslanan çıplak bakır "
                                                                                                                                                                                                                                                                                "tezgâhta kısa devredir. Onu {hole_b} "
                                                                                                                                                                                                                                                                                "deliğinden uzak geçirin ya da üstten "
                                                                                                                                                                                                                                                                                "geçebilen izoleli tel kullanın.",
    'Solder trace {wire} passes through {hole}, whose orthogonal neighbour {hole_b} belongs to a different net (~{mm} mm of copper-to-copper gap {direction} on this board). Dragging solder along the trace risks bridging the two nets — the most common way a perfboard build fails. Verify clearance between {hole_c} and {hole_d} before soldering.': "Lehim yolu {wire}, {hole} deliğinden "
                                                                                                                                                                                                                                                                                                                                                           "geçiyor; dik komşusu {hole_b} başka bir "
                                                                                                                                                                                                                                                                                                                                                           "nete ait (bu kartta {direction} "
                                                                                                                                                                                                                                                                                                                                                           "bakırdan bakıra ~{mm} mm boşluk). "
                                                                                                                                                                                                                                                                                                                                                           "Lehimi yol boyunca sürüklemek iki neti "
                                                                                                                                                                                                                                                                                                                                                           "köprüleme riski taşır — perfboard "
                                                                                                                                                                                                                                                                                                                                                           "yapımının en sık bozulma yolu. "
                                                                                                                                                                                                                                                                                                                                                           "Lehimlemeden önce {hole_c} ile {hole_d} "
                                                                                                                                                                                                                                                                                                                                                           "arasındaki boşluğu ölçün.",
    "High voltage: net '{net}' ({volts} V) conductor {wire} runs through {hole}, directly next to {hole_b} on a different net. 2.54 mm hole spacing is near the practical creepage limit above {limit} V — increase clearance (skip a row/column) or reroute before building.": "Yüksek gerilim: '{net}' neti ({volts} "
                                                                                                                                                                                                                                                                                "V) iletkeni {wire}, {hole} deliğinden "
                                                                                                                                                                                                                                                                                "geçiyor ve başka bir netteki {hole_b} "
                                                                                                                                                                                                                                                                                "deliğinin hemen yanında. 2.54 mm delik "
                                                                                                                                                                                                                                                                                "aralığı {limit} V üstünde pratik yüzey "
                                                                                                                                                                                                                                                                                "kaçağı sınırına yakın — mesafeyi "
                                                                                                                                                                                                                                                                                "artırın (bir satır ya da sütun atlayın) "
                                                                                                                                                                                                                                                                                "ya da yapmadan önce yeniden kablolayın.",
    'Conductor(s) {wires} form an isolated island at {holes} with no component pin attached -- likely a stray solder trace, wire or bridge left over from editing.': 'Hiçbir parça pinine bağlı olmayan kopuk bir bakır adası: {wires}, {holes} üzerinde -- büyük olasılıkla düzenlemeden kalmış başıboş bir lehim yolu, tel ya da köprü.',
    'CRITICAL SHORT (power tied to ground): {where} ties together schematic nets {netnames} -- pins {pins}. This is almost certainly a solder bridge; separate the pads and re-measure isolation before applying power.': "KRİTİK KISA DEVRE (güç toprağa bağlı): "
                                                                                                                                                                                                                          "{where} şemadaki {netnames} netlerini "
                                                                                                                                                                                                                          "birleştiriyor -- pinler {pins}. Bu "
                                                                                                                                                                                                                          "neredeyse kesinlikle bir lehim köprüsü; "
                                                                                                                                                                                                                          "gücü vermeden önce pedleri ayırın ve "
                                                                                                                                                                                                                          "yalıtımı yeniden ölçün.",
    'SHORT: {where} ties together schematic nets {netnames} -- pins {pins}. This is almost certainly a solder bridge; separate the pads and re-measure isolation before applying power.': "KISA DEVRE: {where} şemadaki {netnames} "
                                                                                                                                                                                          "netlerini birleştiriyor -- pinler "
                                                                                                                                                                                          "{pins}. Bu neredeyse kesinlikle bir "
                                                                                                                                                                                          "lehim köprüsü; gücü vermeden önce "
                                                                                                                                                                                          "pedleri ayırın ve yalıtımı yeniden "
                                                                                                                                                                                          "ölçün.",
    'CRITICAL SHORT (power tied to ground): schematic nets {netnames} are joined through the plating of {plated} -- pins {pins}. A plated hole is one piece of copper, so solder of one net on one face and of another on the other face meet in it; take one of them out of that hole and re-measure isolation before applying power.': (
        "KRİTİK KISA DEVRE (güç toprağa bağlı): şemadaki {netnames} netleri kaplamalı delik "
        "üzerinden birleşiyor ({plated}) -- pinler {pins}. Kaplamalı delik tek parça bakırdır: "
        "bir yüzdeki bir netin lehimi ile öbür yüzdeki başka bir netin lehimi orada buluşur. "
        "Bunlardan birini o delikten çıkarın ve gücü vermeden önce yalıtımı yeniden ölçün."
    ),
    'SHORT: schematic nets {netnames} are joined through the plating of {plated} -- pins {pins}. A plated hole is one piece of copper, so solder of one net on one face and of another on the other face meet in it; take one of them out of that hole and re-measure isolation before applying power.': (
        "KISA DEVRE: şemadaki {netnames} netleri kaplamalı delik üzerinden birleşiyor "
        "({plated}) -- pinler {pins}. Kaplamalı delik tek parça bakırdır: bir yüzdeki bir netin "
        "lehimi ile öbür yüzdeki başka bir netin lehimi orada buluşur. Bunlardan birini o "
        "delikten çıkarın ve gücü vermeden önce yalıtımı yeniden ölçün."
    ),
    "Net '{net}' references pin(s) {pins}, but component(s) {partlist} are not placed on the board.": "'{net}' netinin bağlandığı {partlist} henüz karta yerleştirilmedi (pinler: {pins}).",
    "Net '{net}' references pin(s) {pins} on component(s) {partlist}, whose footprint could not be resolved.": "'{net}' netinin bağlandığı {partlist} için "
                                                                                                           "kılıf bulunamadı (pinler: {pins}).",
    "Net '{net}' is unrouted: all {count} of its pins are present on the board but none of them are connected to each other yet.": "'{net}' neti henüz kablolanmadı: "
                                                                                                                                   "{count} pininin hepsi kartta ama "
                                                                                                                                   "hiçbiri henüz birbirine bağlı değil.",
    "Net '{net}' is open: its pins are split across {count} separate physical connections instead of one -- {groups}.": "'{net}' neti açık: pinleri tek bir bağlantı yerine {count} ayrı fiziksel bağlantıya bölünmüş -- {groups}.",
    'entirely': 'tamamen',
    'partly': 'kısmen',
    'stands': 'duruyor',
    'stand': 'duruyor',
    'along the row': 'satır boyunca',
    'down the column': 'sütun boyunca',
    '{edge} edge, said from it': '{edge} kenarından',
    '{edges} edges, said from them': '{edges} kenarlarından',
    'on the edge: one': 'ında',
    'on the edge: several': 'larında',
    '{mm} mm tall': '{mm} mm yüksekliğinde',
    'a part whose height is not known': 'yüksekliği bilinmeyen bir parça',
    'on no net': 'hiçbir nette değil',
    'on a {netclass} net': 'bir {netclass} netinde',
    '(the gauge the cut list names for {amps} A)': '(kesim listesinin {amps} A için verdiği kalınlık)',
    'the end of {kind} {wire}': '{kind} {wire} ucu',
    'the physical connection at {hole}': '{hole} deliğindeki fiziksel bağlantı',
    'an unaddressable physical connection': 'adreslenemeyen bir fiziksel bağlantı',
    'and': 've',
    'near {hole}': '{hole} yakınında',
    'not connected to any other pin in this net': 'bu netteki başka hiçbir pine bağlı değil',
    'an unaddressable connection': 'adreslenemeyen bir bağlantı',
    "Net '{net}' declares {amps} A but solder trace {wire} ({buildup} buildup{spine}) has an estimated cross-section of {area} mm² (~{cap} A capacity at {density} A/mm²) — inadequate. Estimated resistance ~{mohm} mΩ over {length} mm, giving a ~{mv} mV drop at rated current.{recommendation}": "'{net}' neti {amps} A bildiriyor ama {wire} lehim yolunun ({buildup}{spine}) tahmini kesiti {area} mm² ({density} A/mm² ile ~{cap} A kapasite) — yetersiz. Tahmini direnç {length} mm boyunca ~{mohm} mΩ; anma akımında ~{mv} mV düşüm demek.{recommendation}",
    "Net '{net}' declares {amps} A but {wirelabel} {wire} {stated} {area} mm² (~{cap} A capacity at {density} A/mm²) — inadequate.{gauge_advice}": "'{net}' neti {amps} A bildiriyor ama {wirelabel} {wire} {stated} {area} mm² ({density} A/mm² ile ~{cap} A kapasite) — yetersiz.{gauge_advice}",
    'No hookup wire up to AWG {awg} carries that: split it across parallel runs, or bring this current onto the board on a terminal rated for it.': "AWG {awg} dahil hiçbir bağlantı teli "
                                                                                                                                                    "bunu taşımaz: birkaç paralel hatta "
                                                                                                                                                    "bölün ya da bu akımı karta ona uygun "
                                                                                                                                                    "bir klemensle getirin.",
    'Use AWG {awg} or heavier.': "AWG {awg} ya da daha kalın kullanın.",
    "Use AWG {awg} or heavier. AWG {awg_b} is {dia} mm of copper and will not go through this board's {drill} mm holes, so it has to be lap-soldered onto the pads or the current brought in on a terminal.": "AWG {awg} ya da daha kalın kullanın. "
                                                                                                                                                                                                              "AWG {awg_b} {dia} mm bakırdır ve bu "
                                                                                                                                                                                                              "kartın {drill} mm deliklerinden geçmez; "
                                                                                                                                                                                                              "pedlerin üstüne yatırılarak "
                                                                                                                                                                                                              "lehimlenmeli ya da akım bir klemensle "
                                                                                                                                                                                                              "getirilmeli.",
    'light buildup': 'az lehim',
    'normal buildup': 'normal lehim',
    'heavy buildup': 'bol lehim',
    ' + {mm} mm {material} spine': " + {mm} mm {material} tel",
    ' Adding a wire spine typically cuts this resistance by roughly an order of magnitude.': " Telli lehim yoluna çevirmek bu direnci "
                                                                                             "genellikle kabaca on kat düşürür.",
    'is AWG {awg},': 'AWG {awg},',
    'would be cut in AWG {awg}, the heaviest gauge this tool names,': 'bu aracın bildiği en kalın kalınlık olan AWG {awg} ile kesilirdi,',
    '{ref} is locked.': '{ref} kilitli.',
    "{ref} is on the solder side, which is what mirrors it; move it to the component side instead.": "{ref} lehim yüzünde ve onu aynalayan da bu; bunun yerine onu parça yüzüne taşıyın.",
    "{ref} cannot go on the solder side of a breadboard: a breadboard has no underside to put a part on.": "{ref} bir breadboard'ın lehim yüzüne konamaz: breadboard'ın altında parça takılacak bir yüz yok.",
    "{ref} cannot be on the solder side unmirrored: a part put in from underneath is turned over, which reflects its pins.": "{ref} lehim yüzünde aynalanmadan duramaz: alttan takılan parça ters çevrilir ve bu, bacaklarını aynalar.",
    "{ref} is already on the solder side.": "{ref} zaten lehim yüzünde.",
    "{ref} is already on the component side.": "{ref} zaten parça yüzünde.",
    'A component with ref "{ref}" is on the board.': '"{ref}" referanslı bir parça zaten kartta.',
    'A schematic part with ref "{ref}" is already in the design. Place that one instead, or give this a different reference.': '"{ref}" referanslı bir parça tasarımda zaten var. Onu yerleştirin ya da buna başka bir referans verin.',
    'A component with ref "{ref}" already exists.': '"{ref}" referanslı bir parça zaten var.',
    'Pin 1 of {ref} at {hole} is outside the {cols}x{rows} board.': '{ref} parçasının 1. pini {hole} deliğine düşüyor; bu delik {cols}x{rows} kartın dışında.',
    'Renaming to "{ref}" would put {pins} on two nets at once, because something already wired those pins under that reference.': '"{ref}" olarak adlandırmak {pins} pinlerini aynı anda iki nete koyar; o referansla bu pinlere zaten bağlantı yapılmış.',
    '{pin} already belongs to net "{net}". Disconnect it from there first -- a pin can only be on one net.': '{pin} zaten "{net}" netinde. Önce oradan ayırın — bir pin yalnızca bir nette olabilir.',
    '{pin} is already on net "{net}".': '{pin} zaten "{net}" netinde.',
    'A net called "{name}" already exists.': '"{name}" adlı bir net zaten var.',
    'A net needs a name.': 'Bir netin adı olmalı.',
    'A part needs a reference designator.': 'Bir parçanın referansı olmalı.',
    'A component needs a non-empty reference.': 'Bir parçanın boş olmayan bir referansı olmalı.',
    '{a} and {b} are not on one net, so there is no connection between them to draw.': '{a} ile {b} aynı nette değil; aralarında çizilecek bir bağlantı yok.',
    'A wire has to go between two different pins.': 'Bir tel iki farklı pin arasında olmalı.',
    '{a} is an end of that wire already; a branch has to come from another pin.': '{a} zaten o telin bir ucu; dal başka bir pinden çıkmalı.',
    'No wire is drawn from {a} to {b} to branch off.': '{a} ile {b} arasında dal alınacak çizili bir tel yok.',
    'The wire from {a} to {b} no longer joins one net, so it is not drawn and nothing can branch off it.': '{a}–{b} teli artık tek bir neti birleştirmiyor; çizilmiyor ve ondan dal alınamaz.',
    'The track at {hole} is already cut.': '{hole} deliğindeki şerit zaten kesik.',
    'There is already a mounting hole at {hole}.': '{hole} deliğinde zaten bir montaj deliği var.',
    'A breadboard has no tracks to cut; its clips are fixed.': "Breadboard'da kesilecek şerit yok; klipsleri sabittir.",
    '{listed} would fall outside a {cols}x{rows} board.': '{listed}, {cols}x{rows} bir kartın dışında kalır.',
    'Select the parts to turn first.': 'Önce döndürülecek parçaları seçin.',
    'Turned, these parts would not fit on the board.': 'Döndürüldüğünde bu parçalar karta sığmaz.',
    'Select the parts to mirror first.': 'Önce aynalanacak parçaları seçin.',
    'Select at least {count} parts on the board to align or distribute them.': 'Hizalamak veya dağıtmak için kartta en az {count} parça seçin.',
    'Those parts are already lined up.': 'Bu parçalar zaten hizalı.',
    'Cannot use the printed numbering as hole addresses: some holes have no printed label.': 'Basılı numaralandırma delik adresi olarak kullanılamaz: bazı deliklerin basılı etiketi yok.',
    'Cannot use the printed numbering as hole addresses: a label repeats on the same axis.': 'Basılı numaralandırma delik adresi olarak kullanılamaz: aynı eksende bir etiket tekrar ediyor.',
    'A board needs a name; it cannot be blank.': 'Kartın bir adı olmalı; boş bırakılamaz.',
    'A text note needs something in it.': 'Bir yazı notunun içinde bir şey olmalı.',
    'A label with nothing in it is an invisible thing on the board that still has to be found to be deleted.': 'İçi boş bir etiket, kartta görünmeyen ama silinmek için yine de bulunması gereken bir şeydir.',
    'Net "{name}" does not have pin(s) {pins}.': '"{name}" netinde {pins} yok.',
    "Select at least {count} items on the sheet to align them.": "Hizalamak için şemada en az {count} öğe seçin.",
    "Select at least {count} items on the sheet to distribute them.": "Dağıtmak için şemada en az {count} öğe seçin.",
    "There are no parts on this sheet to arrange.": "Bu şemada düzenlenecek parça yok.",
    "No symbol on this sheet has been positioned by hand.": "Bu şemada elle yerleştirilmiş sembol yok.",
    "None of those symbols has been positioned by hand.": "Bu sembollerin hiçbiri elle yerleştirilmemiş.",
    "Nothing to paste on the sheet.": "Şemaya yapıştırılacak bir şey yok.",
    "Every reference is already numbered that way.": "Bütün referanslar zaten bu şekilde numaralı.",
    "Two parts would share the same reference.": "İki parça aynı referansı alırdı.",
    "A part reference cannot be empty.": "Parça referansı boş olamaz.",
    "The wire is already drawn that way.": "Tel zaten böyle çizili.",
    "The wire already ends on {a}.": "Tel zaten {a} üzerinde bitiyor.",
    "A wire is drawn from {a} to {b} already.": "{a} ile {b} arasında zaten çizili bir tel var.",
    "That end of the branch from {a} lands on a wire, not a pin; draw the branch again to put it somewhere else.": "{a} pininden çıkan dalın bu ucu bir pinde değil, bir telin üzerinde; başka bir yere bağlamak için dalı yeniden çizin.",
    "The wire from {a} to {b} no longer joins one net, so it is not drawn.": "{a}–{b} teli artık tek bir neti birleştirmiyor, bu yüzden çizilmiyor.",
    "{a} branches off that wire already, so the wire cannot end on it as well.": "{a} zaten bu telden dal alıyor; tel bir de onun üzerinde bitemez.",
    "No wire is drawn from {a} to {b}.": "{a} ile {b} arasında çizili bir tel yok.",
    "No wire on the sheet joins those pins.": "Şemada bu pinleri birleştiren bir tel yok.",
    "A wire starting on another wire has to end on a pin.": "Başka bir telden başlayan tel bir pinde bitmeli.",
    "A wire starting on a port has to end on a pin.": "Bir bağlantı noktasından başlayan tel bir pinde bitmeli.",
    "A port on the sheet names the net it stands for.": "Şemadaki bir bağlantı noktası, temsil ettiği netin adını taşımalı.",
    "{net} is a {netclass} net, so it is not a supply: put a label with its name there instead.": "{net} bir {netclass} neti, yani besleme değil: oraya bunun yerine adını taşıyan bir etiket koyun.",
    "{net} is a {netclass} net, so it is not a ground: put a label with its name there instead.": "{net} bir {netclass} neti, yani toprak değil: oraya bunun yerine adını taşıyan bir etiket koyun.",
    "{pin} is on {net}, a {netclass} net: a supply called {name} would make it something else. Take the pin off {net_b} first.": "{pin}, {net} netinde ve bu bir {netclass} neti: {name} adlı bir besleme onu başka bir şeye çevirirdi. Önce pini {net_b} netinden ayırın.",
    "{pin} is on {net}, a {netclass} net: a ground called {name} would make it something else. Take the pin off {net_b} first.": "{pin}, {net} netinde ve bu bir {netclass} neti: {name} adlı bir toprak onu başka bir şeye çevirirdi. Önce pini {net_b} netinden ayırın.",
    "{pin} is on {net}, a {netclass} net: joining it to {name} would put the whole of {net_b} on a signal. Take the pin off {net_c} first.": "{pin}, {net} netinde ve bu bir {netclass} neti: {name} netine bağlamak bütün {net_b} netini bir sinyale bağlardı. Önce pini {net_c} netinden ayırın.",
    "{net} cannot be joined into itself.": "{net} kendisiyle birleştirilemez.",
    "{pin} is on no net, so there is nothing to put a part in line with.": "{pin} hiçbir nette değil; araya parça konacak bir bağlantı yok.",
    "A net's declared current must be a positive number of amps; got {said}. Pass null to say nothing about it instead.": "Bir netin akımı sıfırdan büyük bir amper değeri olmalı; girilen: {said}.",
    "A text note with nothing in it is an invisible thing on the drawing that still has to be selected to be deleted.": "İçi boş bir yazı notu, çizimde görünmeyen ama silinmek için yine de seçilmesi gereken bir şeydir.",
    "That note is already like that.": "Bu not zaten böyle.",
    "That label is already like that.": "Bu etiket zaten böyle.",
    "Text height has to be a positive number of mm.": "Yazı yüksekliği sıfırdan büyük bir mm değeri olmalı.",
    "A label {x} x {y} mm from {hole} is past the edge of the board, where it would be written on nothing.": "{hole} deliğinden {x} x {y} mm uzaktaki bir etiket kartın kenarını aşıyor; orada üzerine yazılacak bir şey yok.",
    "A label {hole} is outside the {cols}x{rows} board.": "Etiketin yeri olan {hole}, {cols}x{rows} kartın dışında.",
    "A mounting hole needs a positive diameter.": "Montaj deliğinin çapı sıfırdan büyük olmalı.",
    "A screw head ({head} mm) cannot be smaller than the hole it goes through ({bore} mm).": "Vida başı ({head} mm), geçtiği delikten ({bore} mm) küçük olamaz.",
    "An edge connector needs a non-negative start and at least one finger.": "Kenar konnektörünün en az bir parmağı olmalı ve başlangıcı sıfırdan küçük olmamalı.",
    "A {count}-finger run starting at index {start} runs past the {positions} positions along the {edge} edge.": "{start}. sıradan başlayan {count} parmak, {edge} kenardaki {positions} yeri aşıyor.",
    "Finger width must be positive and under the {pitch} mm pitch, else neighbouring fingers touch; got {mm} mm.": "Parmak genişliği sıfırdan büyük ve {pitch} mm aralıktan küçük olmalı, yoksa komşu parmaklar birbirine değer; girilen: {mm} mm.",
    "The {edge} border has no room for a finger outside the grid: the board's edge is {mm} mm from the outermost holes. Put the strip on the holes instead, or give the board a border.": "{edge} kenar payında deliklerin dışına parmak sığmıyor: kartın kenarı en dıştaki deliklere {mm} mm uzakta. Parmakları deliklerin üzerine koyun ya da karta kenar payı verin.",
    "An outside finger reaches in from the board edge and must be over 0 mm and at most {room} mm, short of the outermost pads; got {mm} mm.": "Dıştaki bir parmak kart kenarından içeri uzanır ve en dıştaki pedlere varmadan bitmesi için 0 mm'den uzun, en çok {room} mm olmalı; girilen: {mm} mm.",
    "Finger length is measured in from the board edge and must be over {least} mm (to reach its own hole) and at most {most} mm (before it reaches the next hole in); got {mm} mm.": "Parmak uzunluğu kart kenarından içeri ölçülür; kendi deliğine ulaşması için {least} mm'den uzun, bir sonraki deliğe varmaması için en çok {most} mm olmalı; girilen: {mm} mm.",
    "Another edge connector already has a finger at {hole}.": "{hole} deliğinde zaten başka bir kenar konnektörünün parmağı var.",
    "A breadboard has no mounting holes.": "Breadboard'da montaj deliği olmaz.",
    "A breadboard has no mounting holes; remove them first.": "Breadboard'da montaj deliği olmaz; önce onları kaldırın.",
    "A breadboard has no edge connectors.": "Breadboard'da kenar konnektörü olmaz.",
    "A breadboard has no edge connectors; remove them first.": "Breadboard'da kenar konnektörü olmaz; önce onları kaldırın.",
    "Pitch and pad/drill diameters must be positive.": "Aralık, ped çapı ve delik çapı sıfırdan büyük olmalı.",
    "Drill diameter must be smaller than the pad.": "Delik çapı ped çapından küçük olmalı.",
    "An oblong pad needs a pad length longer than its {mm} mm width; got {said}. A pad that is as long as it is wide is a round pad.": "Oval pedin boyu, {mm} mm olan eninden büyük olmalı; girilen: {said}. Boyu enine eşit olan ped yuvarlak peddir.",
    "A board border cannot be negative.": "Kartın kenar payı sıfırdan küçük olamaz.",
    "A printed line needs some text.": "Basılı satırda bir yazı olmalı.",
    "Conductor {wire} passes through {hole}, outside a {cols}x{rows} board.": "{wire} bağlantısı {hole} deliğinden geçiyor; bu delik {cols}x{rows} bir kartın dışında kalır.",
    "The track cut at {hole} would fall outside a {cols}x{rows} board.": "{hole} deliğindeki şerit kesiği {cols}x{rows} bir kartın dışında kalır.",
    "The label “{said}” at {hole} would fall outside a {cols}x{rows} board.": "{hole} deliğindeki “{said}” etiketi {cols}x{rows} bir kartın dışında kalır.",
    "Mounting hole {wire} at {hole} would fall outside a {cols}x{rows} board.": "{hole} deliğindeki montaj deliği {cols}x{rows} bir kartın dışında kalır ({wire}).",
    "Edge connector {wire} runs to index {last} along the {edge} edge, past the {positions} available on a {cols}x{rows} board.": "{edge} kenardaki {wire} kenar konnektörü {last}. sıraya kadar uzanıyor; {cols}x{rows} bir kartta yalnızca {positions} yer var.",
    "Edge connector {wire} has {mm} mm fingers, which at a {pitch} mm pitch would touch each other.": "{wire} kenar konnektörünün {mm} mm'lik parmakları {pitch} mm aralıkta birbirine değer.",
    "Edge connector {wire} stands in the {edge} border, which on this board leaves no room for it beside the outermost pads.": "{wire} kenar konnektörü {edge} kenar payında duruyor; bu kartta en dıştaki pedlerin yanında ona yer kalmıyor.",
    "Conductor {wire} is laid on the finger at {hole}, which this change takes away. Delete the solder on it first.": "{wire} bağlantısı {hole} parmağının üzerinde ve bu değişiklik o parmağı kaldırıyor. Önce üzerindeki lehimi silin.",
    "A height limit must be a positive number of millimetres; got {said}. Pass null to remove the limit instead.": "Yükseklik sınırı sıfırdan büyük bir milimetre değeri olmalı; girilen: {said}.",
    "This board has no pads on the component side, so solder can only be laid underneath.": "Bu kartın parça yüzünde ped yok; lehim yalnızca alt yüze yapılabilir.",
    "{hole} is a finger with no hole: only solder goes on it, and only on a face it has copper on.": "{hole} deliği olmayan bir parmak: üzerine yalnızca lehim yapılır, o da yalnızca bakırı olan yüzde.",
    "{hole} is a finger with no hole: only solder goes on it, and only on a face it has copper on (this one is on the {face}).": "{hole} deliği olmayan bir parmak: üzerine yalnızca lehim yapılır, o da yalnızca bakırı olan yüzde (bu parmağın bakırı: {face}).",
    "{start} and {end} are not two fingers on one edge: a rail runs along one strip, from the finger beside an outermost hole ('A2/L') to another.": "{start} ile {end} aynı kenarın iki parmağı değil: ray tek bir kenar boyunca, en dıştaki bir deliğin yanındaki parmaktan ('A2/L') başka bir parmağa uzanır.",
    "{hole} is not beside this rail: a bridge joins an outermost hole to the finger beside it, and that finger has to be one the rail is laid on.": "{hole} bu rayın yanında değil: köprü, en dıştaki bir deliği yanındaki parmağa bağlar ve ray o parmağın üzerinden geçmelidir.",
    "A cable with ref \"{ref}\" is in the system.": "Sistemde \"{ref}\" referanslı bir kablo var.",
    "A cable with ref \"{ref}\" is already in the system.": "Sistemde \"{ref}\" referanslı bir kablo zaten var.",
    "A part with ref \"{ref}\" is on a board.": "\"{ref}\" referanslı bir parça kartlardan birinde.",
    "A part with ref \"{ref}\" is in the design.": "\"{ref}\" referanslı bir parça tasarımda var.",
    "A component with ref \"{ref}\" is on {board}.": "\"{ref}\" referanslı bir parça zaten var: {board}.",
    "A cable needs a reference, such as W1.": "Kablonun W1 gibi bir referansı olmalı.",
    "{ref}'s {end} end is fitted to a part that is not on board {board_id}.": "{ref} kablosunun {end} ucu, {board_id} kartında olmayan bir parçaya takılı kalırdı.",
    "Take {ref} off it first.": "Önce {ref} kablosunu çıkarın.",
    "{ref} has no wires; a cable carries at least one.": "{ref} kablosunda tel yok; bir kabloda en az bir tel olur.",
    "{ref}'s length has to be more than nothing.": "{ref} kablosunun uzunluğu sıfırdan büyük olmalı.",
    "{ref} runs from a connector back to itself.": "{ref} bir konnektörden yine kendisine gidiyor.",
    "Two wires of {ref} land on {ref_b} pin {pin_no}.": "{ref} kablosunun iki teli {ref_b} parçasının {pin_no}. pinine geliyor.",
    "The first board is the document itself and cannot be taken out of it.": "İlk kart belgenin kendisidir; belgeden çıkarılamaz.",
    "{ref} reaches this board; take it off first.": "{ref} bu karta bağlı; önce onu çıkarın.",
    "{refs_listed} reach this board; take them off first.": "{refs_listed} bu karta bağlı; önce onları çıkarın.",
    "The part is on that board already: move it there instead.": "Parça zaten o kartta: onu kartın içinde taşıyın.",
    "{ref} is already drawn there.": "{ref} zaten orada çizili.",
    "{ref} is on the board: only a part on wires or on a cable is drawn beside it.": "{ref} kartın üzerinde: yalnızca telle ya da kabloyla bağlı parçalar kartın yanına çizilir.",
    "{ref} pin {pin_no} ({net}): {ref_b} has no pin on {net_b}.": "{ref} parçasının {pin_no}. pini ({net}): {ref_b} parçasının {net_b} netinde pini yok.",
    "{ref} pins {numbers} ({net}): {ref_b} has no pin on {net_b}.": "{ref} parçasının {numbers} pinleri ({net}): {ref_b} parçasının {net_b} netinde pini yok.",
    "{net} is on {ref} pin {pin_no} and {ref_b} pins {numbers}: which goes to which is yours to say.": "{net}, {ref} parçasının {pin_no}. pininde ve {ref_b} parçasının {numbers} pinlerinde: hangisinin hangisine gideceğini siz seçin.",
    "{net} is on {ref} pins {numbers} and {ref_b} pin {pin_no}: which goes to which is yours to say.": "{net}, {ref} parçasının {numbers} pinlerinde ve {ref_b} parçasının {pin_no}. pininde: hangisinin hangisine gideceğini siz seçin.",
    "{net} is on {ref} pins {numbers} and {ref_b} pins {others}: which goes to which is yours to say.": "{net}, {ref} parçasının {numbers} pinlerinde ve {ref_b} parçasının {others} pinlerinde: hangisinin hangisine gideceğini siz seçin.",
    "The list is not readable JSON.": "Liste okunabilir bir JSON değil.",
    "The first row has to name the columns: value, case, quantity, note.": "İlk satır sütunların adını vermeli: değer, kılıf, adet, not.",
    "Row {row} has more cells than the row of headings, and was left out: a value with a comma in it goes in quotes, as \"4,7k\".": "{row}. satırda başlık satırından çok hücre var, satır alınmadı: içinde virgül olan bir değer tırnak içine yazılır, \"4,7k\" gibi.",
    "Row {row} is not readable, and the list was read up to it.": "{row}. satır okunamadı; liste oraya kadar okundu.",
    "Row {row} names no part, and was left out.": "{row}. satırda parça adı yok, satır alınmadı.",
    "Row {row} says no number of parts, and was left out.": "{row}. satırda adet yok, satır alınmadı.",
    'Row {row}: "{text}" is not a number of parts, and the row was left out.': '{row}. satır: "{text}" bir adet değil, satır alınmadı.',
    'Row {row}: no case is called "{text}". The part is counted, but check that it fits.': '{row}. satır: "{text}" diye bir kılıf yok. Parça sayıldı ama yerine uyduğuna bakın.',
    "Its case is not on the list: check that it fits.": "Listede kılıfı yazmıyor: yerine uyduğuna bakın.",
    "It is in another case: its legs may not reach the same holes.": "Kılıfı farklı: bacakları aynı deliklere yetişmeyebilir.",
    "{value} instead of {wanted}: {percent}% lower.": "{wanted} yerine {value}: %{percent} daha düşük.",
    "{value} instead of {wanted}: {percent}% higher.": "{wanted} yerine {value}: %{percent} daha yüksek.",
    "is numbered as the mirror image of a real two-row header: a ribbon cable, a programmer or a module plugged onto it has its odd and even pins swapped": "gerçek iki sıralı başlığın ayna görüntüsü olarak numaralı: takılan şerit kabloda, programlayıcıda ya da modülde tek ve çift pinler yer değiştirir",
    "draws a GY-521's board on the wrong side of its header, the mirror image of the real one: a module laid over it puts each pin in its mirror's hole, VCC in INT's": "GY-521 kartını başlığının yanlış tarafında, gerçeğinin ayna görüntüsü olarak çiziyor: üstüne konan modülün her pini aynasındaki deliğe gelir, VCC de INT'in deliğine",
    "is a solid block where the SSD1306 module is a board standing 8.5 mm up on its header: it is drawn as a grey slab, and a short part beside the header cannot go under it": "dolu bir blok, oysa SSD1306 modülü başlığının üstünde 8,5 mm yukarıda duran bir karttır: gri bir kütle olarak çizilir ve başlığın yanındaki kısa bir parça altına giremez",
    "says the tallest thing on an nRF24L01+ module stands 2 mm, where its crystal, an HC-49/US can, stands up to 3.8 mm (YXC's drawing): a part that fits under 2 mm of room may not fit under the module": "nRF24L01+ modülünün en yüksek yerini 2 mm sayıyor, oysa üstündeki kristal (HC-49/US) 3,8 mm'ye kadar çıkar (YXC'nin çizimi): 2 mm boşluğa sığan bir parça modülün altına sığmayabilir",
    "puts an HC-SR04's body 2.75 mm behind its pins, where nothing stands, and stops it 3.9 mm short of where its transducers reach in front: a part placed there stands where the cans are, and nothing says so": "HC-SR04'ün gövdesini pinlerinin 2,75 mm arkasına, hiçbir şeyin durmadığı yere koyuyor ve öndeki algılayıcılarının 3,9 mm gerisinde bitiriyor: oraya konan parça algılayıcıların yerinde durur ve hiçbir uyarı çıkmaz",
    "{ref}'s package \"{package}\" {older}. Put it on \"{package_b}\" with Use the Current Package in Properties, then draw its wires again: it stays in the same holes, but each pin is in another one.": "{ref}: \"{package}\" kılıfı {older}. Özellikler'deki Güncel Kılıfı Kullan düğmesiyle \"{package_b}\" kılıfına geçirin, sonra tellerini yeniden çizin: parça aynı deliklerde kalır, ama her pin bunların bir başkasına geçer.",
    "{ref}'s package \"{package}\" {older}. Choose the part again under Properties' Change… -- one step, its pins stay where they are -- or from the Library: it is \"{package_b}\" now.": "{ref}: \"{package}\" kılıfı {older}. Parçayı Özellikler'de Değiştir… ile (tek adım, pinleri yerinde kalır) ya da Kütüphane'den yeniden seçin: artık kılıfı \"{package_b}\".",
    "Check that it is rated for {rating}.": "{rating} için uygun olduğuna bakın.",
    "Check that it has no plus and minus side.": "Artı ve eksi ucu olmayan türden olduğuna bakın.",
    "Its colour is not on the list: check it against {wanted}.": "Listede rengi yazmıyor: {wanted} ile karşılaştırın.",
    "{value} is another version of {wanted}: compare their datasheets.": "{value}, {wanted} parçasının başka bir sürümü: veri sayfalarını karşılaştırın.",
    "There is no room for a track from {hole} to {hole_b}: join them with a wire on the finished board.": "{hole} deliğinden {hole_b} deliğine iz çekecek yer yok: bitmiş kartta ikisini bir telle birleştirin.",
    "The connection from {hole} to {hole_b} leaves the board and was left out.": "{hole} deliğinden {hole_b} deliğine giden bağlantı kartın dışına çıkıyor, dışarıda bırakıldı.",
    "Skipped unknown footprint '{footprint_id}' on {ref}.": "{ref} parçasının '{footprint_id}' kılıfı bilinmiyor, atlandı.",
    "Drill 4 corner mounting holes ({mm} mm)": "Köşelere 4 montaj deliği del ({mm} mm)",
    "Drill {mm} mm mounting hole at {hole}": "{hole} deliğine {mm} mm montaj deliği del",
    "Drill {count} mounting holes": "{count} montaj deliği del",
    "Remove mounting hole {id}": "{id} montaj deliğini kaldır",
    "Add {count}-finger edge connector on the {edge} edge": "{edge} kenara {count} parmaklı kenar konnektörü ekle",
    "Remove edge connector {id}": "{id} kenar konnektörünü kaldır",
    "Limit build height to {mm} mm": "Montaj yüksekliğini {mm} mm ile sınırla",
    "Remove the build height limit": "Montaj yüksekliği sınırını kaldır",
    "Judge parts by their bodies, {mm} mm apart": "Parçaları gövdelerine göre ölç ({mm} mm aralık)",
    "Judge parts by their courtyards": "Parçaları güvenlik paylarına göre ölç",
    "Name the board {name}": "Karta {name} adını ver",
    "Write “{text}” on the board at {hole}": "Karta, {hole} deliğine “{text}” yaz",
    "Edit a label on the board": "Karttaki bir etiketi düzenle",
    "Delete {count} label from the board": "Karttan {count} etiketi sil",
    "Delete {count} labels from the board": "Karttan {count} etiketi sil",
    "Delete {ref}": "{ref} parçasını sil",
    "Update {ref}": "{ref} parçasını güncelle",
    'Placement unchanged ({movable} movable part, {moves} moves tried) — nothing found would be cheaper to build than the board you have ({cost} against {other})': 'Yerleşim değişmedi ({movable} taşınabilir parça, {moves} hamle denendi) — elinizdeki karttan daha ucuza kurulacak bir düzen bulunamadı (sizinki {cost}, en iyi aday {other})',
    'Placement unchanged ({movable} movable parts, {moves} moves tried) — nothing found would be cheaper to build than the board you have ({cost} against {other})': 'Yerleşim değişmedi ({movable} taşınabilir parça, {moves} hamle denendi) — elinizdeki karttan daha ucuza kurulacak bir düzen bulunamadı (sizinki {cost}, en iyi aday {other})',
    'Placement unchanged ({movable} movable part, {moves} moves tried)': 'Yerleşim değişmedi ({movable} taşınabilir parça, {moves} hamle denendi)',
    'Placement unchanged ({movable} movable parts, {moves} moves tried)': 'Yerleşim değişmedi ({movable} taşınabilir parça, {moves} hamle denendi)',
    '{count} part placed': '{count} parça yerleşti',
    '{count} parts placed': '{count} parça yerleşti',
    "{count} turned": "{count} tanesi döndü",
    "~{mm} mm less connection length": "bağlantı uzunluğu ~{mm} mm kısaldı",
    "~{mm} mm more connection length": "bağlantı uzunluğu ~{mm} mm uzadı",
    "about the same connection length": "bağlantı uzunluğu hemen hemen aynı",
    '{count} overlap cleared': '{count} çakışma giderildi',
    '{count} overlaps cleared': '{count} çakışma giderildi',
    '{count} part brought back over the board': '{count} parça kartın üstüne geri getirildi',
    '{count} parts brought back over the board': '{count} parça kartın üstüne geri getirildi',
    '{count} blocked wire entry cleared': 'kapalı {count} tel girişi açıldı',
    '{count} blocked wire entries cleared': 'kapalı {count} tel girişi açıldı',
    '{count} terminal turned to face their edge': '{count} klemens kenarına bakacak şekilde döndü',
    '{count} terminals turned to face their edge': '{count} klemens kenarına bakacak şekilde döndü',
    '{count} hot pair moved apart': 'ısınan {count} parça çifti birbirinden uzaklaştırıldı',
    '{count} hot pairs moved apart': 'ısınan {count} parça çifti birbirinden uzaklaştırıldı',
    '{count} part moved out from under a module': '{count} parça bir modülün altından çıkarıldı',
    '{count} parts moved out from under a module': '{count} parça bir modülün altından çıkarıldı',
    '{count} part moved out from under a screw head': '{count} parça vida başının altından çıkarıldı',
    '{count} parts moved out from under a screw head': '{count} parça vida başının altından çıkarıldı',
    'wiring cost {cost}': 'kablolama maliyeti {cost}',
    '{made} connection wired across {closed}/{considered} nets': '{closed}/{considered} nette {made} bağlantı kablolandı',
    '{made} connections wired across {closed}/{considered} nets': '{closed}/{considered} nette {made} bağlantı kablolandı',
    "{count} on the solder side, under the board: Ctrl+F turns it over": (
        "{count} tanesi lehim yüzünde, kartın altında: Ctrl+F kartı çevirir"
    ),
    "{count} on the component side: Ctrl+F turns the board over": (
        "{count} tanesi parça yüzünde: Ctrl+F kartı çevirir"
    ),
    '{count} could not be wired': '{count} tanesi kablolanamadı',
    "{closed} of {considered} nets wired": "{considered} netin {closed} tanesi kablolandı",
    "{count} connection could not be wired": "{count} bağlantı kablolanamadı",
    "{count} connections could not be wired": "{count} bağlantı kablolanamadı",
    "{count} needed an insulated wire or jumper": "{count} tanesi izoleli tel ya da jumper istedi",
    '{count} pad to measure for isolation': 'yalıtımı ölçülecek {count} ped',
    '{count} pads to measure for isolation': 'yalıtımı ölçülecek {count} ped',
    '{count} wiring orders tried': '{count} kablolama sırası denendi',
    '{count} old conductor removed': '{count} eski iletken kaldırıldı',
    '{count} old conductors removed': '{count} eski iletken kaldırıldı',
    '{count} connection wired again': '{count} bağlantı yeniden kablolandı',
    '{count} connections wired again': '{count} bağlantı yeniden kablolandı',
    '{count} conductor now': 'şimdi {count} iletken',
    '{count} conductors now': 'şimdi {count} iletken',
    "Nothing to do: every net is already right on this board.": "Yapılacak bir şey yok: bu karttaki her net zaten doğru.",
    '{count} cut': '{count} kesim',
    '{count} cuts': '{count} kesim',
    '{count} link': '{count} köprü',
    '{count} links': '{count} köprü',
    '{count} jumper': '{count} jumper',
    '{count} jumpers': '{count} jumper',
    "line": "çizgi",
    "rectangle": "dikdörtgen",
    "circle": "daire",
    "text": "metin",
    "left": "sol",
    "right": "sağ",
    "top": "üst",
    "component": "parça",
    "solder": "lehim",
    "the body of {refs}": "{refs} gövdesinin",
    "the bodies of {refs}": "{refs} gövdelerinin",
    "{net} prefers the {faceside} side, but this board has no pads there, so it is wired on the {faceside_b} side.": "{net} {faceside} yüzünü tercih ediyor, ama bu kartın orada pedi yok; bu yüzden {faceside_b} yüzünde kablolandı.",
    "{net} prefers the {faceside} side, but its pins there are under {refs}, so it is wired on the {faceside_b} side.": "{net} {faceside} yüzünü tercih ediyor, ama oradaki pinleri {refs} altında; bu yüzden {faceside_b} yüzünde kablolandı.",
    "{net} prefers the {faceside} side, but no clear way was found there, so it is wired on the {faceside_b} side.": "{net} {faceside} yüzünü tercih ediyor, ama orada açık bir yol bulunamadı; bu yüzden {faceside_b} yüzünde kablolandı.",
    "{net} prefers the {faceside} side, but {count} of its {total} connections are wired on the {faceside_b} side: this board has no pads there.": "{net} {faceside} yüzünü tercih ediyor, ama {total} bağlantısından {count} tanesi {faceside_b} yüzünde kablolandı: bu kartın orada pedi yok.",
    "{net} prefers the {faceside} side, but {count} of its {total} connections are wired on the {faceside_b} side: its pins there are under {refs}.": "{net} {faceside} yüzünü tercih ediyor, ama {total} bağlantısından {count} tanesi {faceside_b} yüzünde kablolandı: oradaki pinleri {refs} altında.",
    "{net} prefers the {faceside} side, but {count} of its {total} connections are wired on the {faceside_b} side: no clear way was found for them there.": "{net} {faceside} yüzünü tercih ediyor, ama {total} bağlantısından {count} tanesi {faceside_b} yüzünde kablolandı: onlar için orada açık bir yol bulunamadı.",
    "{net} prefers the {faceside} side, but {count} of its {total} connections are wired on the {faceside_b} side: {covered} because its pins there are under {refs}, {open} because no clear way was found for them there.": "{net} {faceside} yüzünü tercih ediyor, ama {total} bağlantısından {count} tanesi {faceside_b} yüzünde kablolandı: {covered} tanesi oradaki pinleri {refs} altında olduğu için, {open} tanesi orada açık bir yol bulunamadığı için.",
    "{net} prefers the {faceside} side, but it is wired on the {faceside_b} side: {covered} of its connections because its pins there are under {refs}, {open} because no clear way was found for them there.": "{net} {faceside} yüzünü tercih ediyor, ama {faceside_b} yüzünde kablolandı: bağlantılarından {covered} tanesi oradaki pinleri {refs} altında olduğu için, {open} tanesi orada açık bir yol bulunamadığı için.",
    "{net} is wired on the {faceside} side on {count} of its {total} connections.": "{net} {total} bağlantısından {count} tanesinde {faceside} yüzünde kablolandı.",
    "{net} is wired on the {faceside} side.": "{net} {faceside} yüzünde kablolandı.",
    "{pins} are under the bodies, so each wire ends in the free hole beside it, and a short lead offcut underneath joins that hole to its pin.": "{pins} gövdelerin altında kaldığı için her tel yanındaki boş delikte biter; altta kısa birer bacak artığı o deliği pinine bağlar.",
    "{pins} are under the body, so each wire ends in the free hole beside it, and a short lead offcut underneath joins that hole to its pin.": "{pins} gövdenin altında kaldığı için her tel yanındaki boş delikte biter; altta kısa birer bacak artığı o deliği pinine bağlar.",
    "{pins} is under the body, so its wire ends in the free hole beside it, and a short lead offcut underneath joins that hole to the pin.": "{pins} gövdenin altında kaldığı için tel yanındaki boş delikte biter; altta kısa bir bacak artığı o deliği pine bağlar.",
    "bottom": "alt",
    "paste": "yapıştır",
    "duplicate": "çoğalt",
    # -- Rearrange's cards (ui/arrangements.py) ------------------------------------------
    # The strip's cards are "seçenek": "kart" is the board.
    "Arrangements": "Yerleşimler",
    "Try Other Arrangements": "Başka Yerleşimler Dene",
    "Search again from another starting point and add what it finds to these cards. "
    "Nothing found before is lost.": (
        "Başka bir başlangıç noktasından yeniden arayın; bulunanlar bu seçeneklere eklenir. "
        "Önceden bulunanların hiçbiri kaybolmaz."
    ),
    "Put the cards away and keep the board as it is. Rearrange brings them back.": (
        "Seçenekleri kapatın, kart olduğu gibi kalsın. Yeniden Diz onları geri getirir."
    ),
    "Back to Your Board": "Kartınıza Dön",
    "Show the board as it is again (Esc).": "Kartı yeniden olduğu gibi gösterin (Esc).",
    "Apply This Arrangement": "Bu Yerleşimi Uygula",
    "Recommended": "Önerilen",
    "Your board": "Kartınız",
    "Arrangement {number}": "Yerleşim {number}",
    "No wiring": "Kablolama yok",
    "{count} solder run": "{count} lehim yolu",
    "{count} solder runs": "{count} lehim yolu",
    "{count} insulated wire": "{count} izoleli tel",
    "{count} insulated wires": "{count} izoleli tel",
    "{count} bare wire": "{count} çıplak tel",
    "{count} bare wires": "{count} çıplak tel",
    "Not wired: the search was stopped first": "Kablolanmadı: arama daha önce durduruldu",
    "Wired after you choose it": "Seçtiğinizde kablolanır",
    "Every connection made": "Bütün bağlantılar kuruldu",
    "{count} connection not made": "{count} bağlantı kurulamadı",
    "{count} connections not made": "{count} bağlantı kurulamadı",
    "Parts stay where they are": "Parçalar yerinde kalır",
    "{count} part moves": "{count} parça yer değiştirir",
    "{count} parts move": "{count} parça yer değiştirir",
    "{count} part hard to build": "{count} parçanın yapımı zor",
    "{count} parts hard to build": "{count} parçanın yapımı zor",
    "Each one was wired and compared. Click one to see it on the board (1–{last}).": (
        "Her biri kablolanıp karşılaştırıldı. Kartta görmek için birine tıklayın (1–{last})."
    ),
    "Show it on the board ({key}).": "Kartta gösterin ({key}).",
    "Trying arrangements…": "Yerleşimler deneniyor…",
    "Wiring each arrangement the way Auto-wire would, to compare them…": (
        "Karşılaştırmak için her yerleşim Otomatik Kablola'nın yapacağı gibi kablolanıyor…"
    ),
    "That search found nothing the cards do not already show.": (
        "Bu arama, seçeneklerde olmayan yeni bir şey bulamadı."
    ),
    "Nothing found is cheaper to build than the board as it is. Click an arrangement to "
    "see it here anyway.": (
        "Bulunanların hiçbiri kartın şu anki hâlinden daha kolay yapılmıyor. Yine de burada "
        "görmek için bir yerleşime tıklayın."
    ),
    "This is the board as it is. Click an arrangement to see it here.": (
        "Bu, kartın şu anki hâli. Burada görmek için bir yerleşime tıklayın."
    ),
    "{name} is on the board below; nothing has changed yet.": (
        "{name} aşağıdaki kartta gösteriliyor; henüz hiçbir şey değişmedi."
    ),
    "{name} is on the board below; nothing has changed yet. Apply moves the parts and "
    "replaces the wiring with this.": (
        "{name} aşağıdaki kartta gösteriliyor; henüz hiçbir şey değişmedi. Uygula, "
        "parçaları taşır ve kablolamayı bununla değiştirir."
    ),
    "{name} is on the board below; nothing has changed yet. It was not wired before the "
    "search stopped, so it cannot replace the board's wiring.": (
        "{name} aşağıdaki kartta gösteriliyor; henüz hiçbir şey değişmedi. Arama durmadan "
        "önce kablolanmadığı için kartın kablolamasının yerini alamaz."
    ),
    "{name} is on the board below; nothing has changed yet. Only the parts move: "
    "Auto-wire lays the wiring the card counts.": (
        "{name} aşağıdaki kartta gösteriliyor; henüz hiçbir şey değişmedi. Yalnızca "
        "parçalar taşınır: seçenekte sayılan kablolamayı Otomatik Kablola döşer."
    ),
    "Replace the wiring?": "Kablolama değiştirilsin mi?",
    "Replace the Wiring": "Kablolamayı Değiştir",
    "The {count} conductor on the board, hand-laid or not, is replaced by the {laid} this "
    "arrangement was wired with. Undo brings it back.": (
        "Karttaki {count} iletken, elle döşenmiş olsa bile, bu yerleşimin kablolandığı "
        "{laid} ile değiştirilir. Geri Al onu geri getirir."
    ),
    "All {count} conductors on the board, hand-laid ones included, are replaced by the "
    "{laid} this arrangement was wired with. Undo brings them back.": (
        "Karttaki {count} iletkenin tümü, elle döşenenler de dahil, bu yerleşimin "
        "kablolandığı {laid} ile değiştirilir. Geri Al onları geri getirir."
    ),
    "wired again: {wiring}": "yeniden kablolandı: {wiring}",
    # A finding on one board of a system, the board said before it.
    "On {board}: {finding}": "{board} üzerinde: {finding}",
    "Body": "Gövde",
    "Body wattage and lead span — click to change.": (
        "Gövde gücü ve bacak açıklığı — değiştirmek için tıklayın."
    ),
    "The lead span: how many holes apart the two leads go in.": (
        "Bacak aralığı: iki bacağın kaç delik arayla takıldığı."
    ),
    "Span": "Açıklık",
    "{count} holes": "{count} delik",
    "Fit board to hole grid": "Kartı delik ızgarasına oturt",
    "Cut the board flush round its outermost holes, with no extra margin.": (
        "Kartı en dıştaki deliklerin hemen çevresinden, fazladan kenar boşluğu bırakmadan keser."
    ),
    "Border": "Kenar boşluğu",
    "Axes": "Eksenler",
    "Letters across": "Yatayda harfler",
    "Numbers across": "Yatayda sayılar",
    "Standard numbering: letters across the columns, numbers down the rows.": (
        "Standart numaralandırma: sütunlarda harfler, satırlarda sayılar."
    ),
    "Swapped numbering: numbers across the columns, letters down the rows.": (
        "Ters numaralandırma: sütunlarda sayılar, satırlarda harfler."
    ),
    "How lettered runs carry on past Z: spreadsheet (AA, AB…) or doubled (AA, BB…).": (
        "Harfli dizilerin Z'den sonra nasıl devam ettiği: tablo (AA, AB…) ya da ikili (AA, BB…)."
    ),
    "after Z": "Z sonrası",
    "{first}–{last} cannot be printed: in doubled letters a label is one letter repeated (A, BB, CCC).": (
        "{first}–{last} basılamaz: ikili harflerde etiket tek bir harfin tekrarıdır (A, BB, CCC)."
    ),
    "A printed {axis} legend's letters go on past Z as one of: spreadsheet, doubled; not {letters}.": (
        "Basılı {axis} ekseninin harfleri Z'den sonra yalnızca şu biçimlerden biriyle devam eder: "
        "spreadsheet, doubled; {letters} değil."
    ),
    "Update Parts from Netlist": "Netlist'ten Parçaları Güncelle",
    "{name} differs from existing parts in this design. Choose which updates to apply (one Undo step).": (
        "{name} bu tasarımdaki mevcut parçalarla farklılık gösteriyor. "
        "Hangi güncellemelerin uygulanacağını seçin (tek Geri Al adımı)."
    ),
    "Changes": "Değişiklikler",
    "On board": "Kartta",
    "pin names updated": "pin adları güncellendi",
    "pin roles updated": "pin rolleri güncellendi",
    "symbol → {symbol}": "sembol → {symbol}",
    "locked — unlock to change package": "kilitli — kılıfı değiştirmek için kilidi açın",
    "Changing a placed part's package removes its lead bends; existing wires stay for DRC and LVS to check.": (
        "Yerleştirilmiş bir parçanın kılıfını değiştirmek bacak bükümlerini kaldırır; "
        "mevcut teller DRC ve LVS kontrolü için yerinde kalır."
    ),
    "Select All": "Tümünü Seç",
    "Select None": "Hiçbirini Seçme",
    "Skip": "Atla",
    "Update Selected": "Seçilenleri Güncelle",
    "Update {count} Selected": "Seçili {count} Parçayı Güncelle",
    "Mount": "Montaj",
    "Flat": "Yatık",
    "Standing": "Dik",
    "Lie the body flat across its holes, or stand it upright over one hole to save board space.": (
        "Gövdeyi delikler boyunca yatık yerleştirin veya kartta yer kazanmak için tek delik üstünde dik oturtun."
    ),
    "Leads": "Bacaklar",
    "Inline": "Sıralı",
    "Staggered": "Çapraz",
    "TO-92 lead layout: all three legs in one row, or middle leg one row back.": (
        "TO-92 bacak düzeni: üç bacak tek sırada veya orta bacak bir satır geride."
    ),
    "&KiCad Netlist (.net)…": "&KiCad Netlisti (.net)…",
    "SP&ICE Netlist (.cir)…": "SP&ICE Netlisti (.cir)…",
    "PCB &Fabrication Files (Gerber)…": "PC&B Üretim Dosyaları (Gerber)…",
    "Turn the placed parts and wiring into a 2-layer through-hole PCB and write a Gerber X2 + Excellon drill ZIP ready for a fab house (JLCPCB, PCBWay…).": (
        "Yerleştirilen parçaları ve kablolamayı 2 katmanlı delik içi PCB'ye dönüştürür ve "
        "üretime hazır (JLCPCB, PCBWay…) bir Gerber X2 + Excellon delik ZIP'i yazar."
    ),
    "Place at least one part before exporting PCB fabrication files.": (
        "PCB üretim dosyalarını dışa aktarmadan önce en az bir parça yerleştirin."
    ),
    "Export PCB Fabrication Files (Gerber)": "PCB Üretim Dosyalarını Dışa Aktar (Gerber)",
    "Gerber ZIP archive (*.zip)": "Gerber ZIP arşivi (*.zip)",
    "Exported with warnings": "Uyarılarla dışa aktarıldı",
    "Wrote {path}, with {count} warning(s):\n\n{details}": (
        "{path} yazıldı, {count} uyarı var:\n\n{details}"
    ),
    "Write the circuit as a KiCad Eeschema netlist (.net) with footprints, pin names and nets — ready to open in KiCad or re-import later.": (
        "Devreyi kılıflar, bacak adları ve net'lerle birlikte KiCad Eeschema netlisti (.net) olarak yazar — KiCad'de açmaya veya yeniden içe aktarmaya hazır."
    ),
    "Write the circuit as a SPICE netlist (.cir) for ngspice or LTspice: ground mapped to node 0, R/C/L values normalised, and diode/transistor leads ordered by pin name.": (
        "Devreyi ngspice veya LTspice için SPICE netlisti (.cir) olarak yazar: toprak düğüm 0'a eşlenir, R/C/L değerleri düzenlenir ve diyot/transistör bacakları pin adına göre sıralanır."
    ),
    "This document has no parts or nets to export yet.": (
        "Bu belgede henüz dışa aktarılacak parça veya net yok."
    ),
    "Export KiCad Netlist": "KiCad Netlistini Dışa Aktar",
    "Export SPICE Netlist": "SPICE Netlistini Dışa Aktar",
    "KiCad netlist (*.net)": "KiCad netlisti (*.net)",
    "SPICE netlist (*.cir *.sp *.net)": "SPICE netlisti (*.cir *.sp *.net)",
    "Straighten Wire": "Teli Düzleştir",
    "Straighten {count} Wire": "{count} Teli Düzleştir",
    "Straighten {count} Wires": "{count} Teli Düzleştir",
    "Remove all bends and run this wire straight from end to end (upgrades bare wire to insulated if it would cross another net).": (
        "Tüm kıvrımları kaldırır ve bu teli uçtan uca düz çeker (çıplak tel başka bir net'i kesiyorsa otomatik izole tele yükseltir)."
    ),
    "Remove all bends and run each selected wire straight from end to end (upgrades bare wire to insulated if it would cross another net).": (
        "Tüm kıvrımları kaldırır ve seçili telleri uçtan uca düz çeker (çıplak tel başka bir net'i kesiyorsa otomatik izole tele yükseltir)."
    ),
    "Strai&ghten All Bent Wires": "Kı&vrımlı Telleri Düzleştir",
    "Remove all bends from every bent wire on this board so each runs straight from end to end in one Undo step. Bare wires that would cross another net are upgraded to insulated automatically.": (
        "Bu karttaki tüm kıvrımlı tellerin kıvrımlarını tek Geri Al adımında kaldırıp uçtan uca düz yapar. Başka bir net'i kesecek çıplak teller otomatik izole tele yükseltilir."
    ),
    "No bent wires to straighten on this board.": "Bu kartta düzleştirilecek kıvrımlı tel yok.",
    "Straightened {count} wire ({bends} bends removed).": "{count} tel düzleştirildi ({bends} kıvrım kaldırıldı).",
    "Straightened {count} wires ({bends} bends removed).": "{count} tel düzleştirildi ({bends} kıvrım kaldırıldı).",
    "{count} bare wire upgraded to insulated to avoid a crossing.": "Çakışmayı önlemek için {count} çıplak tel izole tele yükseltildi.",
    "{count} bare wires upgraded to insulated to avoid crossings.": "Çakışmayı önlemek için {count} çıplak tel izole tele yükseltildi.",
    "BOM and Wires": "Malzeme Listesi ve Teller",
    "Inspect parts and wire cut lengths side by side, highlight items on the board, straighten bent wires, and copy or export CSV.": (
        "Parça listesini ve tel kesim uzunluklarını yan yana inceleyin, öğeleri kartta vurgulayın, kıvrımlı telleri düzleştirin ve CSV olarak kopyalayın veya dışa aktarın."
    ),
    "Filter parts or wires…": "Parça veya tel filtrele…",
    "Qty": "Adet",
    "References": "Referanslar",
    "Parts on Hand": "Elimdekiler",
    "Par&ts on Hand…": "El&imdeki Parçalar…",
    "Parts on hand": "Elimdeki parçalar",
    "New part…": "Yeni parça…",
    "On Hand": "Elinizde",
    "The parts you have, compared with what this design needs: what to buy.": (
        "Elinizdeki parçalar, bu tasarımın istedikleriyle karşılaştırılır: neyi almanız gerektiğini söyler."
    ),
    "Write down the parts you have once: every design is compared with them. Rows copied from a spreadsheet can be pasted here with Ctrl+V.": (
        "Elinizdeki parçaları bir kez yazın, her tasarım bunlarla karşılaştırılır. Excel'den kopyaladığınız satırları buraya Ctrl+V ile yapıştırabilirsiniz."
    ),
    "A value or a part number: 10k, 100nF, NE555. Beside a code such as 104, write that it is a capacitor.": (
        "Bir değer ya da parça numarası: 10k, 100nF, NE555. 104 gibi bir kodun yanına kondansatör yazın."
    ),
    "The package, as the Library calls it or as it is on the bag: TO-92, DIP-8. It may stay empty; you are then told to check it.": (
        "Kılıfın Kütüphane'deki ya da poşetin üstündeki adı: TO-92, DIP-8. Boş kalabilir; o zaman bakmanız gerektiği söylenir."
    ),
    "Take Out This Design's Parts": "Bu Tasarımın Parçalarını Düş",
    "When the board is built: what went into it leaves the list.": (
        "Kart bittiğinde: içine girenler listeden düşer."
    ),
    "Import…": "İçe Aktar…",
    "Import Parts on Hand": "Elimdeki Parçaları İçe Aktar",
    "Export Parts on Hand": "Elimdeki Parçaları Dışa Aktar",
    "Lists (*.csv *.tsv *.txt *.json);;All files (*)": "Listeler (*.csv *.tsv *.txt *.json);;Tüm dosyalar (*)",
    "Added {count} row. Ctrl+Z takes it back.": "{count} satır eklendi. Ctrl+Z geri alır.",
    "Added {count} rows. Ctrl+Z takes them back.": "{count} satır eklendi. Ctrl+Z geri alır.",
    "Took {count} part out of the list. Ctrl+Z puts it back.": (
        "{count} parça listeden düşüldü. Ctrl+Z geri koyar."
    ),
    "Took {count} parts out of the list. Ctrl+Z puts them back.": (
        "{count} parça listeden düşüldü. Ctrl+Z geri koyar."
    ),
    "How many there are is a whole number.": "Adet bir tam sayı olmalı.",
    "…and {count} more row": "…ve {count} satır daha",
    "…and {count} more rows": "…ve {count} satır daha",
    "none": "yok",
    "yes": "var",
    "yes, check": "var, bakın",
    "{count} missing": "{count} eksik",
    "{value} instead": "yerine {value}",
    "{count} part to buy": "{count} parça alınacak",
    "{count} parts to buy": "{count} parça alınacak",
    "{count} part to buy for all the boards": "{count} parça alınacak (bütün kartlar için)",
    "{count} parts to buy for all the boards": "{count} parça alınacak (bütün kartlar için)",
    "every board's parts are on hand": "bütün kartların parçaları elinizde",
    "every part is on hand": "bütün parçalar elinizde",
    "Copy What to Buy": "Alınacakları Kopyala",
    "What the design needs and your list does not have, as CSV.": (
        "Tasarımın istediği ve listenizde olmayanlar, CSV olarak."
    ),
    "Copied what to buy to the clipboard.": "Alınacaklar panoya kopyalandı.",
    "Copy BOM CSV": "BOM CSV Kopyala",
    "Export BOM CSV…": "BOM CSV Dışa Aktar…",
    "Bill of Materials": "Malzeme Listesi (BOM)",
    "Show bent wires only": "Yalnızca kıvrımlı telleri göster",
    "Click a row to highlight on the board; straighten bent wires for stiff wire.": (
        "Kartta vurgulamak için bir satıra tıklayın; sert tel için kıvrımlı telleri düzleştirin."
    ),
    "Type": "Tür",
    "From → To": "Başlangıç → Bitiş",
    "Cut (mm)": "Kesim (mm)",
    "Gauge (AWG)": "Kalınlık (AWG)",
    "Bends": "Kıvrım",
    "Straighten Selected": "Seçilileri Düzleştir",
    "Straighten All Bent": "Tüm Kıvrımlıları Düzleştir",
    "Copy Cut List CSV": "Kesim Listesi CSV Kopyala",
    "Export Cut List CSV…": "Kesim Listesi CSV Dışa Aktar…",
    "Wires and Cut List": "Teller ve Kesim Listesi",
    "Top jumper": "Üst jumper",
    "Insulated": "İzoleli",
    "Bare": "Çıplak",
    "Straight": "Düz",
    "1 bend (L)": "1 kıvrım (L)",
    "{count} (Zigzag)": "{count} (Zikzak)",
    "all straight": "tümü düz",
    "{count} different": "{count} çeşit",
    "{length} mm to cut": "{length} mm kesilecek",
    "{bent} bent ({zigzags} zigzag)": "{bent} kıvrımlı ({zigzags} zikzak)",
    "{bent} L-bend": "{bent} L-kıvrımı",
    "Copied BOM CSV to clipboard.": "BOM CSV panoya kopyalandı.",
    "Copied wire cut list CSV to clipboard.": "Tel kesim listesi CSV panoya kopyalandı.",
    "Export BOM CSV": "BOM CSV Dışa Aktar",
    "Export Wire Cut List CSV": "Tel Kesim Listesi CSV Dışa Aktar",
    "CSV file (*.csv)": "CSV dosyası (*.csv)",
    "Layout and Wiring": "Yerleşim ve Kablolama",
    "Auto-Place": "Otomatik Diz",
    "Auto-Wire": "Otomatik Kablola",
    "Align": "Hizala",
    "Align or evenly distribute the selected parts on the board.": "Seçili parçaları kartta hizalar veya eşit dağıtır.",
    "Short jumper hop": "Kısa atlama teli",
    "One insulated wire": "Tek izoleli tel",
    "Traces only": "Yalnızca lehim yolu",
    "Single L-bend": "Tek L-kıvrımı",
    "Along the grid": "Izgara boyunca",
    "Place unplaced parts or rearrange parts on the board (can be run repeatedly).": (
        "Yerleştirilmemiş parçaları karta koyar veya mevcut parçaları yeniden düzenler (tekrar tekrar çalıştırılabilir)."
    ),
    "Wire missing connections, or redo all wiring with the preferences below.": (
        "Eksik bağlantıları kablolar veya aşağıdaki tercihlerle tüm kablolamayı baştan yapar."
    ),
    "Style": "Tarz",
    "Which kind of connection Auto-wire prefers first.": (
        "Otomatik kablolamanın önce hangi bağlantı türünü tercih edeceği."
    ),
    "Crossings": "Kesişmeler",
    "What a solder trace does when it must cross another net.": (
        "Bir lehim yolunun başka bir net'i kesmesi gerektiğinde ne yapacağı."
    ),
    "Straight (0 bends), single L-bend (max 1 bend, no zigzags), or multi-bend grid.": (
        "Düz (0 kıvrım), tek L-kıvrımı (en fazla 1 kıvrım, zikzaksız) veya çok kıvrımlı ızgara."
    ),
    "Wire on both faces": "İki yüzde kablola",
    "Allow Auto-wire to route on the component side on double-sided boards.": (
        "Çift yüzlü kartlarda otomatik kablolamanın parça yüzünde de yol çekmesine izin verir."
    ),
    "BOM and Wires…": "Malzeme Listesi ve Teller…",
    "BOM and W&ires…": "Malzeme Listesi ve &Teller…",
    "Open the interactive Bill of Materials and Wire Cut List.": (
        "İnteraktif Malzeme Listesi ve Tel Kesim Listesi penceresini açar."
    ),
    "Settings…": "Ayarlar…",
    "Open all application preferences (Ctrl+,).": (
        "Tüm uygulama ayarlarını açar (Ctrl+,)."
    ),
    "Auto-place or rearrange parts on the board (can be run repeatedly).": (
        "Parçaları karta otomatik yerleştirir veya yeniden düzenler (tekrar tekrar çalıştırılabilir)."
    ),
    "Auto-wire missing connections, or redo all wiring with current preferences (can be run repeatedly).": (
        "Eksik bağlantıları kablolar veya geçerli tercihlerle tüm kablolamayı yeniden yapar (tekrar tekrar çalıştırılabilir)."
    ),
    # -- 0.31 features & UX -------------------------------------------------------------
    "Hist&ory…": "K&omut Geçmişi…",
    "History": "Geçmiş",
    "Open the undo/redo timeline and jump to any step.": "Geri alma/yineleme zaman çizelgesini açar ve istenen adıma atlar.",
    "Filter history…": "Geçmişi filtrele…",
    "Click any step to jump directly to that state.": "Doğrudan o duruma atlamak için bir adıma tıklayın.",
    "Step {current} of {total}": "Adım {current} / {total}",
    "Initial state": "Başlangıç durumu",
    "Import KiCad netlist or schematic": "KiCad netlist veya şeması içe aktar",
    "Import a KiCad netlist (.net) or schematic (.kicad_sch) directly.": "Bir KiCad netlist (.net) veya şema (.kicad_sch) dosyasını doğrudan içe aktarır.",
    "KiCad files (*.net *.kicad_sch);;KiCad netlists (*.net);;KiCad schematics (*.kicad_sch);;All files (*)": "KiCad dosyaları (*.net *.kicad_sch);;KiCad netlist dosyaları (*.net);;KiCad şemaları (*.kicad_sch);;Tüm dosyalar (*)",
    "Circuit Blocks": "Devre Blokları",
    "Circuit Blocks…": "Devre Blokları…",
    "In&sert Circuit Block…": "Devre Bl&oku Ekle…",
    "Save Selection as Circuit Bloc&k…": "Seçimi Devre Bloku Olarak Kayde&t…",
    "Save as Circuit Block": "Devre Bloku Olarak Kaydet",
    "Insert a reusable subcircuit (7805, relay driver, NE555, I2C pull-ups, or saved blocks).": "Yeniden kullanılabilir bir alt devre ekler (7805, röle sürücü, NE555, I2C pull-up veya kayıtlı bloklar).",
    "Insert a reusable subcircuit or saved block of parts and nets.": "Yeniden kullanılabilir bir alt devre veya kayıtlı parça/net bloku ekler.",
    "Save the selected parts and their shared nets as a reusable circuit block.": "Seçili parçaları ve ortak netlerini yeniden kullanılabilir bir devre bloku olarak kaydeder.",
    "Filter circuit blocks…": "Devre bloklarını filtrele…",
    "All categories": "Tüm kategoriler",
    "Power": "Güç",
    "Light": "Işık",
    "Motors": "Motorlar",
    "Guitar Pedals": "Gitar Pedalları",
    "Guitar Booster with True Bypass (J201 + 3PDT footswitch)": "Gerçek Bypass'lı Gitar Güçlendirici (J201 + 3PDT ayak anahtarı)",
    "One JFET makes a guitar up to twenty times louder and pushes an amplifier into overdrive. Turn RV1 until the transistor's D pin is at 4.5 V, once. The footswitch takes the whole circuit out of the way.": "Tek bir JFET gitarın sesini yirmi kata kadar yükseltir ve amfiyi zorlayıp distorsiyona iter. Transistörün D bacağı 4,5 V olana kadar RV1'i bir kez çevirin. Ayak anahtarı devrenin tamamını aradan çıkarır.",
    "Guitar Distortion with True Bypass (TL071 + two 1N4148)": "Gerçek Bypass'lı Gitar Distorsiyonu (TL071 + iki 1N4148)",
    "An op-amp makes the guitar up to two hundred times louder and two diodes cut the tops off: RV1 sets how hard, RV2 how loud. Red LEDs in the diodes' place sound more open and are louder.": "Bir op-amp gitarın sesini iki yüz kata kadar yükseltir, iki diyot tepelerini keser: RV1 ne kadar sert, RV2 ne kadar yüksek olduğunu belirler. Diyotların yerine kırmızı LED konursa sesi daha açık ve yüksek olur.",
    "Measurement": "Ölçüm",
    "Around the House": "Ev",
    "Display and Sound": "Ekran ve Ses",
    "Building Blocks": "Yapı Taşları",
    "Saved Blocks": "Kayıtlı Bloklar",
    "Delete Block": "Bloku Sil",
    "Insert Block": "Bloku Ekle",
    "Ready Circuits": "Hazır Devreler",
    "Start with This Circuit": "Bu Devreyle Başla",
    "Ready Circuit…": "Hazır Devre…",
    "Start from a circuit that is drawn already, such as a parking sensor or a door lock, with the controller you have.":
        "Park sensörü ya da kapı kilidi gibi çizilmiş bir devreyle, elinizdeki denetleyiciyle başlayın.",
    "Controller": "Denetleyici",
    "None, I will add it later": "Yok, sonra ekleyeceğim",
    "Adds the controller with the circuit and wires the two to each other, in one step.":
        "Denetleyiciyi devreyle birlikte ekler ve ikisini tek adımda birbirine bağlar.",
    "No circuit block matches this filter.": "Bu filtreyle eşleşen devre bloku yok.",
    "Block name": "Blok adı",
    "Description": "Açıklama",
    "e.g. 5V Relay Stage": "ör. 5V Röle Katı",
    "Short note about what this block does…": "Bu blokun ne yaptığını kısaca açıklayın…",
    "Saves {count} selected parts and their shared nets.": "Seçili {count} parça ve ortak netleri kaydedilir.",
    "Select one or more parts on the board or schematic first.": "Önce kartta veya şemada bir ya da daha fazla parça seçin.",
    "Saved circuit block “{name}”.": "“{name}” devre bloku kaydedildi.",
    "Ref": "Ref.",
    "Board Analyti&cs…": "Kart Anali&zi…",
    "Health score, hole utilization, conductor breakdown, and net resistance/loss estimate.": "Sağlık puanı, delik doluluğu, iletken dağılımı ve net direnç/kayıp tahmini.",
    "Design Summary": "Tasarım Özeti",
    "Healthy": "Sağlıklı",
    "Needs attention": "İnceleme gerekli",
    "Action needed": "Müdahale gerekli",
    "{placed} placed, {unplaced} unplaced": "{placed} yerleştirilmiş, {unplaced} bekleyen",
    "Design health": "Tasarım sağlığı",
    "Hole utilization": "Delik doluluğu",
    "{used} / {total} holes": "{used} / {total} delik",
    "Saved": "Kayıtlı",
    "Tags: {tags}": "Etiketler: {tags}",
    "errors": "hata",
    "warnings": "uyarı",
    "opens": "açık",
    "shorts": "kısa devre",
    "Max height: {h:.1f} / {limit:.1f} mm": "En yüksek parça: {h:.1f} / {limit:.1f} mm",
    "Max height: {h:.1f} mm": "En yüksek parça: {h:.1f} mm",
    "Solder {s:.1f} mm · Wire {w:.1f} mm · Max stack {st}": "Lehim {s:.1f} mm · Tel {w:.1f} mm · En fazla katman {st}",
    "Conductor breakdown": "İletken dağılımı",
    "Count": "Adet",
    "Total Length (mm)": "Toplam Uzunluk (mm)",
    "Net electrical estimate": "Netlerin elektriksel tahmini",
    "Current (A)": "Akım (A)",
    "R (mΩ)": "Direnç (mΩ)",
    "Drop (mV)": "Düşüm (mV)",
    "Loss (mW)": "Kayıp (mW)",
    "Min AWG": "En Kalın AWG",
    "Status": "Durum",
    "Over limit": "Sınır üstü",
    "OK": "Tamam",
    "Copy Markdown Summary": "Markdown Özeti Kopyala",
    "Copied design summary as Markdown.": "Tasarım özeti Markdown olarak kopyalandı.",
    "Wor&kspace Layout": "Çalışma Alanı Düz&eni",
    "&Single View (Tabbed)": "&Tek Görünüm (Sekmeli)",
    "All four views tabbed in the main area.": "Dört görünümün tamamı ana alanda sekmeli açılır.",
    "Schematic + &Board": "Şema + &Kart",
    "Place the schematic beside the board.": "Şemayı kartın yanına yerleştirir.",
    "Board + &3D View": "Kart + &3D Görünüm",
    "Place the 3D view beside the board.": "3D görünümü kartın yanına yerleştirir.",
    "Bench Mode (&Guide + 3D)": "Tezgâh Modu (&Rehber + 3D)",
    "Place the build guide beside the 3D view.": "Montaj rehberini 3D görünümün yanına yerleştirir.",
    "Net Spotli&ght": "Net &Odağı",
    "Dim every other net and part so the highlighted net stands out clearly.": "Vurgulanan netin öne çıkması için diğer tüm netleri ve parçaları soluklaştırır.",
    "X-Ray 3D Bodi&es": "&X-Ray 3D Gövdeler",
    "Make 3D component bodies translucent to inspect pads, leads, and wires beneath them.": "Altındaki ped, bacak ve telleri görmek için 3D parça gövdelerini yarı saydam yapar.",
    "Show &Height Limit Plane": "Yükseklik Sınırı &Düzlemini Göster",
    "Draw a translucent ceiling plane in 3D when a height limit is set.": "Yükseklik sınırı tanımlıysa 3D görünümde yarı saydam bir tavan düzlemi çizer.",
    "Iso": "İzometrik",
    "Three-quarter isometric 3D view.": "Üç çeyrek izometrik 3D görünüm.",
    "Straight overhead view of the component side.": "Parça yüzüne tam üstten bakış.",
    "Straight underside view of the solder side.": "Lehim yüzüne tam alttan bakış.",
    "Side": "Yan",
    "Low side view to inspect part heights and clearance.": "Parça yüksekliklerini ve boşluğu incelemek için alçak yan görünüm.",
    "Current zoom level. Click for presets or Fit.": "Geçerli yakınlaştırma düzeyi. Hazır oranlar veya Sığdır için tıklayın.",
    "Fit": "Sığdır",
    "Favorites": "Favoriler",
    "Recently Used": "Son Kullanılanlar",
    "Pin to Favorites": "Favorilere Sabitle",
    "Remove from Favorites": "Favorilerden Çıkar",
    "Show Pinout": "Pin Şemasını Göster",
    # -- quick fixes --------------------------------------------------------------------
    "Reinforce with Wire Spine": "Tel Omurgayla Güçlendir",
    "Convert to Insulated Wire": "İzoleli Tele Çevir",
    "Upgrade Wire Gauge": "Tel Kesitini Büyüt",
    "Fit Wire to Hole Size": "Teli Delik Çapına Uydur",
    "Rotate Terminal Outward": "Klemensi Dışa Çevir",
    "Delete Floating Copper": "Boşta Kalan Bakırı Sil",
    "Delete Single-Pin Net": "Tek Pinli Neti Sil",
    "Disconnect NC Pin": "NC Pinini Ayır",
    "Flip Polarity": "Kutubu Çevir",
    "Add a Resistor": "Araya Direnç Koy",
    "Switch It On": "Devreye Al",
    "Connect Its Power": "Beslemesini Bağla",
    "Swap SDA and SCL": "SDA ile SCL'yi Yer Değiştir",
    "{ref}'s SDA and SCL have no resistor up to its supply, so I2C may not work, or stop working on a longer wire: the pull-ups inside the controller are weak. It takes about 4.7k on each wire, whatever the number of chips.": "{ref} parçasının SDA ve SCL'sinden beslemesine giden bir direnç yok. Bu yüzden I2C çalışmayabilir ya da kablo uzayınca kesilebilir: kontrolcünün içindeki pull-up dirençleri zayıftır. Kaç çip olursa olsun, her hatta yaklaşık 4,7k gerekir.",
    "{ref}'s {line} has no resistor up to its supply, so I2C may not work, or stop working on a longer wire: the pull-ups inside the controller are weak. It takes about 4.7k on each wire, whatever the number of chips.": "{ref} parçasının {line} hattından beslemesine giden bir direnç yok. Bu yüzden I2C çalışmayabilir ya da kablo uzayınca kesilebilir: kontrolcünün içindeki pull-up dirençleri zayıftır. Kaç çip olursa olsun, her hatta yaklaşık 4,7k gerekir.",
    "Add Two Pull-up Resistors": "İki Yukarı Çekme Direnci Koy",
    "Add a Pull-up Resistor": "Yukarı Çekme Direnci Koy",
    "Connect It to a Free Pin": "Boş Bir Pine Bağla",
    "Put {part} in line with {pin}": "{pin} ile seri {part} koy",
    "Feed {net} from {part}": "{net} hattını {part} ile besle",
    "Power {part} from {net}": "{part} parçasını {net} ile besle",
    "Connect {part} to the I2C of {controller}": "{part} parçasını {controller} I2C hattına bağla",
    "Connect {part} to {target}": "{part} ile {target} bağlantısını kur",
    "Remove Unconnected Part": "Bağsız Parçayı Kaldır",
    # -- engine_text templates ----------------------------------------------------------
    "Disconnect NC pin": "NC pinini ayır",
    "Swap pins {pin_a} and {pin_b} on {ref}": "{ref} üzerinde {pin_a} ve {pin_b} pinlerini takas et",
    "Insert circuit block '{block}' ({count} part)": "'{block}' devre blokunu ekle ({count} parça)",
    "Insert circuit block '{block}' ({count} parts)": "'{block}' devre blokunu ekle ({count} parça)",
    "Reinforce {count} trace with wire spine": "{count} lehim yolunu tel omurgayla güçlendir",
    "Reinforce {count} traces with wire spine": "{count} lehim yolunu tel omurgayla güçlendir",
    "Convert {count} bare wire to insulated": "{count} çıplak teli izoleli yap",
    "Convert {count} bare wires to insulated": "{count} çıplak teli izoleli yap",
    "Resize {count} wire to fit hole": "{count} teli deliğe sığacak boyuta getir",
    "Resize {count} wires to fit hole": "{count} teli deliğe sığacak boyuta getir",
    "Upgrade gauge of {count} wire": "{count} telin kesitini büyüt",
    "Upgrade gauge of {count} wires": "{count} telin kesitini büyüt",
    "Delete {count} floating conductor": "{count} boşta kalan iletkeni sil",
    "Delete {count} floating conductors": "{count} boşta kalan iletkeni sil",
    # -- 0.31 polish --------------------------------------------------------------------
    "Front": "Ön",
    "Low front view to inspect part heights and clearance.": "Parça yüksekliklerini ve boşluğu incelemek için alçak ön görünüm.",
    "Set Value…": "Değer Gir…",
    "Show on Schematic": "Şemada Göster",
    "Current state": "Geçerli durum",
    "Click to undo 1 step": "1 adım geri almak için tıklayın",
    "Click to undo {count} steps": "{count} adım geri almak için tıklayın",
    "Click to redo 1 step": "1 adım yinelemek için tıklayın",
    "Click to redo {count} steps": "{count} adım yinelemek için tıklayın",
    "Set a net's current (A) in Properties to see resistance, voltage drop, and minimum AWG estimates.": "Direnç, gerilim düşümü ve en küçük AWG tahminlerini görmek için Özellikler bölümünden bir netin akım (A) değerini girin.",
    "Apply change to matching parts": "Değişikliği eşleşen parçalara uygula",
    "Assigned Package": "Atanan Kılıf",
    "Catalog": "Katalog",
    "Category": "Kategori",
    "Comma-separated tags (e.g. 5v, relay, driver)": "Virgülle ayrılmış etiketler (örn. 5v, röle, sürücü)",
    "Edit Block…": "Bloku Düzenle…",
    "Edit Circuit Block": "Devre Bloğunu Düzenle",
    "Filter parts…": "Parça filtrele…",
    "Guessed": "Tahmin",
    "Import Parts": "Parçaları İçe Aktar",
    "KiCad Symbol / Footprint": "KiCad Sembolü / Kılıfı",
    "Match": "Eşleşme",
    "No preview": "Önizleme yok",
    "Review KiCad Import — {name}": "KiCad İçe Aktarımı İncele — {name}",
    "Show guessed only": "Yalnızca tahmin edilenleri göster",
    "Tags": "Etiketler",
    "Updates metadata for this saved block ({count} parts).": "Bu kayıtlı bloğun bilgilerini günceller ({count} parça).",
    "{count} note about the import is shown after you confirm.": "Onayladıktan sonra {count} içe aktarma notu gösterilir.",
    "{count} notes about the import are shown after you confirm.": "Onayladıktan sonra {count} içe aktarma notu gösterilir.",
    "{total} parts to add · {catalog} catalog · {kicad} KiCad · {guessed} guessed": "Eklenecek {total} parça · {catalog} katalog · {kicad} KiCad · {guessed} tahmin",
    "Connections": "Bağlantılar",
    "Connects to": "Bağlandığı yer",
    "Filter steps…": "Adımları filtrele…",
    "Gold": "Altın",
    "Hole": "Delik",
    "Pin {pin} → {hole}  ·  {count} pins total": "Pin {pin} → {hole}  ·  toplam {count} pin",
    "Remaining": "Kalan",
    "Reset view": "Görünümü sıfırla",
    "Silver": "Gümüş",
    "Up next": "Sıradaki",
    "Wire: {net} · {start} → {end} · {length:.0f} mm": "Tel: {net} · {start} → {end} · {length:.0f} mm",
    "Wire: {start} → {end} · {length:.0f} mm": "Tel: {start} → {end} · {length:.0f} mm",
    "far face": "arka yüz",
    "strip {mm:g} mm": "{mm:g} mm soy",
    "7805 5V Linear Regulator": "7805 5V Lineer Regülatör",
    "Fixed +5V regulated supply with input/output bulk and 100nF bypass capacitors.": "Giriş ve çıkış kondansatörleri ile 100nF bypass kondansatörü olan sabit +5V regüleli besleme.",
    "LM317 Adjustable Regulator": "LM317 Ayarlı Regülatör",
    "An LM317 with a 240Ω resistor and a 2kΩ trimmer that sets what comes out: 1.25 V to about 10 V from 12 V in.": "240Ω direnç ve çıkışı ayarlayan 2kΩ trimpotla LM317: 12 V girişten 1,25 V ile yaklaşık 10 V arası.",
    "P-MOSFET Reverse-Polarity Protection": "P-MOSFET ile Ters Kutup Koruması",
    "Low-drop high-side reverse-polarity switch using an IRF9540N (drain=VIN, source=VPROT).": "IRF9540N ile artı hatta düşük kayıplı ters kutup koruması (drain=VIN, source=VPROT).",
    "NPN Relay Driver (BC547 + 1N4148)": "NPN Röle Sürücü (BC547 + 1N4148)",
    "Low-side NPN transistor driving an SPDT relay coil with base resistor and flyback diode.": "SPDT rölenin bobinini toprak tarafından süren NPN transistör; baz direnci ve ters diyotuyla.",
    "Logic N-MOSFET Low-Side Load Driver": "Lojik N-MOSFET Yük Sürücü (Toprak Tarafı)",
    "Logic-level IRLZ44N load switch with 100Ω gate resistor, 10kΩ pulldown, and 1N4007 flyback.": "Lojik seviyeli IRLZ44N yük anahtarı; 100Ω gate direnci, 10kΩ pull-down ve 1N4007 ters diyotla.",
    "NE555 Astable Oscillator": "NE555 Kararsız (Astable) Osilatör",
    "Classic 555 square-wave timer with timing resistors, 10uF timing cap, and 10nF control bypass.": "Klasik 555 kare dalga üreteci; zamanlama dirençleri, 10uF zamanlama ve 10nF kontrol kondansatörüyle.",
    "I2C Bus Pull-Up Resistors (4.7k)": "I2C Pull-Up Dirençleri (4.7k)",
    "Dual 4.7kΩ pull-up resistors for SDA and SCL to +3V3.": "SDA ve SCL'yi +3V3'e çeken iki 4.7kΩ pull-up direnci.",
    "RC Debounced Push Button": "RC ile Sıçraması Giderilmiş Buton",
    "6×6mm tactile button with 10kΩ pull-up, 1kΩ series resistor, and 100nF debounce capacitor.": "6×6mm tact buton; 10kΩ pull-up, 1kΩ seri direnç ve sıçramayı gideren 100nF kondansatörle.",
    "Rechargeable 5 V Supply (18650 + TP4056 + MT3608)": "Şarj Edilebilir 5 V Besleme (18650 + TP4056 + MT3608)",
    "One lithium cell with its charger, an on/off switch and a step-up module that makes 5 V. Charge it over the charger's own USB socket.": "Tek lityum pil, şarj modülü, açma kapama anahtarı ve 5 V üreten yükseltici modül. Şarj modülünün kendi USB soketinden şarj edilir.",
    "MCP1700 3.3 V Regulator": "MCP1700 3,3 V Regülatör",
    "3.3 V at up to 250 mA from 5 V or one lithium cell, with the 1uF capacitors its datasheet asks for.": "5 V'tan ya da tek lityum pilden 250 mA'e kadar 3,3 V; veri sayfasının istediği 1uF kondansatörlerle.",
    "Two DC Motors (DRV8833)": "İki DC Motor (DRV8833)",
    "DRV8833 board with two small motors, each turned either way and at its own speed, and the 100uF their supply wants beside it. The motors run from a lithium cell, not from the controller.":
        "DRV8833 kartı ve iki yöne de, her biri kendi hızında dönen iki küçük motor; beslemelerinin yanında istediği 100uF ile. Motorlar denetleyiciden değil, tek bir lityum pilden çalışır.",
    "Stepper Motor Driver (A4988)": "Adım Motoru Sürücü (A4988)",
    "A4988 board with the 100uF its motor supply needs beside it, SLEEP and RESET joined, and a pin header for the motor's four wires. Set its current limit before the motor is connected.":
        "A4988 kartı, motor beslemesinin yanında istediği 100uF, birleştirilmiş SLEEP ve RESET ve motorun dört kablosu için pin header. Motoru bağlamadan önce akım sınırını ayarlayın.",
    "Loudspeaker, 40 mm, on two wires":
        "Hoparlör, 40 mm, iki kabloyla",
    "A small loudspeaker off the board, for an amplifier or an MP3 player: a pin alone cannot drive it":
        "Kart dışında küçük bir hoparlör; bir yükselteç ya da MP3 çalar içindir, bir pin tek başına süremez",
    "Read the ohms and the watts on its back and write the ohms in the value. Never wire it between a pin and ground: 8 ohms take far more than a pin gives. An amplifier with two speaker outputs drives both, so neither wire goes to ground.":
        "Arkasındaki ohm ve watt değerini okuyun, ohm değerini parçanın değerine yazın. Bir pin ile toprak arasına asla bağlamayın: 8 ohm bir pinin verebileceğinden çok daha fazlasını çeker. İki hoparlör çıkışı olan bir yükselteç ikisini de sürer; bu yüzden kabloların hiçbiri toprağa gitmez.",
    "Thermometer with a Display (DHT22 + OLED)":
        "Ekranlı Termometre (DHT22 + OLED)",
    "DHT22 temperature and humidity sensor with its 4.7k pull-up, and a 128x64 OLED display to show what it reads. A controller asks the sensor and writes to the display over I2C.":
        "4.7k pull-up direnciyle DHT22 sıcaklık ve nem sensörü ve okuduğunu gösteren 128x64 OLED ekran. Denetleyici sensöre sorar ve ekrana I2C üzerinden yazar.",
    "Plant Watering (soil sensor + pump)":
        "Bitki Sulama (toprak nem sensörü + pompa)",
    "A soil moisture sensor, and a small pump switched by an IRLZ44N, so that a controller can water a plant when its soil is dry. The pump runs from a lithium cell, not from the controller.":
        "Toprak nem sensörü ve IRLZ44N ile açılan küçük bir pompa: toprak kuruyunca denetleyici bitkiyi sulayabilir. Pompa denetleyiciden değil, lityum pilden beslenir.",
    "Eight LEDs on Three Pins (74HC595)":
        "Üç Pinle Sekiz LED (74HC595)",
    "A 74HC595 shift register with an LED on each of its eight outputs: a controller switches all eight with three of its pins.":
        "Sekiz çıkışının her birinde bir LED olan bir 74HC595 kaydırmalı yazmaç: denetleyici sekizini de üç piniyle açıp kapatır.",
    "Four-Digit Display on Three Pins (MAX7219)":
        "Üç Pinle Dört Haneli Gösterge (MAX7219)",
    "A MAX7219 lights a four-digit 7-segment display by itself: a controller tells it the digits over three of its pins, and one resistor sets how bright they are.":
        "MAX7219 dört haneli 7 segmentli göstergeyi kendi başına yakar: denetleyici rakamları ona üç piniyle söyler, tek bir direnç de parlaklığı belirler.",
    "Temperature Logger (DHT22 + clock + SD card)":
        "Sıcaklık Kaydedici (DHT22 + saat + SD kart)",
    "DHT22 temperature and humidity sensor, a DS3231 clock that keeps the time without power, and a micro SD card for a controller to write each reading to, with the time it was taken.":
        "DHT22 sıcaklık ve nem sensörü, enerjisi kesilse de saati tutan DS3231 ve denetleyicinin her ölçümü saatiyle birlikte yazacağı micro SD kart.",
    "Motion-Switched Lamp (PIR + relay)":
        "Harekete Duyarlı Lamba (PIR + röle)",
    "An HC-SR501 motion sensor and a relay module, so that a controller can switch a lamp on when somebody comes in. The lamp goes on the relay's own screw terminal, away from the board.":
        "HC-SR501 hareket sensörü ve bir röle modülü: denetleyici, biri içeri girince lambayı yakabilir. Lamba kartın dışında, rölenin kendi klemensine bağlanır.",
    "Door Lock with a Keypad (keypad + LCD + relay)":
        "Tuş Takımlı Kapı Kilidi (tuş takımı + LCD + röle)",
    "A 4x4 keypad to type a code on, a two-line display that says what to do, and a relay module that a controller opens an electric door lock with.":
        "Şifre girmek için 4x4 tuş takımı, ne yapılacağını yazan iki satırlık ekran ve denetleyicinin elektrikli kapı kilidini açtığı bir röle modülü.",
    "Gate Opened by a Card (RFID + servo)":
        "Kartla Açılan Kapı (RFID + servo)",
    "An RC522 reader for cards and key fobs, a hobby servo that lifts a gate or slides a bolt, and a capacitor for the moment the servo starts.":
        "Kartlar ve anahtarlıklar için RC522 okuyucu, bariyeri kaldıran ya da sürgüyü çeken bir servo ve servonun kalkış anı için bir kondansatör.",
    "Parking Sensor (HC-SR04 + buzzer + three LEDs)":
        "Park Sensörü (HC-SR04 + buzzer + üç LED)",
    "An HC-SR04 that measures how near something is, a green, a yellow and a red LED for how much room is left, and a 5 V buzzer switched by a BC547.":
        "Bir şeyin ne kadar yakın olduğunu ölçen HC-SR04, ne kadar yer kaldığını gösteren yeşil, sarı ve kırmızı LED, bir de BC547 ile sürülen 5 V buzzer.",
    "Lamp on a Button (button + relay)":
        "Butonlu Lamba (buton + röle)",
    "A push button and a relay module: a controller switches the lamp on at one press and off at the next. The lamp goes on the relay's own screw terminal, away from the board.":
        "Bir buton ve bir röle modülü: denetleyici bir basışta lambayı açar, sonrakinde kapatır. Lamba, karttan uzakta, rölenin kendi vidalı klemensine bağlanır.",
    "Servo on a Knob (potentiometer + servo)":
        "Düğmeyle Dönen Servo (potansiyometre + servo)",
    "A potentiometer and a hobby servo that turns as far as the knob is turned, with a capacitor for the moment the servo starts.":
        "Bir potansiyometre ve düğme ne kadar çevrilirse o kadar dönen bir hobi servosu; servonun kalkış anı için bir de kondansatör.",
    "Four Relays Switched from a Phone (HC-05)":
        "Telefondan Çalışan Dört Röle (HC-05)",
    "An HC-05 Bluetooth module and a board of four relays: a 1, 2, 3 or 4 sent from an Android phone switches that relay over, and a 0 switches them all off. An iPhone cannot connect to an HC-05. What they switch goes on the relays' own screw terminals, away from the board.":
        "HC-05 Bluetooth modülü ve dört röleli bir kart: Android telefondan gönderilen 1, 2, 3 veya 4 o röleyi açıp kapatır, 0 hepsini kapatır. iPhone, HC-05'e bağlanamaz. Rölelerin anahtarladığı şeyler karttan uzakta, rölelerin kendi vidalı klemenslerine bağlanır.",
    "Switch the relays from the phone":
        "Röleleri Telefondan Aç Kapat",
    "Send 1 from the phone connected to {air}: the first relay of {relays} goes on, and off at the next 1. Each of the others has its own number, and a 0 switches them all off.":
        "{air} modülüne bağlı telefondan 1 gönderin: {relays} kartının ilk rölesi çalışır, bir sonraki 1'de kapanır. Ötekilerin de kendi numarası vardır; 0 hepsini kapatır.",
    "Relay {n}":
        "Röle {n}",
    "All Off":
        "Hepsini Kapat",
    "Robot Arm (4 servos + 4 knobs)":
        "Robot Kol (4 servo + 4 düğme)",
    "Four hobby servos that each turn as far as their own knob, for the joints of a small arm. The servos take more than a USB socket gives, so everything runs from one 5 V supply of 3 A.":
        "Küçük bir kolun eklemleri için, her biri kendi düğmesi kadar dönen dört hobi servosu. Servolar bir USB yuvasının verdiğinden fazlasını çeker; bu yüzden her şey tek bir 5 V 3 A beslemeyle çalışır.",
    "Running Lights (six LEDs + button)":
        "Yürüyen Işık (altı LED + buton)",
    "Six LEDs in a row, each with its own resistor and its own pin of a controller, that light one after another, and a button that has them all on.":
        "Sırayla yanan altı LED, her birinin kendi direnci ve denetleyicide kendi pini var; bir de hepsini birden yakan buton.",
    "Traffic Light (three LEDs + button)":
        "Trafik Işığı (üç LED + buton)",
    "A red, a yellow and a green LED, each with its own resistor and its own pin of a controller, and a button for whoever wants to cross.":
        "Kırmızı, sarı ve yeşil LED, her birinin kendi direnci ve denetleyicide kendi pini var; bir de karşıya geçmek isteyen için buton.",
    "{ref} is wired but for what switches it: join {lead} to a pin of {chip}.":
        "{ref} parçasını açıp kapatacak bağlantı eksik: {lead}, {chip} üzerindeki bir pine bağlanmalı.",
    "{ref} is wired but for what reads it: join {lead} to a pin of {chip}.":
        "{ref} parçasını okuyacak bağlantı eksik: {lead}, {chip} üzerindeki bir pine bağlanmalı.",
    "{net} reaches only {ref} pin {pin_no}, so nothing reads {part} yet. Wire a controller's pin or a connector to it.":
        "{net} neti yalnızca {ref} parçasının {pin_no}. pinine ulaşıyor, yani {part} parçasını henüz okuyan bir şey yok. Bir denetleyicinin pinini ya da bir konnektörü bağlayın.",
    "Distance Alarm (HC-SR04 + buzzer)":
        "Mesafe Alarmı (HC-SR04 + buzzer)",
    "HC-SR04 ultrasonic distance sensor and a 5 V buzzer switched by a BC547, so that a controller can sound it when something comes near. The buzzer's own current never goes through a pin.":
        "HC-SR04 ultrasonik mesafe sensörü ve BC547 ile açılan 5 V buzzer: bir şey yaklaşınca denetleyici öttürebilir. Buzzer'ın akımı hiçbir pinden geçmez.",
    "MP3 Player (DFPlayer + speaker)":
        "MP3 Çalar (DFPlayer + hoparlör)",
    "DFPlayer Mini with a loudspeaker across its two speaker pins. It plays the MP3 files of a micro SD card when a controller tells it to over its RX and TX.":
        "İki hoparlör pini arasında bir hoparlör olan DFPlayer Mini. Denetleyici RX ve TX üzerinden söylediğinde micro SD karttaki MP3 dosyalarını çalar.",
    "Night Light (LDR + BC547)": "Gece Lambası (LDR + BC547)",
    "An LED that comes on by itself in the dark: a light sensor holds the transistor off while there is light. No program needed.": "Karanlıkta kendiliğinden yanan LED: ışık varken ışık sensörü transistörü kapalı tutar. Program gerekmez.",
    "Light Sensor Divider (LDR + 10k)": "Işık Sensörü Bölücüsü (LDR + 10k)",
    "A photoresistor and 10kΩ between +5V and GND: the voltage between them rises with the light, for an analog pin.": "+5V ile GND arasında foto direnç ve 10kΩ: aralarındaki gerilim ışıkla yükselir, analog bir pine bağlanır.",
    "LED Power Indicator (5mm + 330Ω)": "LED Güç Göstergesi (5mm + 330Ω)",
    "5mm LED with 330Ω current-limiting resistor between +5V and GND.": "+5V ile GND arasında 330Ω akım sınırlama dirençli 5mm LED.",
    "relay {ref} via {path}": "röle {ref}, {path} üzerinden",
    "relay {ref}": "röle {ref}",
    "LED {ref} via {path}": "LED {ref}, {path} üzerinden",
    "button {ref} to GND": "buton {ref}, GND'ye",
    "button {ref}": "buton {ref}",
    "potentiometer {ref}": "potansiyometre {ref}",
    "header {ref}": "konnektör {ref}",
    "{what}, needs its own pull-up resistor (none inside this pin)": "{what}, kendi pull-up direncini ister (bu pinin içinde yok)",
    "Firm&ware and Pin Map…": "Donanım &Yazılımı ve Pin Haritası…",
    "Firmware and Pin Map…": "Donanım Yazılımı ve Pin Haritası…",
    "Firmware and Pin Map": "Donanım Yazılımı ve Pin Haritası",
    "Generate pin headers (pins.h), an Arduino hardware smoke test (.ino), and a MicroPython pin module from the board's netlist.": "Kartın netlistinden pin başlığı (pins.h), Arduino donanım test kodu (.ino) ve MicroPython pin modülü üretin.",
    "No microcontroller was detected on this board. Add an Arduino Nano, ESP32, ESP8266, Raspberry Pi Pico, ATmega328P, or ATtiny85 to generate pin headers and a hardware smoke test.": "Bu kartta mikrodenetleyici algılanmadı. Pin başlığı ve donanım test kodu üretmek için bir Arduino Nano, ESP32, ESP8266, Raspberry Pi Pico, ATmega328P veya ATtiny85 ekleyin.",
    "MCU Pin": "MCU Pini",
    "Code": "Kod Pini",
    "Constant": "Sabit",
    "Connected": "Bağlı Parça",
    "Pin Map": "Pin Haritası",
    "Circuit's Program (.ino)": "Devrenin Programı (.ino)",
    "Smoke Test (.ino)": "Test Kodu (.ino)",
    "Copy": "Kopyala",
    "Save File…": "Dosyayı Kaydet…",
    "Save and Open in IDE…": "Kaydet ve IDE'de Aç…",
    "Save the sketch you are looking at, or the smoke test, inside a matching folder and open it with your system IDE.": "Baktığınız taslağı, yoksa test taslağını eşleşen klasöre kaydedin ve varsayılan IDE ile açın.",
    "USB programming built-in — connect via USB and upload directly.": "Dahili USB programlama var — USB ile bağlayıp doğrudan yükleyebilirsiniz.",
    "Programming header detected ({refs}) — ready for USB-serial / FTDI upload.": "Programlama başlığı algılandı ({refs}) — USB-seri / FTDI ile yüklemeye hazır.",
    "ICSP / SPI programming header detected ({refs}) — ready for ISP programmer.": "ICSP / SPI programlama başlığı algılandı ({refs}) — ISP programlayıcı ile yüklemeye hazır.",
    "No programming header detected for {ref}. Consider a DIP socket or adding a 2×3 ICSP / FTDI header before soldering.": "{ref} için programlama başlığı algılanmadı. Lehimlemeden önce DIP soket veya 2×3 ICSP / FTDI başlığı eklemeyi düşünün.",
    "Copied {name} to clipboard.": "{name} panoya kopyalandı.",
    "Saved {name}.": "{name} kaydedildi.",
    "Choose Folder for Arduino Sketch": "Arduino Taslağı İçin Klasör Seç",
    "Saved Arduino sketch to {path}.": "Arduino taslağı {path} konumuna kaydedildi.",
    "Split 2D + 3D": "2D + 3D Bölünmüş",
    "Show the 2D board and 3D view side by side.": "2D kartı ve 3D görünümü yan yana gösterir.",
    "Quick presets": "Hızlı önayarlar",
    "Live 2D Preview": "Canlı 2D Önizleme",

    # -- the simulation's window (ui/simpanel.py) --
    "there is no model for this part": "bu parçanın modeli yok",
    "its footprint is not known": "kılıfı bilinmiyor",
    "its value cannot be read": "değeri okunamıyor",
    "nothing says which pin is which": "hangi pinin ne olduğu belli değil",
    "a crystal only matters to the chip it clocks": "kristal yalnızca saatini verdiği çip için önemlidir",
    "it runs a program or a protocol, so set its pins by hand": "bir program ya da protokol çalıştırır; pinlerini elle ayarlayın",
    "what plugs in here is not simulated, so set its pins by hand": "buraya takılan şey simüle edilmiyor; pinlerini elle ayarlayın",
    "it is not on the board yet": "henüz kartta değil",
    "its light is infrared, which nobody sees": "ışığı kızılötesi, gözle görülmez",
    "no colour in its value, so it is taken as red": "değerinde renk yazmıyor, kırmızı sayıldı",
    "not a type the simulation knows, so it is taken as an ordinary silicon diode": "simülasyonun tanıdığı bir tip değil, sıradan bir silisyum diyot sayıldı",
    "not a type the simulation knows, so typical figures stand in for it": "simülasyonun tanıdığı bir tip değil, tipik değerler kullanıldı",
    "starts from zero; a real one may wake up in any state": "sıfırdan başlar; gerçeği herhangi bir durumda açılabilir",
    "its resistance follows the light you set": "direnci ayarladığınız ışığa göre değişir",
    "{ref} is too faint to read: its contrast pin has {volts:.1f} V on it, and wants less than {limit:.1f} V":
        "{ref} okunamayacak kadar soluk: kontrast pininde {volts:.1f} V var, {limit:.1f} V'tan az olmalı",
    "{ref} gets {volts:.1f} V and is too faint to read under about {limit:.1f} V":
        "{ref} {volts:.1f} V alıyor; yaklaşık {limit:.1f} V'un altında okunamayacak kadar soluk kalır",
    "the program's bytes reach it whole, so its SDA and SCL do not move on the scope":
        "programın baytları ona bütün olarak ulaşır, bu yüzden SDA ve SCL osiloskopta kıpırdamaz",
    "{ref}'s program calls I2C address 0x{address:02X} and nobody answers: {pin} is at 0x{limit:02X}":
        "{ref} programı 0x{address:02X} I2C adresini çağırıyor ve yanıt veren yok: {pin} 0x{limit:02X} adresinde",
    "{ref}'s SDA and SCL are the wrong way round: swap the two wires":
        "{ref} parçasının SDA ve SCL uçları ters: iki teli yer değiştirin",
    "its output is high for as long as you say something moves; a real one holds it for seconds or minutes, as its trimmer is set":
        "siz bir şey hareket ediyor dediğiniz sürece çıkışı yüksektir; gerçeği trimpotuna göre saniyelerce ya da dakikalarca yüksek tutar",
    "its output is high while you touch it, as it comes: its solder jumpers can make it stay or turn it round":
        "siz dokunurken çıkışı yüksektir, geldiği hâliyle böyledir; üzerindeki lehim köprüleriyle kalıcı ya da ters çalışacak hâle getirilebilir",
    "it gives more the wetter you make it, up to about 0.7 V under its supply in water":
        "siz ıslattıkça daha çok verir; suyun içinde beslemesinin yaklaşık 0,7 V altına kadar çıkar",
    "it gives the voltage of the field you set":
        "ayarladığınız manyetik alanın gerilimini verir",
    "the current it measures is the one you set: what runs through its screw terminals is not on this board":
        "ölçtüğü akım sizin ayarladığınızdır: vidalı klemenslerinden geçen akım bu kartta değildir",
    "its output only pulls low, while a magnet is near":
        "çıkışı yalnızca aşağı çeker, o da mıknatıs yakındayken",
    "it gives the voltage of the light you set: half is about 100 lux, all of it the sun":
        "ayarladığınız ışığın gerilimini verir: yarısı yaklaşık 100 lüks, tamamı güneş ışığıdır",
    "it sees as much of its own light as you set: little off black, much off white close by":
        "kendi ışığının ne kadarını gördüğünü siz ayarlarsınız: siyahtan az, yakındaki beyazdan çok döner",
    "it pulls in when its input is LOW, as most do; what its screw terminals switch is not on this board":
        "çoğu gibi, girişi LOW olunca çeker; vidalı klemenslerinin açıp kapattığı şey bu kartta değildir",
    "each of its two knobs is set by itself":
        "iki ekseninin her biri ayrı ayarlanır",
    "nobody says which sensor it is, so its output is what you set, as a share of its supply":
        "hangi sensör olduğu belirtilmemiş; bu yüzden çıkışı, beslemesinin payı olarak sizin ayarladığınızdır",
    "nobody says which sensor it is, so A0 is what you set, as a share of its supply, and D0 goes high past half of it":
        "hangi sensör olduğu belirtilmemiş; bu yüzden A0, beslemesinin payı olarak sizin ayarladığınızdır ve yarısını geçince D0 yükselir",
    "Touch":
        "Dokun",
    "Something moves":
        "Bir şey hareket ediyor",
    "Magnet beside it":
        "Yanında mıknatıs var",
    "Magnetic field":
        "Manyetik alan",
    "How strong the magnet beside it is, and which pole.":
        "Yanındaki mıknatısın ne kadar güçlü olduğu ve hangi kutbu.",
    "Moisture":
        "Nem",
    "How wet the soil is.":
        "Toprağın ne kadar ıslak olduğu.",
    "Measured current":
        "Ölçülen akım",
    "The current through its screw terminals.":
        "Vidalı klemenslerinden geçen akım.",
    "Light it gets back":
        "Geri aldığı ışık",
    "How much of its own light comes back to it.":
        "Kendi ışığının ne kadarının geri döndüğü.",
    "What it gives":
        "Verdiği değer",
    "Its output, as a share of its supply.":
        "Çıkışı, beslemesinin payı olarak.",
    "Its stick":
        "Çubuğu",
    "{name}, found beside the board":
        "{name}, kartın yanında bulundu",
    "How far the stick is pushed: in the middle it is let go.":
        "Kolun ne kadar itildiği: ortadayken bırakılmış demektir.",
    "Saved, with its program beside it: {names}":
        "Kaydedildi; programı da yanına kondu: {names}",
    "it answers as often as it is asked, with what you set; a real DHT11 wants a second between two readings and a DHT22 two":
        "ne kadar sık sorulursa sorulsun ayarladığınız değerle yanıt verir; gerçek bir DHT11 iki okuma arasında bir, DHT22 iki saniye ister",
    "it measures the temperature you set, and says 85 degrees until it has been asked to measure, as a real one does":
        "ayarladığınız sıcaklığı ölçer; gerçeği gibi, ölçmesi istenene kadar 85 derece der",
    "its supply pin is on ground, so it lives off its data wire, which is not simulated: give it its supply":
        "besleme ucu toprakta, yani veri telinden besleniyor; bu simüle edilmiyor: beslemesini bağlayın",
    "{ref}'s data pin is held up by nothing, so nobody hears it: join it to its supply through about 4.7k":
        "{ref} parçasının veri ucunu yukarıda tutan bir şey yok, bu yüzden duyulmuyor: yaklaşık 4,7k ile beslemesine bağlayın",
    "Humidity":
        "Nem oranı",
    "How damp the air is.":
        "Havanın ne kadar nemli olduğu.",
    "its contacts do not bounce here; a real one's do, so a program that counts every edge counts too many":
        "kontakları burada sıçramaz; gerçeğinde sıçrar, bu yüzden her kenarı sayan bir program fazla sayar",
    "its SW pin has no pull-up here, as on many of these boards: use INPUT_PULLUP":
        "SW ucunun burada yukarı çekme direnci yok, bu kartların birçoğunda da yoktur: INPUT_PULLUP kullanın",
    "taken as LEDs with no resistors: some of these boards have them already, and theirs glow dimmer":
        "dirençsiz LED'ler olarak alındı: bu kartların bazılarında direnç zaten vardır, onlar daha sönük yanar",
    "Its shaft":
        "Mili",
    "How many clicks it is turned: the arrow keys turn it one at a time.":
        "Kaç tık çevrildiği: ok tuşları birer tık çevirir.",
    "its colon is the point of its second digit, as most clock displays have it":
        "iki noktası, saat ekranlarının çoğunda olduğu gibi ikinci hanesinin noktasıdır",
    "its first row is drawn on top with the highest bit on the left; some modules are mounted turned":
        "ilk satırı üstte, en yüksek biti solda çizilir; bazı modüllerde matris dönük takılıdır",
    "{ref}'s wires move and it understands nothing: look whether CLK and DIO are the wrong way round":
        "{ref} parçasının telleri hareket ediyor ama hiçbir şey anlamıyor: CLK ile DIO yer değiştirmiş olabilir, bakın",
    "{ref}'s wires move and it understands nothing: look whether DIN, CS and CLK are each on the pin the program uses":
        "{ref} parçasının telleri hareket ediyor ama hiçbir şey anlamıyor: DIN, CS ve CLK programın kullandığı uçlarda mı, bakın",
    "its colours reach it whole, so its DIN does not move on the scope":
        "renkleri ona bütün olarak ulaşır, bu yüzden DIN ucu osiloskopta hareket etmez",
    "{ref}'s USB socket gives {amps:.0f} mA, and a computer's port is only sure of {limit:.0f} mA: feed what takes the most from a supply of its own":
        "{ref} USB girişinden {amps:.0f} mA geçiyor; bir bilgisayar portunun vermesi kesin olan yalnızca {limit:.0f} mA'dir: en çok akım çekeni kendi beslemesinden besleyin",
    "it stands still however you tip it: its gyroscope reads nought":
        "nasıl eğerseniz eğin hareketsiz durur: jiroskopu sıfır okur",
    "it starts stopped at 1 January 2000, as a new one does, and goes once a program sets it":
        "yenisi gibi 1 Ocak 2000'de durmuş olarak başlar, bir program ayarlayınca işler",
    "it has no crystal on X1 and X2, so its time stands still":
        "X1 ve X2 uçlarında kristal yok, bu yüzden saati işlemez",
    "it starts empty, every byte 255, and keeps what is written until the run is started anew":
        "boş başlar, her baytı 255'tir; yazılanı simülasyon yeniden başlatılana kadar saklar",
    "it is wired for SPI here, and only its I2C is simulated":
        "burada SPI için bağlanmış, yalnızca I2C bağlantısı simüle ediliyor",
    "Air pressure":
        "Hava basıncı",
    "The pressure of the air: 1013 hPa at the sea.":
        "Havanın basıncı: deniz seviyesinde 1013 hPa.",
    "Tipped over":
        "Eğimi",
    "How far it is tipped over: in the middle it lies flat.":
        "Ne kadar eğildiği: ortada düz durur.",
    "{ref} and {pin} both answer at I2C address 0x{address:02X}, so a program hears neither right: change the address of one, or leave one out":
        "{ref} ve {pin} aynı I2C adresinde, 0x{address:02X}, yanıt veriyor; program ikisini de doğru duyamaz: birinin adresini değiştirin ya da birini çıkarın",
    "it goes from the first moment, from 1 January 2000, and says that it has lost its power until a program sets it":
        "ilk andan itibaren, 1 Ocak 2000'den başlayarak işler ve bir program ayarlayana kadar gücünün kesildiğini bildirir",
    "its interrupt pin does nothing here: a program has to ask it":
        "kesme ucu burada bir şey yapmaz: programın ona kendisi sorması gerekir",
    "the keys are the little 21-key remote of the Arduino kits, which speaks NEC":
        "tuşlar, Arduino setlerindeki 21 tuşlu küçük kumandanındır; NEC kodu gönderir",
    "one JFET differs several times over from the next of its type: a middling one stands in here, and yours may want another resistor, or a trimmer, to do the same":
        "aynı tip iki JFET birbirinden birkaç kat farklı olabilir: burada ortalama biri var, sizinki aynı sonucu vermek için başka bir direnç ya da bir trimpot isteyebilir",
    "its value says an audio taper: at half a turn its wiper is only 15% of the way along":
        "değeri logaritmik (audio) olduğunu söylüyor: yarım turda orta ucu yolun yalnızca %15'inde",
    "its value says a reverse audio taper: at half a turn its wiper is already 85% of the way along":
        "değeri ters logaritmik olduğunu söylüyor: yarım turda orta ucu yolun %85'ine gelmiş olur",
    "Nothing plugged in": "Takılı bir şey yok",
    "A guitar's note": "Bir gitar notası",
    "Play a guitar's note into the input jack, under Pins you set, and click a hole to see what the board makes of it.": "Elle ayarlanan pinler bölümünden giriş jakına bir gitar notası verin, kartın onu neye çevirdiğini görmek için bir deliğe tıklayın.",
    "its value does not say how many ohms it has: 10 kΩ is assumed":
        "değeri kaç ohm olduğunu söylemiyor: 10 kΩ varsayıldı",
    "Move a slider under Controls and watch the board answer.": "Kumandalar'daki bir sürgüyü oynatın, kartın karşılığını izleyin.",
    "Press {ref} on the board, or under Controls, and watch the board answer.": "Kartın üzerinde ya da Kumandalar'da {ref} parçasına basın, kartın karşılığını izleyin.",
    "{ref} is sent bytes and stays switched off: look whether its clock, data, D/C and CS are each on the pin the program uses": "{ref} parçasına baytlar geliyor ama kapalı duruyor: saat, veri, D/C ve CS uçlarının her birinin programın kullandığı pinde olduğuna bakın",
    "{ref}'s picture is there and nobody sees it: its backlight pin is not high": "{ref} ekranında görüntü var ama kimse göremiyor: arka ışık pini yüksek değil",
    "its bytes reach it whole, so its wires do not move on the scope. It is made for 3.3 V: a 5 V board wants a resistor in each of its five wires, or a level shifter. Some are lit by a LIGHT pin that is high and some by a low one, so here either does": "baytlar ona bütün olarak ulaşır, bu yüzden telleri osiloskopta kıpırdamaz. 3,3 V için yapılmıştır: 5 V'luk bir kartla beş telinin her birine bir direnç ya da bir seviye dönüştürücü ister. Kimisi LIGHT pini yüksekken, kimisi alçakken yanar; burada ikisi de yakar",
    "its bytes reach it whole, so its wires do not move on the scope. Some of these want red and blue the other way round, which the program sets": "baytlar ona bütün olarak ulaşır, bu yüzden telleri osiloskopta kıpırdamaz. Kimi modül kırmızıyla maviyi ters ister, bunu program ayarlar",
    "Power It from": "Şuradan Besle",
    "Power It from {supply}": "{supply} ile Besle",
    "Connect Its Ground to {net}": "Toprağını {net} Netine Bağla",
    "Take this supply off while the board's own USB cable is in: two supplies on one pin can harm the board.": "Kartın kendi USB kablosu takılıyken bu beslemeyi ayırın: aynı bacakta iki besleme karta zarar verebilir.",
    "Turn the converter's screw until a meter reads 5 V at its output, and only then connect the board. Take this supply off while the board's own USB cable is in.": "Dönüştürücünün vidasını, çıkışında ölçü aleti 5 V gösterene kadar çevirin; kartı ancak ondan sonra bağlayın. Kartın kendi USB kablosu takılıyken bu beslemeyi ayırın.",
    "Bring the Power In": "Beslemeyi Getir",
    "Bring the power in with {ref}": "{ref} ile besleme getir",
    "Wires its supply and its ground in one step.": "Beslemesini ve toprağını tek adımda bağlar.",
    "{ref}'s low side gets {volts:.1f} V and its high side only {limit:.1f} V: its two supplies are the wrong way round": "{ref} parçasının düşük tarafına {volts:.1f} V, yüksek tarafına yalnızca {limit:.1f} V geliyor: iki beslemesi yer değiştirmiş",
    "{ref} only raises a voltage: {volts:.1f} V goes in, so {limit:.1f} V cannot come out": "{ref} gerilimi yalnızca yükseltir: {volts:.1f} V girdiği için {limit:.1f} V çıkamaz",
    "the slider sets its output here. A real one gives whatever its trimmer was left at, so set it with a meter before you join anything to it": "çıkışını burada kaydırıcı ayarlar. Gerçeği, trimpotu nerede kaldıysa onu verir; bu yüzden bir şey bağlamadan önce ölçü aletiyle ayarlayın",
    "the degrees are those of a motor with 200 steps to a turn, and its current is taken as set to 1 A on an A4988 and 1.5 A on a DRV8825": "dereceler, bir turu 200 adım olan bir motora göredir; akımı A4988'de 1 A'e, DRV8825'te 1,5 A'e ayarlı sayılır",
    "{ref} is sent steps while it is switched off: its RESET and SLEEP have to be high and its ENABLE low": "{ref} parçasına kapalıyken adım gönderiliyor: RESET ve SLEEP yüksek, ENABLE alçak olmalı",
    "{ref} gets {volts:.1f} V for its motor and needs at least {limit:.1f} V": "{ref} motoru için {volts:.1f} V alıyor, en az {limit:.1f} V gerekli",
    "its motor is on its screw terminal, which has no pins here, so its state says which way it would turn": "motoru, burada pini olmayan vidalı klemensine bağlanır; bu yüzden durumu motorun ne yöne döneceğini söyler",
    "it weighs what you set, on a 5 kg load cell that gives 1 mV for each volt of its supply. A program has to scale the number it reads, as with a real one": "sizin ayarladığınız ağırlığı, beslemesinin her voltu için 1 mV veren 5 kg'lık bir yük hücresiyle tartar. Gerçeğinde olduğu gibi, program okuduğu sayıyı ölçeklemelidir",
    "it hears a steady hum, as loud as you set": "sizin ayarladığınız yükseklikte, sabit bir uğultu duyar",
    "forwards": "ileri dönüyor",
    "backwards": "geri dönüyor",
    "braking": "frenliyor",
    "Weight on it": "Üzerindeki ağırlık",
    "What lies on its load cell.": "Yük hücresinin üzerinde duran ağırlık.",
    "Loudness": "Ses yüksekliği",
    "How loud it is around it.": "Çevresinin ne kadar sesli olduğu.",
    "Its output": "Çıkışı",
    "What its trimmer is set to.": "Trimpotunun ayarlandığı gerilim.",
    "Connect Its I2C to {chip} (SDA {sda}, SCL {scl})":
        "I2C Hattını {chip} Parçasına Bağla (SDA {sda}, SCL {scl})",
    "Wires SDA and SCL to the controller's own two pins in one step.":
        "SDA ve SCL'yi denetleyicinin kendi iki bacağına tek adımda bağlar.",
    "it sees up to 1.2 m, as it is set to begin with, and says 8190 for anything further":
        "başlangıç ayarıyla 1,2 m'ye kadar görür, daha uzağı için 8190 der",
    "what you set is the hot end of its wires: the chip itself stays at 25 °C":
        "ayarladığınız, tellerinin sıcak ucudur: çipin kendisi 25 °C'de kalır",
    "it lies flat with no magnet and no iron near it, and at 0° its X points north":
        "düz durur, yakınında mıknatıs veya demir yoktur ve 0°'de X'i kuzeyi gösterir",
    "Colour before it":
        "Önündeki renk",
    "The colour of what it looks at.":
        "Baktığı şeyin rengi.",
    "Turned to":
        "Dönüş açısı",
    "How far round it is turned.":
        "Ne kadar döndürüldüğü.",
    "Heat":
        "Uç sıcaklığı",
    "How hot the end of its wires is.":
        "Tellerinin ucunun ne kadar sıcak olduğu.",
    "Cyan":
        "Camgöbeği",
    # What a circuit is for (perfboard_studio.jobs).
    "Run the traffic light":
        "Trafik Işığını Çalıştır",
    "Run the door lock":
        "Kapı Kilidini Çalıştır",
    "Run the gate":
        "Geçiş Kapısını Çalıştır",
    "Run the plant watering":
        "Bitki Sulamayı Çalıştır",
    "Run the motion lamp":
        "Hareket Lambasını Çalıştır",
    "Run the parking sensor":
        "Park Sensörünü Çalıştır",
    "Bring something nearer to {sensor}: yellow from {near} cm and red from {stop} cm, and it beeps faster.":
        "{sensor} sensörüne bir şey yaklaştırın: {near} cm'den yakında sarı, {stop} cm'den yakında kırmızı yanar ve daha sık öter.",
    "Switch it with the button":
        "Butonla Aç Kapat",
    "Press {button}: {load} goes on, and off at the next press.":
        "{button} butonuna basın: {load} açılır, bir daha basınca kapanır.",
    "Show how much with the lights":
        "Seviyeyi Işıklarla Göster",
    "Turn {sensor}: the further it is turned, the more of the LEDs light.":
        "{sensor} düğmesini çevirin: ne kadar çevrilirse o kadar çok LED yanar.",
    "The more {sensor} senses, the more of the LEDs light.":
        "{sensor} ne kadar çok algılarsa o kadar çok LED yanar.",
    "Clap Light (microphone capsule + 555)":
        "Alkışla Yanan Işık (mikrofon kapsülü + 555)",
    "A clap lights the LED for five seconds, with no program: the capsule hears it, a transistor makes it large and a 555 holds the light on. A larger C2 or R4 keeps it on for longer.":
        "Bir alkış LED'i beş saniye yakar; program gerekmez: sesi kapsül duyar, bir transistör büyütür, 555 de ışığı açık tutar. Daha büyük C2 ya da R4 ışığı daha uzun süre açık tutar.",
    "Counting Digit (555 + CD4026)":
        "Kendi Kendine Sayan Rakam (555 + CD4026)",
    "A digit that counts from 0 to 9 and starts again, once a second and with no program. The button takes it back to 0. A larger C1 makes it slower, and on 9 V it is brighter.":
        "0'dan 9'a sayan ve baştan başlayan bir rakam: saniyede bir sayar ve program istemez. Buton onu 0'a döndürür. Daha büyük bir C1 yavaşlatır, 9 V ile daha parlak yanar.",
    "Two-Transistor LED Flasher (two BC547)":
        "İki Transistörlü LED Flaşör (iki BC547)",
    "Two LEDs that take turns, with no chip and no program: each transistor switches the other off for as long as its capacitor takes to charge. Larger capacitors make it slower.":
        "Sırayla yanan iki LED; entegre de program da gerekmez: her transistör, kondansatörü dolana kadar ötekini kapalı tutar. Daha büyük kondansatör daha yavaş yapar.",
    "Electret microphone 9.7 mm":
        "Elektret mikrofon 9.7 mm",
    "A bare microphone capsule: it needs a resistor to the supply, and an amplifier behind it":
        "Çıplak mikrofon kapsülü: beslemeye bir direnç, arkasına da bir yükselteç ister",
    "The leg joined to the metal can is the - and goes to ground: look at the back, or measure it. Give the + 2.2k to 10k to the supply and take the sound from there through a capacitor.":
        "Metal kutuya bağlı bacak - ucudur ve toprağa gider: arkasına bakın ya da ölçün. + ucundan beslemeye 2.2k ile 10k arası bir direnç bağlayın ve sesi oradan bir kondansatörle alın.",
    "Level Meter without a Program (LM3914 + ten LEDs in a bar)":
        "Programsız Seviye Göstergesi (LM3914 + 10'lu LED çubuk)",
    "Ten LEDs in a bar that rise with a knob, and no program: the LM3914 compares the voltage with ten steps of its own and gives each LED its current. Put a sensor's output on SIG in the knob's place, up to 2.7 V, to see that.":
        "Düğme çevrildikçe yükselen on LED'lik çubuk; program gerekmez: LM3914 gerilimi kendi on basamağıyla karşılaştırır ve her LED'in akımını kendisi verir. Potansiyometrenin yerine bir sensörün çıkışını SIG'e bağlarsanız (en çok 2,7 V) onu gösterir.",
    "Level Bar (knob + ten LEDs in a bar)":
        "Seviye Çubuğu (potansiyometre + 10'lu LED çubuk)",
    "A bar of ten LEDs that shows how far a knob is turned: each gets its own resistor and its own pin when a controller is put in. With a light, heat or soil sensor in the knob's place it shows that.":
        "Düğmenin ne kadar çevrildiğini gösteren on LED'lik çubuk; denetleyici eklenince her LED kendi direncini ve kendi pinini alır. Potansiyometrenin yerinde ışık, ısı ya da toprak nemi sensörü olursa onu gösterir.",
    "Run the lights":
        "Işıkları Çalıştır",
    "Run the clock":
        "Saati Çalıştır",
    "Run the thermostat":
        "Termostatı Çalıştır",
    "The display shows the time {clock} keeps and how warm it is.":
        "Ekran, {clock} saatinin tuttuğu zamanı ve ortamın sıcaklığını gösterir.",
    "The display shows the time {clock} keeps and how warm it is. Hold {button} to set it: slowly at first, then ten minutes at a time.":
        "Ekran, {clock} saatinin tuttuğu zamanı ve ortamın sıcaklığını gösterir. Ayarlamak için {button} butonunu basılı tutun: önce yavaş, sonra onar dakika ilerler.",
    "Turn {knob} above the temperature at {sensor}: {heater} goes on, and off when it is warm enough.":
        "{knob} düğmesini {sensor} sensöründeki sıcaklığın üstüne çevirin: {heater} açılır, yeterince ısınınca kapanır.",
    "Clock with a Display (DS3231 + LCD)":
        "Ekranlı Saat (DS3231 + LCD)",
    "A DS3231 clock that keeps the time on its own cell while the power is off, a two-line display to show it, and a button that sets it.":
        "Enerji kesilince de kendi piliyle zamanı tutan DS3231 saat, onu gösteren iki satırlık ekran ve saati ayarlayan bir buton.",
    "Thermostat (DHT22 + knob + LCD + relay)":
        "Termostat (DHT22 + ayar düğmesi + LCD + röle)",
    "A DHT22 that measures how warm it is, a knob for how warm it should be, a two-line display with both, and a relay module for a heater. The heater goes on the relay's own screw terminal, away from the board.":
        "Ortamın sıcaklığını ölçen DHT22, istenen sıcaklık için bir ayar düğmesi, ikisini de gösteren iki satırlık ekran ve ısıtıcı için bir röle modülü. Isıtıcı kartın dışında, rölenin kendi klemensine bağlanır.",
    "Play the reaction game":
        "Refleks Oyununu Oyna",
    "Run the lamp on the remote":
        "Kumandalı Lambayı Çalıştır",
    "Drive the robot": "Robotu Sür",
    "Turn the stepper motor": "Adım Motorunu Döndür",
    "Play the music": "Müziği Çal",
    "The robot drives on until {sensor} sees something nearer than {near} cm, then it backs off and turns.": "{sensor} {near} cm'den yakında bir şey görene kadar robot ilerler; sonra biraz geri çekilip döner.",
    "Forwards, a turn each way and back, over and over.": "İleri, iki yana birer dönüş ve geri; sürekli yinelenir.",
    "A whole turn one way and a whole turn back, starting and stopping gently.": "Bir yöne tam tur, sonra geri tam tur; yavaşça kalkar ve yavaşça durur.",
    "{player} plays one track after another.": "{player} parçaları art arda çalar.",
    "{player} plays one track after another. Press {button} for the next one.": "{player} parçaları art arda çalar. Sıradaki için {button} butonuna basın.",
    "Robot that Turns Away (HC-SR04 + DRV8833)": "Engelden Dönen Robot (HC-SR04 + DRV8833)",
    "A two-wheeled robot that drives on until its distance sensor sees something in the way, then backs off and turns. Its two motors run from a lithium cell, not from the controller.": "Mesafe sensörü önünde bir şey görene kadar ilerleyen, sonra geri çekilip dönen iki tekerlekli robot. İki motoru denetleyiciden değil, tek lityum pilden beslenir.",
    "Set it with the knob": "Düğmeyle Ayarla",
    "Turn {knob}: {load} gets brighter or dimmer with it.": "{knob} düğmesini çevirin: {load} onunla parlar ya da kısılır.",
    "Turn {knob}: {load} turns faster or slower with it.": "{knob} düğmesini çevirin: {load} onunla hızlanır ya da yavaşlar.",
    "LED on a Knob (potentiometer + LED)": "Düğmeyle Kısılan LED (potansiyometre + LED)",
    "A potentiometer and an LED that gets as bright as the knob is turned: a good first circuit with a controller, and how every dimmed lamp works.": "Bir potansiyometre ve düğme ne kadar çevrilirse o kadar parlayan bir LED: denetleyiciyle kurulacak güzel bir ilk devre; kısılan her lamba böyle çalışır.",
    "Motor on a Knob (potentiometer + IRLZ44N)": "Düğmeyle Hızlanan Motor (potansiyometre + IRLZ44N)",
    "A potentiometer that sets how fast a small motor turns, switched by an IRLZ44N many times a second. The motor runs from a lithium cell, not from the controller.": "Küçük bir motorun ne kadar hızlı döneceğini ayarlayan bir potansiyometre; motoru IRLZ44N saniyede yüzlerce kez açıp kapatır. Motor denetleyiciden değil, tek lityum pilden beslenir.",
    "Run the door alarm": "Kapı Alarmını Çalıştır",
    "Fill the tank": "Depoyu Doldur",
    "It beeps while the door at {door} is open. Shut it, and it is quiet.": "{door} kapısı açıkken öter. Kapatın, susar.",
    "The pump runs until {float} says that the tank is full. After {seconds} seconds it stops in any case.": "Pompa, {float} şamandırası depo doldu diyene kadar çalışır. {seconds} saniye sonra her durumda durur.",
    "Door Alarm (door contact + buzzer)": "Kapı Alarmı (kapı kontağı + buzzer)",
    "A magnetic contact for a door or a window and a 5 V buzzer switched by a BC547, so that a controller can sound it for as long as the door is open.": "Kapı ya da pencere için manyetik kontak ve BC547 ile açılan 5 V buzzer: kapı açık kaldıkça denetleyici öttürebilir.",
    "Tank Filler (float switch + pump)": "Su Deposu (şamandıra + pompa)",
    "A float switch in a tank, and a small pump switched by an IRLZ44N, so that a controller can fill the tank and stop when it is full. The pump runs from a lithium cell, not from the controller.": "Depoda bir şamandıra anahtarı ve IRLZ44N ile açılan küçük bir pompa: denetleyici depoyu doldurur, dolunca durdurur. Pompa denetleyiciden değil, lityum pilden beslenir.",
    "Run the doorbell": "Kapı Zilini Çalıştır",
    "Press {button}: {bell} plays two notes, and again at the next press.": "{button} butonuna basın: {bell} iki nota çalar, her basışta bir kez.",
    "Doorbell (push button + piezo)": "Kapı Zili (buton + piezo)",
    "A push button for the door and a piezo disc that a controller's pin drives by itself: press the one and the other plays two notes. Two parts, and a good first circuit.": "Kapı için bir buton ve denetleyici pininin tek başına sürdüğü bir piezo disk: butona basınca disk iki nota çalar. İki parçalık, güzel bir ilk devre.",
    "Roll the dice": "Zar At",
    "Press {button}: a die rolls on {display} and stops on one to six.": "{button} butonuna basın: {display} ekranında zar döner ve bir ile altı arasında durur.",
    "Electronic Dice (button + OLED)": "Elektronik Zar (buton + OLED)",
    "A button and a small display: press it, and a die rolls on the display and stops on one to six. Four wires for the display and two for the button.": "Bir buton ve küçük bir ekran: butona basınca ekranda zar döner ve bir ile altı arasında durur. Ekran için dört, buton için iki kablo yeter.",
    "Measure your pulse": "Nabzınızı Ölçün",
    "Lay a finger on {sensor} and keep it still: {display} draws each heartbeat and counts them.": "Parmağınızı {sensor} üzerine koyup kıpırdatmayın: {display} her kalp atışını çizer ve sayar.",
    "Pulse Meter (MAX30105 + OLED)": "Nabız Ölçer (MAX30105 + OLED)",
    "A pulse sensor to lay a finger on and a small display: it draws each heartbeat as it comes and says how many there are in a minute. To play and learn with, not for medical use.": "Üzerine parmak konan bir nabız sensörü ve küçük bir ekran: her kalp atışını geldiği anda çizer, dakikada kaç atış olduğunu yazar. Eğlenmek ve öğrenmek içindir, tıbbi amaçla kullanılmaz.",
    "Open the door with the button": "Kapıyı Butonla Aç",
    "Press {button}: {lock} opens for three seconds and locks again.": "{button} butonuna basın: {lock} üç saniye açılır, sonra yeniden kilitlenir.",
    "Run the lamp from the phone":
        "Lambayı Telefondan Yönet",
    "Drive the robot from the phone":
        "Robotu Telefondan Sür",
    "Send 1 from the phone connected to {air}: {lamp} goes on. A 0 switches it off.":
        "{air} modülüne bağlı telefondan 1 gönderin: {lamp} açılır. 0 gönderince kapanır.",
    "Send F, B, L or R from the phone connected to {air}: the robot goes that way for a second. S stops it.":
        "{air} modülüne bağlı telefondan F (ileri), B (geri), L (sol) ya da R (sağ) gönderin: robot bir saniye o yöne gider. S durdurur.",
    "Lamp Switched from a Phone (HC-05 + relay)":
        "Telefondan Açılan Lamba (HC-05 + röle)",
    "Robot Driven from a Phone (HC-05 + DRV8833)":
        "Telefondan Sürülen Robot (HC-05 + DRV8833)",
    "An HC-05 Bluetooth module and a relay module: a 1 sent from an Android phone switches the lamp on and a 0 switches it off. An iPhone cannot connect to an HC-05. The lamp goes on the relay's own screw terminal, away from the board.":
        "HC-05 Bluetooth modülü ve röle modülü: Android telefondan gönderilen 1 lambayı açar, 0 kapatır. iPhone, HC-05'e bağlanamaz. Lamba, rölenin kendi vidalı klemensine, karttan uzağa bağlanır.",
    "A two-wheeled robot driven from an Android phone over an HC-05 Bluetooth module, and it stops by itself where the phone is out of reach. An iPhone cannot connect to an HC-05. Its two motors run from a lithium cell, not from the controller.":
        "HC-05 Bluetooth modülü üzerinden Android telefonla sürülen iki tekerlekli robot; telefon uzakta kalırsa kendiliğinden durur. iPhone, HC-05'e bağlanamaz. İki motoru denetleyiciden değil, lityum pilden beslenir.",
    "Switch On": "Aç",
    "Switch Off": "Kapat",
    "Forwards": "İleri",
    "Turn Left": "Sola",
    "Turn Right": "Sağa",
    "Stop": "Dur",
    "Backwards": "Geri",
    "Log the temperature": "Sıcaklığı Kaydet",
    "{sensor} is read every ten seconds, and a line for it goes into log.csv on the card in {card}.":
        "{sensor} on saniyede bir okunur, her okumada {card} kartındaki log.csv dosyasına bir satır eklenir.",
    "Door Opener (push button + solenoid lock)": "Butonla Açılan Kapı (buton + solenoid kilit)",
    "A push button and a 12 V solenoid lock switched by an IRLZ44N, with the diode its coil needs: a controller opens the door for three seconds at each press. Everything runs from one 12 V supply.": "Bir buton ve IRLZ44N ile açılıp kapanan 12 V'luk solenoid kilit, bobininin istediği diyotla birlikte: denetleyici her basışta kapıyı üç saniye açar. Hepsi tek bir 12 V beslemeden çalışır.",
    "Run the power meter": "Güç Ölçeri Çalıştır",
    "{display} shows the voltage and the current that {sensor} measures, twice a second.": "{display}, {sensor} modülünün ölçtüğü gerilimi ve akımı saniyede iki kez gösterir.",
    "Oven Thermometer (MAX6675 + OLED)": "Fırın Termometresi (MAX6675 + OLED)",
    "A K-type thermocouple on its MAX6675 module and a small display: the heat of an oven, a kiln or a hot plate, up to 1023 °C.": "MAX6675 modülüne bağlı K tipi termokupl ve küçük bir ekran: fırının, seramik fırınının ya da ısıtıcı tablanın sıcaklığı, 1023 °C'ye kadar.",
    "Run the oven thermometer": "Fırın Termometresini Çalıştır",
    "Turn up the heat at {sensor}: {display} follows. It says when no thermocouple is on it.": "{sensor} parçasının sıcaklığını artırın: {display} onu izler. Termokupl takılı değilse onu da söyler.",
    "Power Meter (INA219 + OLED)": "Güç Ölçer (INA219 + OLED)",
    "An INA219 between a battery or an adapter and what it feeds, and a small display for how many volts there are and how many amperes go through: up to 26 V and 3.2 A.": "Voltmetre ve ampermetre bir arada: bir pil ya da adaptör ile beslediği şeyin arasına giren INA219 ve kaç volt olduğunu, kaç amper geçtiğini gösteren küçük bir ekran: 26 V ve 3,2 A'e kadar.",
    "Run the lamp for the dark":
        "Karanlıkta Yanan Lambayı Çalıştır",
    "Press {button} as soon as {light} is on, and not before. The display shows how fast you were.":
        "{light} yanar yanmaz {button} butonuna basın, önce basmayın. Ekran ne kadar hızlı olduğunuzu gösterir.",
    "Press a key of a remote control in front of {eye}: {lamp} goes on, and off at the next key.":
        "{eye} alıcısının karşısında bir kumandanın herhangi bir tuşuna basın: {lamp} açılır, sonraki tuşta kapanır.",
    "Make it dark at {sensor}: {lamp} goes on. {knob} sets how dark that is.":
        "{sensor} üzerini karartın: {lamp} açılır. Ne kadar karanlıkta açılacağını {knob} ayarlar.",
    "Reaction Game (LED + button + LCD)":
        "Refleks Oyunu (LED + buton + LCD)",
    "An LED that lights when nobody expects it, a button to press as fast as you can, and a two-line display that shows how many thousandths of a second it took, and the best so far.":
        "Beklenmedik bir anda yanan bir LED, olabildiğince hızlı basılacak bir buton ve tepki sürenizi milisaniye olarak, en iyi sonuçla birlikte gösteren iki satırlık ekran.",
    "Lamp on a Remote Control (IR receiver + relay)":
        "Kumandalı Lamba (IR alıcı + röle)",
    "An infrared receiver and a relay module: any key of a TV's remote control switches the lamp on, and off again. The lamp goes on the relay's own screw terminal, away from the board.":
        "Kızılötesi alıcı ve röle modülü: televizyon kumandasının herhangi bir tuşu lambayı açar, bir sonraki kapatır. Lamba kartın dışında, rölenin kendi klemensine bağlanır.",
    "Lamp for the Dark (LDR + knob + relay)":
        "Karanlıkta Yanan Lamba (LDR + ayar düğmesi + röle)",
    "A photoresistor that sees when it gets dark, a knob for how dark is dark enough, and a relay module for the lamp. Keep the lamp's own light off the photoresistor, or it switches itself off again.":
        "Havanın karardığını gören bir fotodirenç, ne kadar karanlıkta yanacağı için bir ayar düğmesi ve lamba için bir röle modülü. Lambanın kendi ışığı fotodirence gelmesin, yoksa lamba kendini kapatır.",
    "Run the rainbow":
        "Gökkuşağını Çalıştır",
    "A rainbow runs along {strip}.":
        "{strip} boyunca bir gökkuşağı akar.",
    "A rainbow runs along {strip}. {knob} sets how bright it is.":
        "{strip} boyunca bir gökkuşağı akar. Parlaklığını {knob} ayarlar.",
    "Rainbow Strip (WS2812B + knob)":
        "Gökkuşağı LED Şerit (WS2812B + ayar düğmesi)",
    "A strip of LEDs that each take their own colour, a knob for how bright they are, and a large capacitor for the moment they all light. The program lights sixty of them, dim enough for a USB socket.":
        "Her LED'i ayrı renk alan bir şerit, parlaklık için bir ayar düğmesi ve hepsinin yandığı an için büyük bir kondansatör. Program altmış LED'i, bir USB girişinin besleyebileceği parlaklıkta yakar.",
    "MAX7219 8x32 LED matrix, four in one (on a header)":
        "MAX7219 8x32 LED matris, dördü bir arada (header üzerinde)",
    "Four 8x8 LED matrices in a row for words that scroll, each driven by a MAX7219. Its cable plugs into this 5-pin header: VCC GND DIN CS CLK from pin 1":
        "Kayan yazılar için yan yana dört 8x8 LED matris, her birini bir MAX7219 sürer. Kablosu bu 5 pinli header'a takılır: 1. pinden başlayarak VCC GND DIN CS CLK",
    "Scrolling Text (four LED matrices)":
        "Kayan Yazı (dört LED matris)",
    "A row of four 8x8 LED matrices for a controller to run words across, and a large capacitor for the moment many of its 256 LEDs come on together.":
        "Denetleyicinin üzerinden yazı geçireceği yan yana dört 8x8 LED matris ve 256 LED'in çoğu birden yandığı an için büyük bir kondansatör.",
    "The cable goes on the end marked DIN. With every dot lit at full brightness it asks for more than a USB port gives, so keep it dim. Its inputs ask for 3.5 V: most hear a 3.3 V controller, and one that does not needs a level shifter. Match each lead to the name printed beside the module's pins, not to its place: sellers' boards are not all wired in the same order.":
        "Kablo DIN yazan uca takılır. Bütün noktaları en parlak hâlde yakınca bir USB girişinin verebileceğinden fazlasını ister, o yüzden kısık tutun. Girişleri 3,5 V ister: çoğu 3,3 V'luk denetleyiciyi duyar, duymayana seviye dönüştürücü gerekir. Her kabloyu yerine göre değil, modülün pinlerinin yanında yazan ada göre bağlayın: satıcıların kartları aynı sırayla bağlanmamıştır.",
    "Scroll the words":
        "Yazıyı Kaydır",
    "HELLO runs across {display}. Type other words in the serial monitor and send them.":
        "{display} üzerinden HELLO yazısı geçer. Seri ekrana başka kelimeler yazıp gönderin.",
    "Submersible water pump, 3 V, on two wires":
        "Dalgıç su pompası, 3 V, iki telli",
    "Small brushed pump that lies in the water and pushes it up a 6 mm hose, about a litre a minute; for watering plants, not for drinking water":
        "Suyun içinde duran ve suyu 6 mm'lik hortumla yukarı basan küçük fırçalı pompa, dakikada yaklaşık bir litre; bitki sulamak içindir, içme suyu için değildir",
    "Do not drive it from a pin: it takes 120 mA and more as it starts, so put a transistor between them, and a diode across it with its banded end on the supply side. Keep it under water while it runs: dry, it wears out.":
        "Bir pinden sürmeyin: 120 mA, çalışmaya başlarken daha da fazlasını çeker; bu yüzden araya bir transistör, pompanın uçlarına da çizgili ucu besleme tarafında olacak şekilde bir diyot koyun. Çalışırken suyun altında tutun: kuru çalışınca aşınır.",
    "Vibration motor, 10 mm coin, on two wires":
        "Titreşim motoru, 10 mm disk, iki telli",
    "The motor that shakes a phone: a weight turns inside a sealed disc":
        "Telefonu titreten motor: kapalı bir diskin içinde bir ağırlık döner",
    "Do not drive it from a pin: it takes up to 120 mA as it starts, so put a transistor between them, and a diode across it with its banded end on the supply side. It is made for 3 V: on 5 V, 22 ohm in series gives it that. Glue it down before you pull on its thin wires.":
        "Bir pinden sürmeyin: çalışmaya başlarken 120 mA'e kadar çeker; bu yüzden araya bir transistör, motorun uçlarına da çizgili ucu besleme tarafında olacak şekilde bir diyot koyun. 3 V için yapılmıştır: 5 V'ta seri bağlı 22 ohm ona bunu verir. İnce tellerini çekmeden önce motoru yapıştırın.",
    "Cooling fan, 5 V, 40 mm, on two wires":
        "Soğutma fanı, 5 V, 40 mm, iki telli",
    "Cooling fan, 12 V, 40 mm, on two wires":
        "Soğutma fanı, 12 V, 40 mm, iki telli",
    "Brushless fan with its electronics inside: red to the supply, black to ground, or it stands still":
        "Elektroniği içinde olan fırçasız fan: kırmızı tel beslemeye, siyah tel toprağa bağlanır, yoksa dönmez",
    "Do not drive it from a pin: put a transistor between them, in its black wire. A fan of two wires is for on and off; one whose speed is set has four.":
        "Bir pinden sürmeyin: siyah teline bir transistör koyun. İki telli fan açıp kapatmak içindir; hızı ayarlanan fanın dört teli vardır.",
    "Cane that Feels Ahead (HC-SR04 + vibration motor)":
        "Önünü Hisseden Baston (HC-SR04 + titreşim motoru)",
    "An HC-SR04 that measures what is ahead and a coin motor that shakes faster the nearer it is, switched by an IRLZ44N: a distance alarm for the hand instead of the ear.":
        "Önde ne olduğunu ölçen bir HC-SR04 ve yaklaştıkça daha sık titreyen, IRLZ44N ile açılan bir titreşim motoru: kulak yerine el için bir mesafe alarmı.",
    "Fan for when it is Warm (DHT22 + 5 V fan)":
        "Isınınca Çalışan Fan (DHT22 + 5 V fan)",
    "A DHT22 that measures how warm it is and a small 5 V fan switched by an IRLZ44N, so that a controller can cool a cupboard, a greenhouse or a case when it needs it.":
        "Ne kadar sıcak olduğunu ölçen bir DHT22 ve IRLZ44N ile açılan küçük bir 5 V fan: denetleyici bir dolabı, serayı ya da kutuyu gerektiğinde serinletebilir.",
    "Feel how near it is":
        "Yakınlığı Hisset",
    "Run the fan when it is warm":
        "Isınınca Fanı Çalıştır",
    "Bring something nearer than {near} cm to {sensor}: the nearer it is, the faster {motor} shakes.":
        "{sensor} sensörüne {near} cm'den yakın bir şey getirin: yaklaştıkça {motor} daha sık titrer.",
    "Warm {sensor} above {warm} °C: {fan} runs until it is two degrees cooler.":
        "{sensor} sensörünü {warm} °C'nin üstüne ısıtın: {fan} iki derece soğuyana kadar çalışır.",
    "Run the stopwatch":
        "Kronometreyi Çalıştır",
    "The display shows the minutes and the seconds since it started.":
        "Ekran, çalıştığından beri geçen dakikayı ve saniyeyi gösterir.",
    "The display shows the minutes and the seconds. Press {button} and it starts again from zero.":
        "Ekran dakikayı ve saniyeyi gösterir. {button} butonuna basın, sıfırdan başlar.",
    "The LEDs light one after another.":
        "LED'ler sırayla yanar.",
    "The LEDs light one after another. Hold {button} and all of them are on.":
        "LED'ler sırayla yanar. {button} butonunu basılı tutun, hepsi birden yanar.",
    "Run the distance alarm":
        "Mesafe Alarmını Çalıştır",
    "Run the thermometer":
        "Termometreyi Çalıştır",
    "Turn the servo with the knob":
        "Servoyu Düğmeyle Çevir",
    "Turn each servo with its own knob":
        "Her Servoyu Kendi Düğmesiyle Çevir",
    "Red, then green, then yellow, over and over.":
        "Kırmızı, yeşil, sarı; baştan sona tekrar eder.",
    "Hold {button} while it is green: it turns red sooner.":
        "Yeşil yanarken {button} butonunu basılı tutun: daha çabuk kırmızıya döner.",
    "Type {code} on {keypad}: {lock} opens for three seconds.":
        "{keypad} üzerinde {code} yazın: {lock} üç saniye açılır.",
    "Hold a card to {reader}: the first one it sees is the one that opens the gate.":
        "{reader} okuyucusuna bir kart tutun: gördüğü ilk kart kapıyı açan kart olur.",
    "The pump runs for two seconds at a time while {sensor} finds the soil dry. Make it wet, and it stops.":
        "{sensor} toprağı kuru buldukça pompa ikişer saniye çalışır. Toprağı ıslatın, durur.",
    "Let {sensor} see somebody: {lamp} is on for as long as it does.":
        "{sensor} birini görsün: gördüğü sürece {lamp} açık kalır.",
    "Bring something nearer than {near} cm to {sensor}: the nearer it is, the faster it beeps.":
        "{sensor} sensörüne {near} cm'den yakın bir şey getirin: yaklaştıkça daha sık öter.",
    "Change the temperature at {sensor}: {display} follows within two seconds.":
        "{sensor} sıcaklığını değiştirin: {display} iki saniye içinde gösterir.",
    "Turn {knob}: {servo} turns with it. Every other knob has a servo of its own.":
        "{knob} düğmesini çevirin: {servo} onunla birlikte döner. Öteki düğmelerin de kendi servosu var.",
    "Turn {knob}: {servo} turns with it.":
        "{knob} düğmesini çevirin: {servo} onunla birlikte döner.",
    "Try Every Part":
        "Tüm Parçaları Dene",
    "Trying every part":
        "Tüm parçalar deneniyor",
    "See the board work before it has a program: a ready one lights each LED, clicks each relay, reads each sensor and writes on each display, and says on the Serial tab what each part answers.":
        "Programı olmadan kartın çalıştığını görün: hazır bir program her LED'i yakar, her röleyi çektirir, her sensörü okur, her ekrana yazar ve her parçanın ne yanıt verdiğini Seri Port sekmesinde söyler.",
    "Connect Its Signal Pins to {chip} ({pins})":
        "Sinyal Bacaklarını {chip} Parçasına Bağla ({pins})",
    "Wires what the part says and hears to free pins of the controller in one step. A program has to name the same pins.":
        "Parçanın sinyal bacaklarını denetleyicinin boş pinlerine tek adımda bağlar. Programda da aynı pinler yazılmalıdır.",
    "Write Your Own…":
        "Kendi Programını Yaz…",
    "Makes an Arduino sketch that already knows this board: every pin by name, every part asked. It opens in the Arduino IDE to be changed, and runs here again each time you save it.":
        "Bu kartı bilen bir Arduino taslağı hazırlar: her pin adıyla yazılıdır, her parça sorulur. Değiştirmeniz için Arduino IDE'de açılır ve her kaydettiğinizde burada yeniden çalışır.",
    "Runs again each time the file is saved.":
        "Dosya her kaydedildiğinde yeniden çalışır.",
    "Saved as {path}.":
        "{path} olarak kaydedildi.",
    "{name} does not compile as it is saved now: the Compiler tab says why. The one before it runs on.":
        "{name} şu anki haliyle derlenmiyor, nedeni Derleyici sekmesinde. Önceki hali çalışmaya devam ediyor.",
    "Open Your Program":
        "Programını Aç",
    "The sketch written for this board before: it opens in the Arduino IDE, and runs here again each time you save it.":
        "Bu kart için daha önce yazılan taslak: Arduino IDE'de açılır ve her kaydettiğinizde burada yeniden çalışır.",
    "its gestures and its INT pin are not simulated: its colour, its light and how near something is are":
        "el hareketlerini algılaması ve INT bacağı simüle edilmiyor; rengi, ışığı ve yakınlığı simüle ediliyor",
    "Connect It to {chip} ({pins})":
        "{chip} Parçasına Bağla ({pins})",
    "Everything it needs in one step: its pin, its ground or supply, and a resistor or a transistor where it takes one. A program has to name the same pin.":
        "Gereken her şeyi tek adımda bağlar: pinini, toprağını ya da beslemesini ve gerekiyorsa direncini ya da transistörünü. Programda da aynı pin yazılmalıdır.",
    "touch one of its twelve pads under Controls; how far its numbers fall under a finger is usual, not measured":
        "Kumandalar bölümünde on iki yüzeyinden birine dokunun; parmak altında değerlerinin ne kadar düştüğü ölçüm değil, alışılmış değerdir",
    "{ref} is told to turn its motor while it is asleep: its STBY pin has to be held high":
        "{ref} uykudayken motorunu döndürmesi isteniyor: STBY bacağı yüksek tutulmalı",
    "Wires what the part says and hears to free pins of the controller in one step, with the two resistors that bring a 5 V signal down to what a 3.3 V pin takes. A program has to name the same pins.":
        "Parçanın gönderdiği ve aldığı sinyalleri denetleyicinin boş pinlerine tek adımda bağlar; 5 V'luk sinyali 3,3 V'luk pinin kaldırabileceği düzeye indiren iki direnci de ekler. Programda da aynı pinler yazılmalıdır.",
    "it runs on its own 8 MHz, as Tools > Burn Bootloader sets it. A new ATtiny85 is set to 1 MHz until that is done":
        "kendi 8 MHz saatiyle çalışıyor; bu ayarı Araçlar > Önyükleyiciyi Yazdır yapar. Yeni bir ATtiny85, bu yapılana kadar 1 MHz'e ayarlıdır",
    "{ref}'s program was built for a bigger chip: build it for an ATtiny85":
        "{ref} programı daha büyük bir çip için derlenmiş: ATtiny85 için derleyin",
    "{ref}'s program runs a timer from the chip's 64 MHz clock, which is not simulated: it counts slower here":
        "{ref} programı bir zamanlayıcıyı çipin 64 MHz saatiyle çalıştırıyor; bu simüle edilmiyor, burada daha yavaş sayar",
    "{ref}'s program has a timer clock the USI, which is not simulated":
        "{ref} programı USI'yi bir zamanlayıcıyla ilerletiyor; bu simüle edilmiyor",
    "The Arduino IDE compiles for an ATtiny85 once it has ATTinyCore. In its Preferences put {url} under Additional boards manager URLs, then install ATTinyCore from the Boards Manager.":
        "Arduino IDE, ATTinyCore kurulunca ATtiny85 için derler. Tercihler'de Ek devre kartı yöneticisi URL'leri alanına {url} adresini ekleyin, ardından Kart Yöneticisi'nden ATTinyCore'u kurun.",
    "Wires what the part says and hears to free pins of the controller in one step, with the 4.7k resistor its data wire needs up to the supply. A program has to name the same pins.":
        "Parçanın gönderdiği ve aldığı sinyalleri denetleyicinin boş pinlerine tek adımda bağlar; veri hattını beslemeye çeken 4,7k direnci de ekler. Programda da aynı pinler yazılmalıdır.",
    "{ref} has cut the cell off: it is below {limit:.1f} V, or more than {amps:.0f} A is taken from it":
        "{ref} pili devreden ayırdı: pil {limit:.1f} V'un altında ya da pilden {amps:.0f} A'den fazla akım çekiliyor",
    "charging the cell": "pili şarj ediyor",
    "{ref} is only followed on the chip's own SPI pins: SCK on D13, MISO on D12, MOSI on D11, and a pin of its own for SDA":
        "{ref} yalnızca çipin kendi SPI pinlerinde izlenir: SCK D13'te, MISO D12'de, MOSI D11'de, SDA için de ayrı bir pin",
    "the two cards are new MIFARE Classic 1K ones: every key is FF FF FF FF FF FF":
        "iki kart da yeni MIFARE Classic 1K: bütün anahtarlar FF FF FF FF FF FF",
    "Card {number}":
        "Kart {number}",
    "No card":
        "Kart yok",
    "SPK1 and SPK2 of {ref} both drive the speaker: neither may go to ground":
        "{ref} hoparlörü SPK1 ve SPK2 ile birlikte sürer: ikisi de toprağa bağlanmaz",
    "the TX of {ref} is on another TX: cross the two wires, TX to RX and RX to TX":
        "{ref} parçasının TX'i başka bir TX'e bağlı: iki teli çaprazlayın, TX RX'e, RX TX'e gitsin",
    "{ref} is silent: a speaker needs a sound, and it has a steady {volts:.1f} V on it, which only warms it":
        "{ref} ses vermiyor: hoparlöre ses sinyali gerekir, üzerinde ise yalnızca ısıtan sabit {volts:.1f} V var",
    "taken as 8 ohms: write another in its value, such as Speaker 4R":
        "8 ohm sayıldı: başkaysa değerine yazın, örneğin Speaker 4R",
    "in place of a memory card: ten tracks of five seconds in every folder from 01 to 10, each one steady tone":
        "hafıza kartı yerine: 01'den 10'a her klasörde beşer saniyelik on parça, her biri tek bir ton",
    "playing":
        "çalıyor",
    "paused":
        "duraklatıldı",
    "track {number}":
        "{number}. parça",
    "Wires what the part says and hears to free pins of the controller in one step, with the {n} resistors that bring the controller's 5 V signals down to the 3.3 V the part takes. A program has to name the same pins.":
        "Parçanın gönderdiği ve aldığı sinyalleri denetleyicinin boş pinlerine tek adımda bağlar; denetleyicinin 5 V'luk sinyallerini parçanın kaldırabileceği 3,3 V'a indiren {n} direnci de ekler. Programda da aynı pinler yazılmalıdır.",
    "Power {supply} from It":
        "{supply} Hattını Buradan Besle",
    "another radio is taken to be there and to answer all it sends. Untick it in Controls to see what happens without one":
        "karşıda gönderilen her şeye cevap veren bir telsiz var sayılır. Olmadığında ne olduğunu görmek için Kumandalar'daki işareti kaldırın",
    "the radios of this design hear one another, near and with nothing lost":
        "bu tasarımdaki telsizler birbirini yakından ve kayıpsız duyar",
    "nobody hears {ref}: the radio that listens is on another channel. Give both the same one":
        "{ref} duyulmuyor: dinleyen telsiz başka bir kanalda. İkisine de aynı kanalı verin",
    "nobody hears {ref}: the radio that listens is set to another data rate. Give both the same one":
        "{ref} duyulmuyor: dinleyen telsiz başka bir veri hızına ayarlı. İkisine de aynı hızı verin",
    "nobody hears {ref}: the address it writes to is not one the other radio reads":
        "{ref} duyulmuyor: yazdığı adres, öteki telsizin dinlediği adreslerden biri değil",
    "nobody hears {ref}: the other radio expects messages of another size. Give both the same payload size":
        "{ref} duyulmuyor: öteki telsiz başka uzunlukta mesaj bekliyor. İkisine de aynı veri uzunluğunu verin",
    "Another radio answers":
        "Başka bir telsiz cevap veriyor",
    "listening":
        "dinliyor",
    "{ref} does not answer: its !WAKE pin has to be low while it is spoken to. Wire it to GND":
        "{ref} cevap vermiyor: onunla konuşulurken !WAKE bacağı düşük olmalı. Bu bacağı GND'ye bağlayın",
    "Carbon dioxide":
        "Karbondioksit",
    "How stale the air is: 400 ppm outdoors, 1500 in a full room with its windows shut.":
        "Havanın ne kadar bayat olduğu: dışarıda 400 ppm, pencereleri kapalı kalabalık bir odada 1500.",
    "a 28BYJ-48 is taken to be in its socket, 4096 half steps to a turn of its shaft":
        "soketinde bir 28BYJ-48 motor var sayılır; milinin bir turu 4096 yarım adımdır",
    "its motors and their supply are on its own screw terminals and are taken to be there: what is shown is which way it is told to turn them":
        "motorları ve onların beslemesi kendi vidalı klemenslerindedir ve takılı sayılır: burada motorlara hangi yöne dönmelerinin söylendiği gösterilir",
    "{ref} only shakes its motor: its coils are switched in the wrong order. With the Arduino Stepper library give the pins in the order IN1, IN3, IN2, IN4":
        "{ref} motorunu döndürmüyor, yalnızca titretiyor: bobinler yanlış sırayla sürülüyor. Arduino'nun Stepper kütüphanesine pinleri IN1, IN3, IN2, IN4 sırasıyla verin",
    "{ref} is stepped faster than its motor can follow, so it stands still. A 28BYJ-48 takes about 15 turns a minute at most: slow it down":
        "{ref} motorunun yetişemeyeceği kadar hızlı adımlanıyor, bu yüzden motor duruyor. 28BYJ-48 dakikada en çok 15 tur kadar döner: hızı düşürün",
    "it stands at one place and tells it every second in two kinds of sentence, GGA and RMC. A real one needs open sky and some minutes first":
        "tek bir yerde durur ve yerini her saniye iki tür cümleyle bildirir: GGA ve RMC. Gerçeği önce açık gökyüzü ve birkaç dakika ister",
    "a phone is taken to be connected to it. What the program sends it is in the Serial tab, under its name, and you can write back there. AT commands are not answered":
        "ona bağlı bir telefon var sayılır. Programın gönderdikleri Seri Port sekmesinde bu parçanın adı altındadır, oradan cevap yazabilirsiniz. AT komutlarına cevap verilmez",
    "another one is taken to be at the far end. What the program sends is in the Serial tab, under its name, and you can write back there. AT commands are not answered":
        "karşıda aynı modülden bir tane daha var sayılır. Programın gönderdikleri Seri Port sekmesinde bu parçanın adı altındadır, oradan cevap yazabilirsiniz. AT komutlarına cevap verilmez",
    "{ref} makes nothing of what it is sent: it speaks {limit:.0f} baud. Set the same speed in the program":
        "{ref} kendisine gönderilenlerden bir şey anlamıyor: {limit:.0f} baud hızında konuşur. Programda da aynı hızı ayarlayın",
    "It sees the sky":
        "Gökyüzünü görüyor",
    "{ref}, the far end":
        "{ref}, karşı taraf",
    "what its outputs do is told by its number for each: how far a servo there would be turned, or how much of the time it is on. The servos are plugged into its own headers and their current is not counted":
        "çıkışlarının ne yaptığı numaralarıyla yazılır: oradaki bir servonun kaç derece döneceği ya da çıkışın ne kadar süre açık olduğu. Servolar kendi başlıklarına takılır ve akımları hesaba katılmaz",
    "{ref} has {volts:.1f} V on V+, which is what its servos run on: give it about 5 V":
        "{ref} parçasının V+ bacağında {volts:.1f} V var; servolar buradan beslenir. Yaklaşık 5 V verin",
    "the card in it is an empty one of 4 GB each time the simulation starts, and what the program writes to it is in the Memory Card tab. Its SPI wires do not move on the scope":
        "içindeki kart, simülasyon her başladığında 4 GB'lık boş bir karttır; programın karta yazdıkları Hafıza Kartı sekmesindedir. SPI kabloları osiloskopta hareket etmez",
    "{ref} gets {volts:.1f} V, too little for the regulator that makes its card's 3.3 V: give it 5 V":
        "{ref} {volts:.1f} V alıyor; kartın 3,3 V'unu yapan regülatöre bu yetmez. 5 V verin",
    "A card is in it":
        "İçinde kart var",
    "Memory Card":
        "Hafıza Kartı",
    "File":
        "Dosya",
    "The program has written no file yet":
        "Program henüz dosya yazmadı",
    "Save File":
        "Dosyayı Kaydet",
    "{count} bytes":
        "{count} bayt",
    "File size":
        "Boyut",
    "Add a Controller":
        "Denetleyici Ekle",
    "Adds it and wires its supply, its ground and every part that waits for a controller to its pins, in one step.":
        "Denetleyiciyi ekler; beslemesini, toprağını ve denetleyici bekleyen her parçayı onun pinlerine tek adımda bağlar.",
    "its motor and that motor's supply are on its own screw terminal and are taken to be there. The degrees are those of a motor with 200 steps to a turn":
        "motoru ve o motorun beslemesi kendi vidalı klemensindedir ve takılı sayılır. Dereceler, bir turu 200 adım olan bir motora göredir",
    "{ref} is sent steps while it is switched off: its EN has to be low":
        "{ref} parçasına kapalıyken adım gönderiliyor: EN alçak olmalı",
    "Stop Blinking":
        "Yakıp Söndürmeyi Durdur",
    "Its program does not run here. This turns every pin that turns something on, on for half a second and off for half, to see the board work. Pins with a button or a sensor on them are left alone.":
        "Bunun programı burada çalışmaz. Kartın çalıştığını görmeniz için, bir şeyi açan her pini yarım saniye açık, yarım saniye kapalı tutar. Üzerinde buton ya da sensör olan pinlere dokunmaz.",
    "{ref}'s program does not run here: press Blink Test, or set its pins yourself, and watch the board answer.":
        "{ref} programı burada çalışmaz: Yakıp Söndür'e basın ya da pinlerini kendiniz ayarlayın, kartın karşılığını izleyin.",
    "its digits take turns 800 times a second; here each turn is longer, which nobody sees":
        "haneleri saniyede 800 kez sırayla yanar; burada her sıra daha uzundur, gözle fark edilmez",
    "{ref} lights nothing: put a resistor from its ISET to V+, 10k for the usual LEDs":
        "{ref} hiçbir şey yakmıyor: ISET'inden V+'ya bir direnç koyun, bilinen LED'ler için 10k",
    "{ref} gives each segment {amps:.0f} mA, and 40 is its most: the resistor from its ISET to V+ has to be 9.53k or more":
        "{ref} her parçaya {amps:.0f} mA veriyor, en çok 40 verebilir: ISET ile V+ arasındaki direnç 9,53k ya da daha büyük olmalı",
    "{ref} is set for {output:.1f} V and gets only {volts:.1f} V: set it lower, or feed it {limit:.1f} V or more":
        "{ref} {output:.1f} V'a ayarlı ama yalnızca {volts:.1f} V alıyor: çıkışını düşürün ya da en az {limit:.1f} V verin",
    "Ready program": "Hazır program",
    "Nothing has power yet: with a program in it, {ref} feeds the circuit from its USB socket.":
        "Henüz hiçbir şeyde güç yok: içinde program varken {ref} devreyi USB'sinden besler.",
    "taken as a transformer's 50 Hz AC: the voltage is the effective one, and its peak is "
    "1.41 times that": "trafonun 50 Hz AC'si sayıldı: yazan gerilim etkin değerdir, tepesi bunun 1,41 katıdır",
    "{number} rpm": "{number} dev/dk",
    "taken as something that draws the current you set, whatever the voltage is": "hangi gerilimde olursa olsun ayarladığınız akımı çeken bir şey sayıldı",
    "What it draws": "Çektiği akım",
    "How much current what is plugged in here takes.": "Buraya takılanın ne kadar akım çektiği.",
    "The door is shut": "Kapı kapalı",
    "The water lifts it": "Su onu kaldırıyor",
    "It stands upright": "Dik duruyor",
    "Something pushes it": "Bir şey ona basıyor",
    "Let go: joined to {pin}": "Serbest: {pin} pinine bağlı",
    "Pushed: joined to {pin}": "Basılı: {pin} pinine bağlı",
    "{ref}'s program uses I2C and nobody answers: {pin}'s SDA and SCL are not on the two pins the program uses":
        "{ref} parçasının programı I2C kullanıyor ama kimse cevap vermiyor: {pin} parçasının SDA ve SCL'si programın kullandığı iki pinde değil",
    "{ref}'s program calls I2C address 0x{address:02X} and nobody answers: {pin} is there, but on channel {limit} of a multiplexer, which the program has not opened":
        "{ref} programı 0x{address:02X} I2C adresini çağırıyor ve yanıt veren yok: {pin} o adreste, ama bir çoklayıcının {limit} numaralı kanalında ve program o kanalı açmadı",
    "it sees up to 3.6 m, or 1.4 m set to short, and its GPIO pin is not simulated. Adafruit's library says the distance you set, and Pololu's makes 2 % less of it":
        "3,6 metreye kadar, kısa menzile ayarlanırsa 1,4 metreye kadar görür; GPIO bacağı simüle edilmez. Adafruit kütüphanesi ayarladığınız uzaklığı söyler, Pololu'nunki yüzde 2 azını",
    "put a finger on it under Controls, and set how fast the heart beats there. How much light comes back is usual, not measured: with the 6 mA most programs give its LEDs a finger is about 100000. Its INT pin is not simulated":
        "Kumandalar bölümünden üstüne parmak koyun, kalbin ne hızla attığını da oradan ayarlayın. Geri dönen ışık ölçülmüş değil, alışılmış bir değerdir: çoğu programın LED'lerine verdiği 6 mA ile parmak yaklaşık 100000 okunur. INT bacağı simüle edilmez",
    "A finger on it":
        "Üstünde parmak var",
    "Heartbeat":
        "Nabız",
    "How fast the heart beats: 60 to 100 a minute at rest.":
        "Kalbin ne hızla attığı: dinlenirken dakikada 60 ile 100 arası.",
    "{number} a minute":
        "dakikada {number}",
    "its current is what its maker says. The maker does not give its inductance: that the current takes about 5 ms to come and go is a guess, and here it moves at once":
        "akımı üreticisinin verdiği değerdir. Endüktansını üretici vermiyor: akımın yaklaşık 5 ms'de yükselip inmesi bir tahmindir, burada da hemen hareket eder",
    "{ref} has been held open for more than 10 seconds. A lock like this is made for 1 to 10 seconds at a time and gets hot after that: let it go as soon as the door is open":
        "{ref} 10 saniyeden uzun süredir açık tutuluyor. Böyle bir kilit bir seferde 1 ile 10 saniye arası çalışmak için yapılır, sonrasında ısınır: kapı açılır açılmaz bırakın",
    "unlocked":
        "kilit açık",
    "open, water runs":
        "açık, su akıyor",
    "shut, no water runs":
        "kapalı, su akmıyor",
    "it goes from the time it is now, which spares you setting it: a new one starts at 1 January 2000. It says that it has lost its power until a program sets it":
        "şu anki saatten başlar, ayarlamanıza gerek kalmaz: yenisi 1 Ocak 2000'den başlar. Bir program ayarlayana kadar gücünün kesildiğini bildirir",
    "Sends {letter} to {ref} from the phone, and again for as long as you hold it.":
        "Telefondan {ref} modülüne {letter} gönderir, basılı tuttuğunuz sürece yineler.",
    "what you set is the hot end of its wires. It measures only between two questions and needs about 0.2 s for it: a program that asks more often is told the old value again":
        "ayarladığınız, tellerinin sıcak ucudur. Yalnızca iki soru arasında ölçer ve bunun için yaklaşık 0,2 s ister: daha sık soran programa eski değeri yeniden söyler",
    "Its thermocouple is connected": "Termokuplu bağlı",
    "turn it and tip it over under Controls. It counts as calibrated from the start, where a real one has to be moved about for a while first, and swapping its axes in the program does nothing here":
        "Kumandalar'dan çevirin ve eğin. Baştan ayarlanmış sayılır; gerçeğini önce bir süre hareket ettirmek gerekir. Programda eksenlerini değiştirmenin burada etkisi yoktur",
    "connect its electrodes under Controls, and set how fast the heart beats. The shape of a beat is a usual one, a millivolt high at the skin, with no noise and no muscle in it":
        "elektrotlarını Kumandalar'dan bağlayın ve kalbin ne hızla attığını ayarlayın. Atışın biçimi olağan bir atıştır: deride bir milivolt yüksekliğinde, gürültüsüz ve kas kıpırtısız",
    "Its electrodes are on the skin": "Elektrotları deride",
    "{ref} is not joined to the rest of {pin} on the board: a wire is missing":
        "{ref} kartta {pin} netinin kalanına bağlı değil: bir kablo eksik",
    "Not wired on the board yet: {pin}": "Kartta henüz kablolanmamış: {pin}",
    "{ref} is not heard: {pin} holds the MISO wire even when nobody asks it. Use one of the two, or a card module that lets go of that wire":
        "{ref} duyulmuyor: {pin}, kimse sormasa da MISO hattını tutuyor. İkisinden yalnız birini ya da hattı bırakan bir kart modülü kullanın",
    "Sends {letter} to {ref} from the phone.": "Telefondan {ref} modülüne {letter} gönderir.",
    "Joined on the board, but not in the circuit: {pin}": "Devrede ayrı, ama kartta birleşmiş: {pin}",
    "its first chip is the one on the right, where DIN is; in each the first row is on top and the highest bit on the left": "ilk çipi, DIN'in olduğu sağ uçtaki matristir; her birinde ilk satır en üstte, en yüksek bit soldadır",
    "taken as a 40 mm fan of 5 V: 0.10 A, and up to 0.30 A as it starts": "5 V'luk 40 mm bir fan sayıldı: 0,10 A, kalkarken en çok 0,30 A",
    "taken as a 40 mm fan of 12 V: 0.07 A, and up to 0.09 A as it starts": "12 V'luk 40 mm bir fan sayıldı: 0,07 A, kalkarken en çok 0,09 A",
    "taken as a 10 mm coin motor: 60 mA at 3 V": "10 mm'lik bozuk para tipi motor sayıldı: 3 V'ta 60 mA",
    "taken as a small pump that lies in the water: 120 mA at 3 V, and made for 6 V at most": "suyun içinde duran küçük bir pompa sayıldı: 3 V'ta 120 mA, en çok 6 V'a dayanır",
    "{ref} gets {volts:.1f} V and stands still: it is made for {limit:.1f} V or more": "{ref} {volts:.1f} V alıyor ve dönmüyor: en az {limit:.1f} V için yapılmış",
    "shaking": "titriyor",
    "pumping": "su pompalıyor",
    "{ref} is an SH1106 and the program writes to it as to an SSD1306, all its rows in one go: it wants the page address before each row, as U8g2 and Adafruit's SH110X library give it":
        "{ref} bir SH1106, programsa ona SSD1306 gibi, bütün satırlarını tek seferde yazıyor: her satırdan önce sayfa adresini ister; U8g2 ve Adafruit'in SH110X kitaplığı bunu yapar",
    "its own chip is not simulated: an Arduino's runs the same ready program in its place, on the same pins and at its voltage. Its speed and its radio are not shown":
        "kendi işlemcisi simüle edilmiyor: aynı hazır programı, aynı bacaklarda ve kendi geriliminde, yerine bir Arduino işlemcisi çalıştırıyor. Hızı ve kablosuz bağlantısı gösterilmiyor",
    "it is on while its SIG is high, which also lights its LED; what its screw terminals switch is not on this board":
        "SIG girişi HIGH olduğu sürece açıktır, bu sırada LED'i de yanar; vidalı klemenslerinin açıp kapattığı şey bu kartta değildir",
    "{ref} gets only {volts:.1f} V on its SIG, and its MOSFET is made for 10: it may hardly turn its load on. Give it 5 V, or take a module with a logic-level MOSFET":
        "{ref} SIG girişinde yalnızca {volts:.1f} V alıyor, MOSFET'i ise 10 V için yapılmış: yükünü zar zor açabilir. 5 V verin ya da mantık seviyesinde çalışan MOSFET'li bir modül kullanın",
    "{ref} and {pin} cannot understand each other: their grounds are not joined": (
        "{ref} ile {pin} birbirini anlayamıyor: toprakları birbirine bağlı değil"
    ),
    "Ticked: slid to ON": "İşaretliler ON tarafında",
    "{ref}'s {pin} gives a signal, but the program drives that wire itself: two wires may have changed places, or two pin numbers in the program": (
        "{ref} parçasının {pin} pini sinyal verir, ama o kabloyu program da sürüyor: iki kablo ya da programdaki iki pin numarası yer değiştirmiş olabilir"
    ),
    "{ref} gives nothing: it needs a capacitor from CAP+ to CAP-, about 10 uF with its + on CAP+":
        "{ref} bir şey vermiyor: CAP+ ile CAP- arasına, artısı CAP+ tarafında, 10 uF kadar bir kondansatör ister",
    "{ref} has its LV pin on ground with {volts:.1f} V on it, which can destroy it: leave LV open above {limit:.1f} V":
        "{ref} üzerinde {volts:.1f} V varken LV bacağı toprağa bağlı, bu onu bozabilir: {limit:.1f} V üstünde LV bacağını boş bırakın",
    "it gives a steady voltage here: the ripple its capacitors leave is not shown":
        "burada sabit bir gerilim verir: kondansatörlerinin bıraktığı dalgalanma gösterilmez",
    "{ref} is in backwards across {pin}: the current runs through it and past {pin}. Its band goes to the plus side": (
        "{ref}, {pin} üzerine ters takılmış: akım {pin} yerine diyottan geçiyor. "
        "Çizgili ucu artı tarafa gelir"),
    "{ref} is in backwards: it holds {volts:.1f} V, as any diode does, and not its own voltage. Its band goes to the plus side": (
        "{ref} ters takılmış: kendi gerilimini değil, sıradan bir diyot gibi {volts:.1f} V tutuyor. "
        "Çizgili ucu artı tarafa gelir"),
    "{ref}'s base takes {amps:.0f} mA: it needs a resistor in front of it, or a larger one": (
        "{ref} beyzinden {amps:.0f} mA geçiyor: önüne bir direnç gerekiyor, varsa daha büyüğü"),
    "{ref} pin {pin} only ever pulls its wire down, and nothing brings it up: join it to the supply through a resistor": (
        "{ref} {pin} pini hattını yalnızca aşağı çeker, yukarı kaldıran bir şey yok: "
        "bir dirençle beslemeye bağlayın"),
    "{ref} stays on: it switches {volts:.0f} V, and {pin} goes up to {limit:.1f} V only, which does not turn it off": (
        "{ref} hep açık kalıyor: {volts:.0f} V anahtarlıyor, {pin} ise en çok {limit:.1f} V veriyor, "
        "bu onu kapatmaya yetmez"),
    "{ref} pin {pin} is joined to nothing: it is what empties the capacitor, so the timer goes once and stops": (
        "{ref} {pin} pini hiçbir yere bağlı değil: kondansatörü boşaltan odur, bu yüzden zamanlayıcı "
        "bir kez çalışıp durur"),
    "{ref} has the supply on its {pin} leg and none on its input: its legs may be in another order than you took them for": (
        "{ref} beslemeyi girişinden değil, {pin} bacağından alıyor: bacak sırası sandığınızdan "
        "farklı olabilir"),
    "it hears a hum as loud as you set, and a clap when you press the button": "ayarladığınız yükseklikte bir uğultu, düğmeye bastığınızda da bir alkış duyar",
    "Clap": "Alkışla",
    "{pin} is fed by nothing: no battery, connector or regulator is joined to it, so what is on it has no power": (
        "{pin} hattını besleyen bir şey yok: ona ne pil, ne konnektör, ne de regülatör bağlı, "
        "bu yüzden üzerindeki parçalar güç almıyor"),
    "{ref} gives the same voltage however it is turned: its pin {pin} is joined to nothing": "{ref} nasıl çevrilirse çevrilsin aynı gerilimi verir: {pin} pini hiçbir yere bağlı değil",
    "{ref} gets no power: the supply is on its pin {pin} instead of its supply pin": "{ref} güç almıyor: besleme, besleme pini yerine {pin} pinine bağlı",
    "{ref} has no ground: the ground is on its pin {pin} instead of its ground pin": "{ref} toprağa bağlı değil: toprak, kendi pini yerine {pin} pinine bağlı",
    "{ref} cannot switch: what it is to switch is on its {pin}, where the signal should go": "{ref} anahtarlayamaz: süreceği yük {pin} ucuna bağlı, oysa oraya sinyal gelmeli",
    "{ref} never switches on: its {pin} is joined to the ground, and the signal goes to another of its legs": "{ref} hiç iletime geçmez: {pin} ucu toprağa bağlı, sinyal ise başka bir bacağına gidiyor",
    "{ref} is a PNP transistor, and an NPN one is wanted here: its emitter is on the ground": "{ref} bir PNP transistör, oysa burada NPN gerekli: emiteri toprağa bağlı",
    "{ref} is a P-channel MOSFET, and an N-channel one is wanted here: its source is on the ground": "{ref} bir P kanallı MOSFET, oysa burada N kanallı gerekli: source ucu toprağa bağlı",
    "Changes the circuit, and the simulation starts again. Ctrl+Z in the main window takes it back.": "Devreyi değiştirir ve simülasyon yeniden başlar. Ana penceredeki Ctrl+Z geri alır.",
    "Distance": "Uzaklık",
    "it measures the distance you set": "ayarladığınız uzaklığı ölçer",
    "How far away what is in front of it stands.": "Önündeki cismin ne kadar uzakta olduğu.",
    "it gives the voltage of the temperature you set": "ayarladığınız sıcaklığın gerilimini verir",
    "its resistance follows the temperature you set": "direnci ayarladığınız sıcaklığa göre değişir",
    "its contact pins have no names, so only the coil is simulated": "kontak pinlerinin adı yok, yalnızca bobini simüle ediliyor",
    "taken as a plain resistance": "düz bir direnç sayıldı",
    "never blows in the simulation": "simülasyonda hiç atmaz",
    "{ref} carries {amps:.0f} mA; an LED is made for {limit:.0f} mA at most": "{ref} üzerinden {amps:.0f} mA geçiyor; bir LED en çok {limit:.0f} mA için yapılmıştır",
    "{ref} has {volts:.1f} V across it backwards and has not lit: check which way round it is": "{ref} üzerinde ters yönde {volts:.1f} V var ve hiç yanmadı: yönünü denetleyin",
    "{ref} has {volts:.1f} V across it backwards; an LED takes about 5 V": "{ref} üzerinde ters yönde {volts:.1f} V var; bir LED yaklaşık 5 V'a dayanır",
    "{ref} carries {amps:.0f} mA; it is rated for {limit:.0f} mA": "{ref} üzerinden {amps:.0f} mA geçiyor; sınırı {limit:.0f} mA",
    "{ref} turns {watts:.2f} W into heat; it is made for {limit:.2f} W": "{ref} {watts:.2f} W ısı üretiyor; {limit:.2f} W için yapılmıştır",
    "{ref} is charged backwards, {volts:.1f} V the wrong way round": "{ref} ters şarj oluyor, {volts:.1f} V ters yönde",
    "{ref} has {volts:.1f} V on it and is rated for {limit:.0f} V": "{ref} üzerinde {volts:.1f} V var, sınırı {limit:.0f} V",
    "{ref} has {volts:.0f} V across it and breaks down; it is rated for {limit:.0f} V": "{ref} üzerinde {volts:.0f} V var ve delinmeye giriyor; sınırı {limit:.0f} V",
    "{ref} has {volts:.0f} V on its gate; most take {limit:.0f} V": "{ref} kapısında {volts:.0f} V var; çoğu {limit:.0f} V'a dayanır",
    "{ref} gets {volts:.1f} V and needs {limit:.1f} V to hold its output": "{ref} girişine {volts:.1f} V geliyor; çıkışını tutması için {limit:.1f} V gerekir",
    "{ref} makes {limit:.1f} V and has {volts:.1f} V on its output: another supply is joined there": "{ref} {limit:.1f} V verir ama çıkışında {volts:.1f} V var: oraya başka bir besleme bağlı",
    "{ref} runs backwards and hardly amplifies: check that its collector and emitter are not swapped": "{ref} ters çalışıyor ve neredeyse hiç yükseltmiyor: kollektörü ile emiteri yer değiştirmiş olabilir, denetleyin",
    "{ref} conducts while it is off, through the diode inside it: check that its drain and source are not swapped": "{ref} kapalıyken de içindeki diyottan iletiyor: drain ile source yer değiştirmiş olabilir, denetleyin",
    "{ref} is at its current limit, {limit:.0f} mA": "{ref} akım sınırında, {limit:.0f} mA",
    "{ref} is supplied with {volts:.1f} V; it takes {limit:.1f} V at most": "{ref} beslemesi {volts:.1f} V; en çok {limit:.1f} V'a dayanır",
    "{ref} is supplied backwards, {volts:.1f} V the wrong way round": "{ref} ters besleniyor, {volts:.1f} V ters yönde",
    "{ref}'s coil has {volts:.1f} V on it; it is made for {limit:.1f} V at most": "{ref} bobininde {volts:.1f} V var; en çok {limit:.1f} V için yapılmıştır",
    "The supply {ref} gives {amps:.0f} mA: look for a short circuit": "{ref} beslemesi {amps:.0f} mA veriyor: kısa devre arayın",
    "{ref} pin {pin} would have to give {amps:.0f} mA; most pins give {limit:.0f} mA": "{ref} {pin} pininin {amps:.0f} mA vermesi gerekir; çoğu pin {limit:.0f} mA verir",
    "{ref} pin {pin} is an input connected to nothing: a real one drifts": "{ref} {pin} pini hiçbir yere bağlı olmayan bir giriş: gerçeğinde gerilim gezinir",
    "Nothing powers this circuit: no battery, power connector or supply net was found": "Bu devreyi besleyen bir şey yok: pil, besleme konnektörü ya da besleme neti bulunamadı",
    "There is no ground net, so voltages are measured from the supply's minus": "Toprak neti yok, gerilimler beslemenin eksi ucuna göre ölçülüyor",
    "The simulation could not follow the circuit past this moment": "Simülasyon devreyi bu andan sonra izleyemedi",
    "lit": "yanıyor",
    "dark": "sönük",
    "conducting": "iletimde",
    "cut off": "kesimde",
    "fully on": "doyumda",
    "closed": "bağlı",
    "open": "ayrık",
    "pulled in": "çekili",
    "released": "bırakılmış",
    "output high": "çıkış yüksek",
    "output low": "çıkış düşük",
    "sounding": "ses veriyor",
    "silent": "sessiz",
    "no power": "beslemesiz",
    "regulating": "gerilimi tutuyor",
    "dropping out": "gerilimi tutamıyor",
    "breaking down": "delinmede",
    "Not driven": "Sürülmüyor",
    "Low": "Düşük",
    "High": "Yüksek",
    "Input with pull-up": "Pull-up'lı giriş",
    "Square wave": "Kare dalga",
    "Sine wave": "Sinüs",
    "{n} min": "{n} dk",
    "real time": "gerçek zamanlı",
    "{n}× faster": "{n}× hızlı",
    "{n}× slower": "{n}× yavaş",
    "Simulation": "Simülasyon",
    "Restart": "Yeniden Başlat",
    "Switch the board off and on again, with everything you set left as it is.": "Kartı kapatıp yeniden açın; ayarladıklarınız olduğu gibi kalır.",
    "Simulate": "Simüle edilen",
    "The board as it is wired": "Kart, kablolandığı gibi",
    "The circuit as it is drawn": "Devre, çizildiği gibi",
    "As wired, the current follows the solder and the wires on the board: a missing wire is open and a bridge is a short. As drawn, every net is connected.": "Kablolandığı gibi: akım karttaki lehimi ve telleri izler; eksik tel açık devre, lehim köprüsü kısa devredir. Çizildiği gibi: bütün netler bağlıdır.",
    "Time shown": "Gösterilen süre",
    "How much time the traces cover. A shorter time runs slower, so a fast signal can be seen.": "İzlerin kapsadığı süre. Süre kısaldıkça simülasyon yavaşlar, böylece hızlı sinyaller görülebilir.",
    "Warnings": "Uyarılar",
    "Warnings ({n})": "Uyarılar ({n})",
    "Not Simulated": "Simüle Edilmeyenler",
    "Not Simulated ({n})": "Simüle Edilmeyenler ({n})",
    "Simulated: {how}": "Simüle ediliyor: {how}",
    "Not simulated: {refs}. A voltage marked ? depends on them.": "Simüle edilmiyor: {refs}. ? işaretli gerilimler bunlara bağlı.",
    "A part that is not simulated is on this net, so its voltage may differ.": "Bu nette simüle edilmeyen bir parça var, gerilimi farklı olabilir.",
    "Tick a net below to see its trace": "İzini görmek için aşağıdan bir net işaretleyin",
    "Time": "Zaman",
    "What happens": "Ne oluyor",
    "Why": "Neden",
    "{time} per division": "Bölme başına {time}",
    "{time} · too fast for this time: choose a shorter one": "{time} · bu süre için fazla hızlı: daha kısa bir süre seçin",
    "assumed": "varsayıldı",
    "Nothing on the board says this voltage. Set the one you will use.": "Bu gerilim kartın hiçbir yerinde yazmıyor. Kullanacağınız gerilimi girin.",
    "Controls": "Kumandalar",
    "Play the Guitar": "Gitarı Çal",
    "Play It Through the Circuit": "Devreden Geçirip Çal",
    "The guitar by itself, to compare with.": "Karşılaştırmanız için gitarın kendi sesi.",
    "Works out what the circuit does to the guitar, which takes a few seconds, and plays it.": "Devrenin gitarı neye çevirdiğini hesaplar, bu birkaç saniye sürer, sonra çalar.",
    "A guitar made by the program is played into {into} and heard at {out}, with the controls as they are now.": "Programın ürettiği bir gitar sesi {into} jakına verilir ve {out} jakından dinlenir; kumandalar şu anki gibidir.",
    "This computer could not play the sound.": "Bu bilgisayar sesi çalamadı.",
    "This is the guitar by itself.": "Bu, gitarın kendi sesi.",
    "Playing the guitar through the circuit…": "Gitar devreden geçiriliyor…",
    "The simulation lost its way with this sound.": "Simülasyon bu sesi hesaplayamadı.",
    "Hardly anything comes out of {out}.": "{out} jakından neredeyse hiç ses çıkmıyor.",
    "Here both are played equally loud.": "Burada ikisi de aynı yükseklikte çalınır.",
    "The guitar comes out unchanged. Turn {switch} the other way and play it again.": "Gitar değişmeden çıkıyor. {switch} anahtarını öbür konuma alıp yeniden çalın.",
    "It comes out as loud as the guitar.": "Çıkıştaki ses gitarla aynı yükseklikte.",
    "It comes out {n} times louder than the guitar.": "Çıkıştaki ses gitardan {n} kat yüksek.",
    "It comes out {n} times quieter than the guitar.": "Çıkıştaki ses gitardan {n} kat alçak.",
    "Pins you set": "Elle ayarlanan pinler",
    "Hold down": "Basılı tutun",
    "Closed": "Kapalı (iletiyor)",
    "Joined to {pin}": "{pin} pinine bağlı",
    "How far the knob is turned.": "Düğmenin ne kadar çevrildiği.",
    "How bright it is.": "Ortamın ne kadar aydınlık olduğu.",
    "How warm it is.": "Ortamın ne kadar sıcak olduğu.",
    "Si&mulate…": "Si&mülasyon…",
    "Switch the board on: watch its LEDs and voltages, press its buttons, and see which parts would overheat. Parts with no model are listed.": "Kartı çalıştırın: LED'lerini ve gerilimlerini izleyin, butonlarına basın, hangi parçaların fazla ısınacağını görün. Modeli olmayan parçalar listelenir.",
    "load the program it runs, or set its pins by hand": "çalıştırdığı programı yükleyin ya da pinlerini elle ayarlayın",
    "no crystal on its clock pins, so it runs on its own 8 MHz": "saat pinlerinde kristal yok, kendi 8 MHz'iyle çalışıyor",
    "{ref} pin {pin} has {volts:.1f} V on it; it takes {limit:.1f} V at most": "{ref} {pin} pininde {volts:.1f} V var; en çok {limit:.1f} V'a dayanır",
    "{ref}'s program uses I2C: the bus works, but nothing on it answers": "{ref} programı I2C kullanıyor: hat çalışıyor ama üzerinde cevap veren bir şey yok",
    "{ref}'s program waits to be spoken to over SPI: only the other end of SPI is simulated": "{ref} programı SPI'da karşı taraftan gelecek saati bekliyor: SPI'ın yalnızca saati veren tarafı simüle ediliyor",
    "{ref}'s program counts pulses on a timer's clock pin, which is not simulated": "{ref} programı zamanlayıcının saat pinindeki darbeleri sayıyor; bu simüle edilmiyor",
    "{ref}'s program holds its timers' prescaler, which is not simulated": "{ref} programı zamanlayıcıların ön bölücüsünü durduruyor; bu simüle edilmiyor",
    "{ref}'s program runs a timer from its own crystal, which is not simulated": "{ref} programı bir zamanlayıcıyı kendi kristaliyle çalıştırıyor; bu simüle edilmiyor",
    "{ref}'s program uses the analog comparator, which is not simulated": "{ref} programı analog karşılaştırıcıyı kullanıyor; bu simüle edilmiyor",
    "{ref}'s program has the analog input started by a timer or a pin, which is not simulated": "{ref} programı analog okumayı bir zamanlayıcı ya da pinle başlatıyor; bu simüle edilmiyor",
    "{ref}'s program chose an analog reference the chip does not have": "{ref} programı çipte olmayan bir analog referans seçti",
    "{ref}'s program uses its serial port as SPI, which is not simulated": "{ref} programı seri portunu SPI olarak kullanıyor; bu simüle edilmiyor",
    "{ref}'s program waits for an EEPROM interrupt, which is not simulated": "{ref} programı EEPROM kesmesini bekliyor; bu simüle edilmiyor",
    "{ref}'s program writes to its own flash, which is not simulated": "{ref} programı kendi program belleğine yazıyor; bu simüle edilmiyor",
    "{ref}'s program ran past its own end into empty flash, and stopped": "{ref} programı kendi sonunu geçip boş belleğe girdi ve durdu",
    "{ref}'s program reached an instruction the chip does not have, and stopped": "{ref} programı çipte olmayan bir komuta geldi ve durdu",
    "{ref}'s program reached a processor register by its address, which is not simulated, and stopped": "{ref} programı bir işlemci yazmacına adresiyle ulaştı; bu simüle edilmiyor, program durdu",
    "{ref}'s program writes to its own flash, which is not simulated, and stopped": "{ref} programı kendi program belleğine yazıyor; bu simüle edilmiyor, program durdu",
    "running its program": "programını çalıştırıyor",
    "held in reset": "resette tutuluyor",
    "program stopped": "programı durdu",
    "{name} is not an Intel HEX file: line {line} cannot be read.": "{name} bir Intel HEX dosyası değil: {line}. satır okunamıyor.",
    "{name} is damaged: the checksum of line {line} is wrong.": "{name} bozuk: {line}. satırın sağlaması tutmuyor.",
    "{name} is for a bigger chip: line {line} is past the end of an ATmega328P's memory.": "{name} daha büyük bir çip için: {line}. satır ATmega328P belleğinin sonunu geçiyor.",
    "{name} has no program in it.": "{name} içinde program yok.",
    "Click to put a cursor here, and again for a second one: the time and the voltage between them are shown. A third click takes them away.": "Buraya imleç koymak için tıklayın, ikincisi için bir daha: aralarındaki süre ve gerilim farkı gösterilir. Üçüncü tıklama ikisini de kaldırır.",
    "Serial": "Seri Port",
    "Compiler": "Derleyici",
    "Save Traces…": "İzleri Kaydet…",
    "Save Traces": "İzleri Kaydet",
    "Save what the scope shows as a table (CSV): the time and each net's voltage.": "Osiloskopta görüneni tablo olarak kaydeder (CSV): zaman ve her netin gerilimi.",
    "What the program sends on its serial port": "Programın seri porttan gönderdikleri",
    "Text to send to the program": "Programa gönderilecek metin",
    "Send": "Gönder",
    "{time} · {n} % of real time": "{time} · gerçek hızın %{n} kadarı",
    "Point at a wire or a part to read it; click a wire to see its trace.": "Okumak için bir tele ya da parçaya gelin; izini görmek için tele tıklayın.",
    "Add a Battery": "Pil Ekle",
    "Put three AA cells, 4.5 V, on the schematic, to be joined to the circuit there.": "Şemaya üç AA pil (4,5 V) koyar; devreye orada bağlarsınız.",
    "No power reaches the board: {refs} is drawn, but not wired on it yet": "Karta güç ulaşmıyor: {refs} çizilmiş ama kartta henüz kablolanmamış",
    "No power reaches the board: {refs} are drawn, but not wired on it yet": "Karta güç ulaşmıyor: {refs} çizilmiş ama kartta henüz kablolanmamış",
    "{ref} is on the sheet. Click its +, then the pin it feeds; then the same for its −.": "{ref} şemaya kondu. Önce + ucuna, sonra beslediği pine tıklayın; − ucu için de aynısını yapın.",
    "{ref} does nothing: its pins are all joined to each other": "{ref} bir işe yaramıyor: bütün pinleri birbirine bağlı",
    "{ref} is always closed: its pins {pin} are one side of it inside. Use two in opposite corners": "{ref} hep kapalı duruyor: {pin} pinleri içeride aynı tarafın iki ucu. Çapraz köşelerdeki iki pini kullanın",
    "{ref} stays dark: it needs about {limit:.1f} V and gets {volts:.1f} V": "{ref} yanmıyor: yaklaşık {limit:.1f} V ister, {volts:.1f} V alıyor",
    "{pin} stay dark: one after the other they need about {limit:.1f} V and get {volts:.1f} V": "{pin} yanmıyor: arka arkaya bağlıyken toplam yaklaşık {limit:.1f} V isterler, {volts:.1f} V alıyorlar",
    "{ref} stays dark: {pin} beside it lights at {volts:.1f} V and it needs about {limit:.1f} V. Give each its own resistor": "{ref} yanmıyor: yanındaki {pin} {volts:.1f} V ile yanıyor, {ref} ise yaklaşık {limit:.1f} V ister. Her birine kendi direncini verin",
    "{ref}'s coil has {volts:.1f} V on it and does not pull in; it needs about {limit:.1f} V": "{ref} bobininde {volts:.1f} V var ve röle çekmiyor; yaklaşık {limit:.1f} V ister",
    "{ref} is silent: a passive buzzer needs a tone, and it has a steady {volts:.1f} V on it": "{ref} ses çıkarmıyor: pasif buzzer değişen bir sinyal ister, üzerinde ise sabit {volts:.1f} V var",
    "{ref} cannot work: its pin {pin} is joined to nothing": "{ref} çalışamaz: {pin} pini hiçbir yere bağlı değil",
    "{ref} gives nothing: its lead {pin} is joined to nothing": "{ref} güç vermiyor: {pin} ucu hiçbir yere bağlı değil",
    "{ref} pin {pin} is held by nothing while the button is open, and a real one drifts: join it to ground through about 10k": "{ref} {pin} pinini buton açıkken tutan bir şey yok, gerçeğinde gerilim gezinir: yaklaşık 10k ile toprağa bağlayın",
    "{ref} pin {pin} is held by nothing while the button is open, and a real one drifts: join it to the supply through about 10k": "{ref} {pin} pinini buton açıkken tutan bir şey yok, gerçeğinde gerilim gezinir: yaklaşık 10k ile beslemeye bağlayın",
    "Its knob": "Düğmesi",
    "Light on it": "Düşen ışık",
    "Its temperature": "Sıcaklığı",
    "Load on it": "Yükü",
    "{ref} is in backwards: its + is on the ground": "{ref} ters bağlı: + ucu toprakta",
    "{ref} stays dark: {pin} lets {amps:.2f} mA through, and an LED takes a few. Try a smaller resistor": "{ref} sönük kalıyor: {pin} yalnızca {amps:.2f} mA geçiriyor, LED birkaç mA ister. Daha küçük bir direnç deneyin",
    "{ref} does nothing: its pin {pin} is joined to nothing": "{ref} işe yaramıyor: {pin} pini hiçbir yere bağlı değil",
    "{ref} lets no power through to {pin}: check which way round it is": "{ref} şuraya güç geçirmiyor: {pin}. Diyotun yönünü denetleyin",
    "{ref} cannot light: its pin {pin} is joined to nothing": "{ref} yanamaz: {pin} pini hiçbir yere bağlı değil",
    "{ref} has the supply on its output and not on its input: check which way round it is": "{ref} beslemeyi girişinden değil, çıkışından alıyor: yönünü denetleyin",
    "Nothing to run yet": "Henüz çalıştırılacak bir şey yok",
    "Put a battery, a resistor and an LED on the schematic and join them. The circuit runs here as soon as it is drawn, before any board is built.": "Şemaya bir pil, bir direnç ve bir LED koyup birbirine bağlayın. Devre çizilir çizilmez, daha kart kurulmadan burada çalışır.",
    "Point at a hole or a part to read it; click a hole to see its trace.": "Okumak için bir deliğe ya da parçaya gelin; izini görmek için deliğe tıklayın.",
    "{power} on average": "ortalama {power}",
    "Blink Test": "Yakıp Söndür",
    "Blink test": "Yakıp söndürme denemesi",
    "See the board work before it has a program: every pin that turns something on goes on for half a second and off for half. Pins with a button or a sensor on them are left alone.": "Programı olmadan kartın çalıştığını görün: bir şeyi açan her pin yarım saniye açılır, yarım saniye kapanır. Üzerinde buton ya da sensör olan pinlere dokunulmaz.",
    "not simulated": "simüle edilmiyor",
    "Show current": "Akımı göster",
    "Colour the copper, or the drawing's wires, by voltage and show which way the current runs.": "Bakırı ya da şemadaki telleri gerilime göre renklendirir, akımın hangi yöne aktığını gösterir.",
    "{hole}: nothing is connected here": "{hole}: buraya bağlı bir şey yok",
    "Tables (*.csv);;All files (*)": "Tablolar (*.csv);;Tüm dosyalar (*)",
    "{name} could not be written: {why}": "{name} yazılamadı: {why}",
    "{name} could not be read: {why}": "{name} okunamadı: {why}",
    "Compiling the sketch…": "Taslak derleniyor…",
    "No program loaded": "Program yüklü değil",
    "Stop Compiling": "Derlemeyi Durdur",
    "Load Program…": "Program Yükle…",
    "Load Program": "Program Yükle",
    "A compiled program (.hex), or an Arduino sketch (.ino), which the Arduino IDE on this computer compiles.": "Derlenmiş bir program (.hex) ya da bir Arduino taslağı (.ino); taslağı bu bilgisayardaki Arduino IDE derler.",
    "Load Again": "Yeniden Yükle",
    "Read the file again after you have changed it.": "Dosyayı değiştirdikten sonra yeniden okur.",
    "Take Out": "Çıkar",
    "Run without the program and set its pins by hand.": "Programsız çalıştırın ve pinlerini elle ayarlayın.",
    "Programs (*.hex *.ino);;All files (*)": "Programlar (*.hex *.ino);;Tüm dosyalar (*)",
    "Programs": "Programlar",
    "Arduino IDE 2 was not found on this computer, so a sketch cannot be compiled here. In the IDE that has it choose Sketch ▸ Export Compiled Binary, and load the .hex it makes.": "Bu bilgisayarda Arduino IDE 2 bulunamadı, taslak burada derlenemiyor. IDE'nin kurulu olduğu yerde Sketch ▸ Export Compiled Binary komutunu seçin ve oluşan .hex dosyasını yükleyin.",
    "{name} did not compile: the Compiler tab says why.": "{name} derlenemedi: nedeni Derleyici sekmesinde.",
    "taken as a Mabuchi FA-130, a 3 V motor that takes 2.1 A held still": "Mabuchi FA-130 sayıldı: 3 V'luk, mili tutulunca 2,1 A çeken bir motor",
    "taken as a small 9 g servo, 0 to 180 degrees for pulses of 0.54 to 2.4 ms": "9 gramlık küçük bir servo sayıldı: 0,54–2,4 ms darbeler için 0–180 derece",
    "turning": "dönüyor",
    "standing still": "duruyor",
    "How hard its shaft is held back.": "Milinin ne kadar zorlandığı.",
    "{name} is cut short: its last line is missing. Copy or build it again.": "{name} yarım: son satırı eksik. Dosyayı yeniden kopyalayın ya da derleyin.",
}

CATALOGUES: Mapping[str, Mapping[str, str]] = {"tr": TURKISH, "zh": CHINESE}

_language = "en"


def set_language(language: str | None) -> str:
    """Choose the interface language, returning the one actually in force.

    ``None`` means "work it out": PERFBOARD_STUDIO_LANG first, then the system locale, then
    English. An unknown language falls back to English rather than failing, because a
    misspelled environment variable should not stop the application starting.
    """
    global _language
    wanted = (language or _detect() or "en").lower().split("_")[0].split("-")[0]
    _language = wanted if wanted in AVAILABLE else "en"
    return _language


def language() -> str:
    return _language


def _detect() -> str | None:
    from_env = os.environ.get("PERFBOARD_STUDIO_LANG")
    if from_env:
        return from_env
    import locale

    try:
        code, _encoding = locale.getlocale()
    except ValueError:  # pragma: no cover - malformed locale on the host
        return None
    return code


def hole_grid(cols: int, rows: int) -> str:
    """A board's size in holes, said the one way everywhere: "60 × 40 holes".

    A bare "60 × 40" beside a stock board's "5 x 7 cm" read as millimetres -- in the step
    bar, the status bar, the board question and the board strip alike.
    """
    return t("{cols} × {rows} holes").format(cols=cols, rows=rows)


def counted(count: int, one: str, many: str, **fields: object) -> str:
    """``one`` or ``many`` -- each already through ``t()``, so the catalogue scan sees both --
    with the count in it, and any other ``fields`` the sentence has. "3 part(s)" read like a
    machine. English needs the two forms; Turkish says the singular after a number, so its
    two entries are the same words."""
    return (one if count == 1 else many).format(count=count, **fields)


class _ChineseTemplate(str):
    """A Chinese string with fields, whose ``format`` is ``phrasebook.fill``: the space
    beside a field is dropped where the field's value is Chinese and so is the character
    on the other side of the space. Every call site fills a translated string with
    ``t(...).format(...)``, so the rule is kept here once rather than at each of them."""

    __slots__ = ()

    def format(self, /, *args: object, **kwargs: object) -> str:
        return fill(self, *args, **kwargs)


def t(text: str) -> str:
    """Translate one interface string, or return it unchanged.

    Deliberately falls through rather than marking a missing translation: a
    half-translated interface is usable, and a placeholder in the middle of a menu is
    not.
    """
    catalogue = CATALOGUES.get(_language)
    if catalogue is None:
        return text
    said = catalogue.get(text, text)
    return _ChineseTemplate(said) if catalogue is CHINESE and "{" in said else said


#: The access key a Chinese label carries behind its words, "删除(&D)": none of its own
#: characters is a key on the keyboard, so the letter is added rather than marked.
_ADDED_KEY = re.compile(r"\s*\(&\w\)")


def capitals(text: str) -> str:
    """``text`` in capitals, in the window's language: Turkish i is İ, and "Git" was "GIT"."""
    if _language == "tr":
        text = text.replace("i", "İ").replace("ı", "I")
    return text.upper()


def bare(label: str) -> str:
    """A menu label as a person reads it, for a place its access key does not work in.

    Taking the ampersand out is not enough in Chinese: it left the letter behind, and the
    wiring styles read "均衡(B)" in a list no key reaches.
    """
    text = _ADDED_KEY.sub("", label).replace("&&", "\0")
    return text.replace("&", "").replace("\0", "&")


__all__ = [
    "AVAILABLE", "CATALOGUES", "CHINESE", "TURKISH", "bare", "language", "set_language", "t",
]
