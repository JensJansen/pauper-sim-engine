"""R5: every card in the registry has had its record events audited.

AUDITED names every card whose code was read for what it records (each zone move, reveal, look, choice, target,
life change and payment reaches game.record, with the visibility the owner's rulings give it) when the memory record
was built (docs/PLAN.md section 4). A card added to game.registry.CARD_DEFS fails this test until its record events
are audited and its name is added here; a card removed fails until its name is taken out."""
from game import registry

AUDITED = [
    "Abandon Attachments", "Abundant Growth", "Agony Warp", "Alms of the Vein", "Ancestral Mask", "Ancient Stirrings",
    "Armadillo Cloak", "Ash Barrens", "Avenging Hunter", "Balustrade Spy", "Barrels of Blasting Jelly",
    "Blood Fountain", "Bojuka Bog", "Bonder's Ornament", "Boulderbranch Golem", "Brainstorm", "Bramble Wurm",
    "Breath Weapon", "Burning-Tree Emissary", "Candy Trail", "Cartouche of Solidarity", "Cast Down",
    "Chain Lightning", "Chromatic Star", "Cleansing Wildfire", "Clockwork Percussionist", "Conduit Pylons",
    "Contaminated Aquifer", "Counterspell", "Crop Rotation", "Cryptic Serpent", "Deem Inferior", "Deep Analysis",
    "Delver of Secrets", "Dispel", "Dread Return", "Drossforge Bridge", "End the Festivities", "Ethereal Armor",
    "Eviscerator's Insight", "Expedition Map", "Experimental Synthesizer", "Faithless Looting", "Fanatical Offering",
    "Fiery Temper", "Fireblast", "Forest", "Fyndhorn Elves", "Galvanic Blast", "Gatecreeper Vine", "Generous Ent",
    "Gingerbread Cabin", "Gixian Infiltrator", "Gladecover Scout", "Goblin Bushwhacker", "Goblin Tomb Raider",
    "Grab the Prize", "Great Furnace", "Gurmag Angler", "Guttersnipe", "Highway Robbery", "Ice Tunnel",
    "Ichor Wellspring", "Island", "Jagged Barrens", "Kitchen Imp", "Krark-Clan Shaman", "Land Grant", "Lava Dart",
    "Lead the Stampede", "Lembas", "Lightning Bolt", "Llanowar Elves", "Lotleth Giant", "Lotus Petal",
    "Lórien Revealed", "Maelstrom Colossus", "Makeshift Munitions", "Malevolent Rumble", "Masked Vandal",
    "Melded Moxite", "Mental Note", "Mesmeric Fiend", "Mistvault Bridge", "Mountain", "Murmuring Mystic",
    "Myr Enforcer", "Nihil Spellbomb", "Nyxborn Hydra", "Overgrown Battlement", "Pinnacle Kill-Ship", "Plains",
    "Ponder", "Priest of Titania", "Pulse of Murasa", "Quirion Ranger", "Rakdos Carnarium", "Rally at the Hornburg",
    "Ram Through", "Rancor", "Reckless Impulse", "Reckless Lackey", "Reckoner's Bargain", "Refurbished Familiar",
    "Relic of Progenitus", "Rooftop Percher", "Sagu Wildling", "Saruli Caretaker", "Seat of the Synod",
    "Sewer-veillance Cam", "Silhana Ledgewalker", "Silverbluff Bridge", "Slagwoods Bridge", "Sleep of the Dead",
    "Slippery Bogle", "Sneaky Snacker", "Snuff Out", "Spell Pierce", "Swamp", "Terminate", "Thought Scour",
    "Thoughtcast", "Timberwatch Elf", "Tocasia's Dig Site", "Tolarian Terror", "Toxin Analysis", "Twisted Landscape",
    "Unexpected Fangs", "Urza's Mine", "Urza's Power Plant", "Urza's Tower", "Utopia Sprawl", "Utrom Monitor",
    "Vampire's Kiss", "Vault of Whispers", "Voldaren Epicure", "Wall of Roots", "Wellwisher", "Winding Way",
    "Wooded Ridgeline", "Writhing Chrysalis",
]


def test_every_registered_card_has_had_its_record_events_audited():
    assert len(AUDITED) == len(set(AUDITED))
    assert set(AUDITED) == set(registry.CARD_DEFS), (
        f"not audited: {sorted(set(registry.CARD_DEFS) - set(AUDITED))}; "
        f"no longer registered: {sorted(set(AUDITED) - set(registry.CARD_DEFS))}")
