"""Complaint text generation: >=15 phrasings per category, typos, abbreviations, noise.

Background phrasings deliberately avoid the vocabulary of scenario 1 (particles, residue,
translucent, grit, cloudy) so that scenario complaints are genuinely novel (AT-S1-01).
"""
from __future__ import annotations

import random

CATEGORIES = [
    "product_quality_deviation", "physical_defect", "packaging", "contamination",
    "infestation", "sensory", "weight_quantity", "process_related", "customer_specific",
]

# Proportions from TRD 14.1.
CATEGORY_MIX = {
    "physical_defect": 0.22, "packaging": 0.18, "sensory": 0.14, "contamination": 0.10,
    "weight_quantity": 0.09, "process_related": 0.11, "product_quality_deviation": 0.08,
    "infestation": 0.03, "customer_specific": 0.05,
}

PHRASES: dict[str, list[str]] = {
    "product_quality_deviation": [
        "Viscosity is well below the specification",
        "pH reading is out of specification for this lot",
        "Potency seems lower than the label claim",
        "Assay result from our lab is outside the agreed range",
        "Moisture content too high compared with the spec sheet",
        "Our incoming test shows the product does not meet specification",
        "Density is off compared with previous deliveries",
        "Active content below the minimum we require",
        "Brix reading is lower than normal for {product}",
        "Particle size distribution does not match the certificate",
        "Batch performs differently in our process than earlier ones",
        "Dissolution time is much longer than the data sheet says",
        "Certificate of analysis does not match our own results",
        "{product} failed our acceptance test on arrival",
        "Product consistency varies a lot between drums",
        "Measured values drift outside the tolerance band",
    ],
    "physical_defect": [
        "Several units arrived broken",
        "Cracked closure on a number of {product} units",
        "Chipped edges on the product",
        "Units are deformed and do not fit our line",
        "Scratches and burrs on the surface",
        "Handles snapped off when we opened the case",
        "Misshapen pieces found in the box",
        "Visible crack running along the body",
        "Rough edges that could cut the user",
        "Moulding flash on many pieces",
        "Parts do not fit together properly",
        "Crushed units in the middle layer",
        "Bent and warped items in the shipment",
        "Product surface is pitted and uneven",
        "Corners are chipped on about a third of the case",
        "Lid will not close because the rim is deformed",
    ],
    "packaging": [
        "Seal was torn when the pack arrived",
        "Carton crushed and the pouches inside are leaking",
        "Label is peeling off the pack",
        "Wrapper damaged on several {product} packs",
        "Pack dented in transit",
        "Outer box wet and collapsed",
        "Printing on the label is smudged and unreadable",
        "Shrink wrap split open on the pallet",
        "Inner liner not sealed properly",
        "Wrong label on the carton",
        "Tamper band missing on the bottles",
        "Pouch seal open at one corner",
        "Case was taped badly and burst open",
        "Barcode on the pack will not scan",
        "Pack swollen as if under pressure",
        "Pallet wrap missing and cartons tilted",
    ],
    "contamination": [
        "Found a hair in the pack",
        "Small plastic piece inside the product",
        "Black speck in the {product}",
        "Foreign fibre in the sachet",
        "Metal shaving found in the jar",
        "Wood splinter was in the bag",
        "Piece of paper stuck in the product",
        "Blue fragment that looks like a glove",
        "Dark spot on the product that we cannot identify",
        "Found a thread-like object in the pack",
        "Rubber like piece in the mix",
        "Dust and dirt visible inside the sachet",
        "Oil stain on the product and inside the liner",
        "Something hard in the product, broke a tooth nearly",
        "Strange foreign object in the container",
        "Colored flakes mixed in with the product",
    ],
    "infestation": [
        "Weevils found in the bag",
        "Moth larvae in the pack",
        "Live insects in the carton",
        "Webbing inside the sachet",
        "Tiny bugs crawling in the product",
        "Dead beetles at the bottom of the case",
        "Worms found when we opened the {product}",
        "Signs of insect activity in several packs",
        "Small holes in the pack and bugs inside",
        "Flour moths flying out of the carton",
        "Mites suspected in the product",
        "Larvae casings visible in the powder",
        "Infested pallet, many packs affected",
        "Insect found inside sealed pouch",
        "Droppings and webbing found in the case",
        "Crawling insects discovered at our warehouse in this delivery",
    ],
    "sensory": [
        "Strange smell on opening",
        "Product tastes bitter",
        "Colour looks off compared with the usual",
        "Rancid odour from the pack",
        "Taste is flat and stale",
        "Off flavour noticed by several people",
        "Smells of chemicals",
        "Colour is much darker than the sample",
        "Unpleasant aftertaste",
        "Odour like cardboard",
        "{product} smells musty",
        "Taste is sour, not as usual",
        "Product has faded and looks dull",
        "Smell is sharp and burnt",
        "Flavour is weaker than previous orders",
        "Sticky and clumped, feels wrong in the mouth",
    ],
    "weight_quantity": [
        "Pack underweight",
        "Fewer units than stated on the carton",
        "Bottle not filled to the line",
        "Short count in the case",
        "Net weight below label claim",
        "Only 18 pieces in a box marked 20",
        "Fill level is low in many {product} units",
        "Case is missing one inner pack",
        "Weight check on delivery shows a shortfall",
        "Sachets are lighter than they should be",
        "Quantity delivered does not match the packing list",
        "Pouches look under filled",
        "We counted fewer units than invoiced",
        "Bags weigh less than the declared amount",
        "Pallet is short by several cartons",
        "Volume in the bottles varies from low to full",
    ],
    "process_related": [
        "Cap loose and the bottle leaked",
        "Date code misprinted on the pack",
        "Mixing looks uneven, streaks in the product",
        "Torque on the caps seems low",
        "Wrong coding on the label",
        "Lot code is illegible on many units",
        "Fill and seal look inconsistent on {product}",
        "Heat seal is incomplete on some pouches",
        "Printed expiry date is wrong",
        "Closures are cross threaded",
        "Ink on the date code rubs off",
        "Some units missing the inner foil",
        "Uneven blend, one side much stronger",
        "Labels applied crooked and overlapping",
        "Weld on the pouch is weak and opens easily",
        "Capping looks inconsistent across the case",
    ],
    "customer_specific": [
        "Does not meet our agreed spec",
        "Not to our customer standard",
        "Specific requirement missed on this order",
        "Our own specification limit was exceeded",
        "Different from the approved sample",
        "We asked for the special pack format and received the standard one",
        "Order does not follow our supply agreement terms",
        "Documentation required by our contract is missing",
        "The version we approved is not what arrived",
        "Pack size not as per our purchase order",
        "Our quality agreement requires a lower limit",
        "Labelling does not follow our customer's template",
        "Delivered with the wrong customer artwork",
        "We need the certificate in our format, this is not acceptable",
        "Colour tolerance agreed with us was not respected",
        "Not what we specified for {product}",
    ],
}

