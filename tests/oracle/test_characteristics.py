"""Every card's printed characteristics against Scryfall: mana cost, mana value, colors, card types, the subtypes some
card in the pool reads, power/toughness, and evergreen keywords as the engine reads them off a permanent.

Engine reads, not engine data: mana value is the function the engine itself uses (Reckoner's Bargain's
black_cards._mana_value, Maelstrom Colossus' colorless_cards._mana_value), keywords are game.has_keyword / has_haste on a
real Permanent, P/T is permanent_power/permanent_toughness. A mismatch is a deviation unless it is one of the
owner-authorized ones in AUTHORIZED below; known unauthorized ones carry a deviation("D-xx") marker (they fail; REPORT.md).
"""
import re

import pytest

import game
from game.catalog import black_cards, colorless_cards
from game.cards import CardType, card_colors, card_subtypes, is_artifact
from game.effects.stats import has_haste
from oracle.harness import ORACLE, Game, seat

NAMES = sorted(game.CARD_DEFS)

# (card, characteristic) -> where the owner authorized the deviation.
AUTHORIZED = {
    ("Slippery Bogle", "mana_cost"): "multicolor_cards.py module docstring (2026-07-31): {G/U} modeled {G}",
    ("Slippery Bogle", "colors"): "same authorization: the hybrid's blue half is not represented",
    ("Abandon Attachments", "mana_cost"): "blue_cards.py (2026-07-31): {1}{U/R} modeled {1}{U}",
    ("Abandon Attachments", "colors"): "same authorization",
    ("Burning-Tree Emissary", "mana_cost"): "red_cards.py (2026-07-31): {R/G}{R/G} modeled {R}{R}",
    ("Burning-Tree Emissary", "colors"): "same authorization",
}

# (card, characteristic) -> REPORT.md deviation id; those tests fail until the engine is fixed.
KNOWN = {
    ("Masked Vandal", "subtypes"): "D-42",  # Changeling narrowed to Elf; owner withdrew the authorization 2026-12-23 (Q-02)
    ("Balustrade Spy", "pt"): "D-01",
    ("Gatecreeper Vine", "pt"): "D-01",
    ("Generous Ent", "pt"): "D-01",
    ("Lotleth Giant", "pt"): "D-01",
    ("Saruli Caretaker", "pt"): "D-01",
    ("Voldaren Epicure", "subtypes"): "D-02",
    ("Rooftop Percher", "subtypes"): "D-03",
    ("Sagu Wildling", "mana_cost"): "D-04",
    ("Sagu Wildling", "mana_value"): "D-04",
    ("Sagu Wildling", "types"): "D-04",
    ("Sagu Wildling", "pt"): "D-04",
    ("Sagu Wildling", "keywords"): "D-04",
    ("Sagu Wildling", "subtypes"): "D-04",
    ("Nyxborn Hydra", "types"): "D-05",
    ("Nyxborn Hydra", "keywords"): "D-07",
    ("Boulderbranch Golem", "types"): "D-08",
    ("Maelstrom Colossus", "types"): "D-08",
    ("Delver of Secrets", "subtypes"): "D-09",
    ("Gixian Infiltrator", "subtypes"): "D-09",
    ("Murmuring Mystic", "subtypes"): "D-09",
    ("Silhana Ledgewalker", "subtypes"): "D-09",
    ("Wooded Ridgeline", "subtypes"): "D-10",
}

# Creature/land subtypes some card in the pool reads (Rally's Humans, Breath Weapon's Dragons, the Elf counters,
# Writhing Chrysalis' Eldrazi, Fireblast/Lava Dart's Mountains, Snuff Out's Swamp, the Forest/Island cyclers and
# fetchers, Gatecreeper Vine's Gate, Tron). Subtypes nothing reads are checked separately (test_unread_subtypes).
READ_SUBTYPES = {"Human", "Dragon", "Elf", "Eldrazi", "Mountain", "Swamp", "Forest", "Island", "Gate"}
EVERGREEN = {"flying", "reach", "trample", "haste", "first strike", "hexproof", "defender", "deathtouch", "lifelink",
             "vigilance", "menace", "indestructible"}
TYPES = {"Artifact": CardType.ARTIFACT, "Creature": CardType.CREATURE, "Enchantment": CardType.ENCHANTMENT,
         "Instant": CardType.INSTANT, "Land": CardType.LAND, "Sorcery": CardType.SORCERY}


def _front(name):
    """The characteristics of the card as it sits in hand / library / graveyard: the front face for a DFC, the main
    (creature) half for an adventure/omen card."""
    rec = ORACLE[name]
    if "card_faces" in rec:
        f = rec["card_faces"][0]
        return {"mana_cost": f.get("mana_cost", ""), "type_line": f["type_line"], "power": f.get("power"),
                "toughness": f.get("toughness"), "oracle_text": f.get("oracle_text", ""), "colors": f.get("colors", rec.get("colors", [])),
                "cmc": rec["cmc"],
                # Scryfall lists keywords for the whole card; keep the ones this face's own text has (Delver's flying is
                # the back face's).
                "keywords": [k for k in rec.get("keywords", []) if k.lower() in f.get("oracle_text", "").lower()]}
    return rec


def _parse_cost(s):
    out = {}
    for sym in re.findall(r"\{([^}]+)\}", s or ""):
        if sym.isdigit():
            if int(sym):
                out["generic"] = out.get("generic", 0) + int(sym)
        elif sym == "X":
            continue  # X costs are separate cast modes in the engine (checked per card)
        else:
            out[sym] = out.get(sym, 0) + 1
    return out


def _params(field):
    out = []
    for n in NAMES:
        marks = []
        if (n, field) in KNOWN:
            marks.append(pytest.mark.deviation(KNOWN[(n, field)]))
        out.append(pytest.param(n, marks=marks, id=n))
    return out


def _skip_authorized(name, field):
    if (name, field) in AUTHORIZED:
        pytest.skip(f"authorized deviation: {AUTHORIZED[(name, field)]}")


@pytest.mark.parametrize("name", _params("mana_cost"))
def test_mana_cost(name):
    _skip_authorized(name, "mana_cost")
    cd = game.CARD_DEFS[name]
    assert (cd.cast_cost or {}) == _parse_cost(_front(name)["mana_cost"])


@pytest.mark.parametrize("name", _params("mana_value"))
def test_mana_value(name):
    cd = game.CARD_DEFS[name]
    want = _front(name)["cmc"]
    assert black_cards._mana_value(cd) == want
    assert colorless_cards._mana_value(cd.cast_cost or {}) == want


@pytest.mark.parametrize("name", _params("colors"))
def test_colors(name):
    _skip_authorized(name, "colors")
    assert card_colors(game.CARD_DEFS[name]) == set(_front(name)["colors"])


@pytest.mark.parametrize("name", _params("types"))
def test_card_types(name):
    cd = game.CARD_DEFS[name]
    line = _front(name)["type_line"].split("—")[0]
    want = {t for w, t in TYPES.items() if w in line.split()}
    have = {cd.card_type}
    if is_artifact(cd):
        have.add(CardType.ARTIFACT)
    if name == "Pinnacle Kill-Ship":
        want.discard(CardType.CREATURE)  # a Spacecraft is not a creature until 7+ charge counters (tested per card)
    assert have == want, f"type line {_front(name)['type_line']!r}"


@pytest.mark.parametrize("name", _params("subtypes"))
def test_read_subtypes(name):
    _skip_authorized(name, "subtypes")
    cd = game.CARD_DEFS[name]
    line = _front(name)["type_line"]
    printed = set(line.split("—")[1].split()) if "—" in line else set()
    if "Changeling" in (_front(name).get("keywords") or []):  # 702.73a: every creature type (land types are not)
        printed = set(READ_SUBTYPES) - {"Mountain", "Swamp", "Forest", "Island", "Gate"}
    assert {t for t in READ_SUBTYPES if _has_type(cd, t)} == printed & READ_SUBTYPES, f"type line {line!r}"


def _has_type(cd, subtype):
    """The engine's own type predicate if it has one (a Changeling is every creature type without listing them all),
    else membership in card_subtypes."""
    pred = getattr(game.cards, "has_creature_type", None)
    return (pred(cd, subtype) if pred is not None and subtype not in ("Mountain", "Swamp", "Forest", "Island", "Gate")
            else subtype in card_subtypes(cd))


@pytest.mark.parametrize("name", _params("pt"))
def test_power_toughness(name):
    f = _front(name)
    if f.get("power") is None or name == "Pinnacle Kill-Ship":
        return
    g = Game(me=seat(bf=[name]))
    p = g.perm(name)
    assert (g.power(p), g.toughness(p)) == (int(f["power"]), int(f["toughness"]))


@pytest.mark.parametrize("name", _params("keywords"))
def test_evergreen_keywords_on_the_permanent(name):
    """The evergreen keywords the printed card always has (not conditional grants like Goblin Tomb Raider's)."""
    cd = game.CARD_DEFS[name]
    f = _front(name)
    if cd.card_type is not CardType.CREATURE and not (f["type_line"].startswith("Artifact Land") or "Creature" in f["type_line"]):
        return
    if name == "Pinnacle Kill-Ship":
        return
    want = {k.lower() for k in (f.get("keywords") or [])} & EVERGREEN
    g = Game(me=seat(bf=[name]))
    p = g.perm(name)
    have = {k for k in EVERGREEN if g.has_kw(p, k.replace(" ", "_")) or g.has_kw(p, k)}
    if cd.extra.get("defender"):
        have.add("defender")
    if cd.extra.get("indestructible"):
        have.add("indestructible")
    if has_haste(g.state, p):
        have.add("haste")
    assert have == want


UNREAD_SUBTYPE_GAP = "D-06"


@pytest.mark.deviation(UNREAD_SUBTYPE_GAP)
def test_unread_subtypes():
    """Every printed subtype, including ones no pool card reads today (Imp, Wizard, Aura, Food, Clue, Lesson, ...)."""
    missing = {}
    for name in NAMES:
        line = _front(name)["type_line"]
        printed = set(line.split("—")[1].split()) if "—" in line else set()
        have = set(card_subtypes(game.CARD_DEFS[name]))
        if printed - have and (name, "subtypes") not in AUTHORIZED:
            missing[name] = sorted(printed - have)
    assert not missing, missing