ABBREVIATIONS = {
    "packaging": "pkg", "quantity": "qty", "approximately": "approx", "customer": "cust",
    "received": "rcvd", "units": "pcs", "specification": "spec", "product": "prod",
}

NOISE_STYLES = ("upper", "lower_nopunct", "shout", "fwd", "pls")


def _typo(rng: random.Random, word: str) -> str:
    if len(word) < 4:
        return word
    i = rng.randrange(1, len(word) - 1)
    kind = rng.randrange(3)
    if kind == 0:  # swap adjacent
        return word[:i] + word[i + 1] + word[i] + word[i + 2:]
    if kind == 1:  # drop a letter
        return word[:i] + word[i + 1:]
    return word[:i] + word[i] + word[i:]  # duplicate a letter


def make_text(rng: random.Random, category: str, product_name: str) -> str:
    base = rng.choice(PHRASES[category]).replace("{product}", product_name)
    words = base.split(" ")
    out = []
    for w in words:
        if rng.random() < 0.04:
            w = _typo(rng, w)
        elif rng.random() < 0.05 and w.lower() in ABBREVIATIONS:
            w = ABBREVIATIONS[w.lower()]
        out.append(w)
    text = " ".join(out)
    if rng.random() < 0.05:
        style = rng.choice(NOISE_STYLES)
        if style == "upper":
            text = text.upper()
        elif style == "lower_nopunct":
            text = text.lower().replace(",", "")
        elif style == "shout":
            text = text.upper() + "!!!"
        elif style == "fwd":
            text = "FWD: RE: " + text
        else:
            text = text + " pls help asap"
    return text
