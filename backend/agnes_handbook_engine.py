"""Independent, beginner-friendly crop handbook engine for Agnes AI."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG_FILE = ROOT / "data" / "handbook_crop_catalog.json"

STAGES = [
    {
        "stage": "1. Before you start",
        "guidance": [
            "Learn about the crop and choose a variety recommended for your area.",
            "Check whether your soil and weather are suitable for this crop.",
            "Get your soil tested before deciding which fertilisers to use.",
            "Make sure you have enough water and labour for the growing season."
        ]
    },
    {
        "stage": "2. Prepare your field",
        "guidance": [
            "Remove unwanted weeds and prepare the field.",
            "Break large soil clumps and prepare a suitable seedbed.",
            "Make sure extra rainwater can drain away where needed.",
            "Use well-rotted compost only when suitable for your crop and soil."
        ]
    },
    {
        "stage": "3. Choose good seeds",
        "guidance": [
            "Buy healthy, good-quality seeds from a trusted seller.",
            "Choose a variety recommended for your location and season.",
            "Check the seed packet, expiry date and germination details.",
            "Do not use damaged, mouldy or poor-quality seeds."
        ]
    },
    {
        "stage": "4. Plant your crop",
        "guidance": [
            "Plant during the locally recommended season.",
            "Follow the correct distance between plants and rows.",
            "Do not plant too deep or too close together.",
            "If using seedlings, choose healthy ones and handle their roots gently."
        ]
    },
    {
        "stage": "5. Take care of young plants",
        "guidance": [
            "Check whether seeds have sprouted properly.",
            "Fill empty spaces where replanting is recommended.",
            "Remove weeds before they compete strongly with your crop.",
            "Look at your plants regularly for unusual changes."
        ]
    },
    {
        "stage": "6. Give water and nutrients",
        "guidance": [
            "Give water according to the crop, soil, weather and growth stage.",
            "Do not allow the field to stay too wet or too dry.",
            "Use your soil-test report to plan fertiliser needs.",
            "Do not guess fertiliser quantities. Follow local agricultural advice."
        ]
    },
    {
        "stage": "7. Check for pests and diseases",
        "guidance": [
            "Look at the leaves, stems, roots, flowers and fruits regularly.",
            "Watch for holes, spots, yellow leaves, insects or wilting.",
            "Take a clear photo if you notice something unusual.",
            "Do not spray chemicals before confirming the problem.",
            "Ask your local Krishi Vigyan Kendra (KVK) or agriculture officer for help."
        ]
    },
    {
        "stage": "8. Harvest and store",
        "guidance": [
            "Harvest when the crop is mature and ready.",
            "Use clean tools and handle the produce carefully.",
            "Keep damaged or diseased produce separate where appropriate.",
            "Dry and store the harvest in clean, suitable conditions.",
            "Follow local advice for grading, packing and selling."
        ]
    }
]

CROP_NOTES = {
    "Rice/Paddy": "Watch water levels, weeds, leaf colour and grain development.",
    "Wheat": "Watch for healthy plant growth, weeds, moisture and grain maturity.",
    "Maize": "Check the stems, leaves, flowering and development of the maize cobs.",
    "Tomato": "Watch flowering, fruit growth, leaf health and fruit damage.",
    "Potato": "Check plant growth, leaf health and the development of underground tubers.",
    "Onion": "Watch leaf health, bulb development and excess water around the roots.",
    "Cotton": "Check plant growth, flowers, cotton bolls and pest activity.",
    "Groundnut": "Watch plant growth, flowering, pegging and underground pod development.",
    "Finger Millet/Ragi": "Check early plant growth, weeds and grain maturity.",
    "Banana": "Watch leaf health, water supply and bunch development.",
    "Mango": "Watch flowering, fruit development and signs of fruit damage.",
    "Grapes": "Check vine growth, bunch development and leaf health.",
    "Coffee": "Watch shade, soil moisture, plant health and cherry development.",
    "Tea": "Monitor new leaf growth, plant health and regular plucking readiness.",
    "Coconut": "Check leaf health, water availability and nut development.",
    "Sugarcane": "Watch stem growth, weeds, moisture and crop maturity.",
    "Chickpea/Bengal Gram": "Check plant health, flowering and pod development.",
    "Pigeon Pea/Tur/Arhar": "Watch branching, flowering and pod development.",
    "Green Gram/Moong": "Check flowering, pod formation and signs of insect damage.",
    "Black Gram/Urad": "Watch plant growth, flowering and pod development.",
    "Mustard/Rapeseed": "Check flowering, pod formation and seed maturity.",
    "Sunflower": "Watch the flower head, seed development and leaf health.",
    "Turmeric": "Check leaf growth, soil moisture and underground rhizome development.",
    "Ginger": "Watch shoot growth, drainage and underground rhizome development.",
    "Garlic": "Check leaf health, bulb development and soil drainage.",
    "Chilli": "Watch flowering, fruit development and leaf health.",
    "Watermelon": "Check vine growth, fruit development and soil moisture."
}

CATEGORY_NOTES = {
    "Cereals & Millets": "Check plant growth, weeds, moisture and grain maturity.",
    "Pulses": "Watch flowering, pod formation and signs of insect damage.",
    "Oilseeds": "Check flowering, seed or pod development and crop maturity.",
    "Cash Crops & Fibre": "Monitor plant growth, water supply and the part of the plant harvested.",
    "Plantation Crops": "Check long-term plant health, shade, moisture and harvest development.",
    "Spices": "Watch leaf health, underground or above-ground harvest parts, and drainage.",
    "Vegetables": "Check leaves, flowers, fruits or underground vegetables regularly.",
    "Vegetables & Leafy Greens": "Watch leaf colour, new growth, water supply and harvest readiness.",
    "Fruits": "Monitor flowering, fruit growth, damage and ripeness."
}


def load_crop_profiles():
    """Read the separate handbook catalogue without changing app crop data."""
    with CATALOG_FILE.open("r", encoding="utf-8") as file:
        crops = json.load(file)

    if not isinstance(crops, list):
        raise ValueError("Handbook catalogue must contain a JSON list.")

    for crop in crops:
        if not isinstance(crop, dict) or not crop.get("crop_name"):
            raise ValueError("Every handbook entry must have a crop_name.")

    return crops


def get_crop_names():
    return [crop["crop_name"] for crop in load_crop_profiles()]


def get_crop_profile(crop_name):
    for crop in load_crop_profiles():
        if crop["crop_name"].casefold() == crop_name.casefold():
            return crop
    raise ValueError(f"Crop not found in handbook: {crop_name}")


def build_handbook(crop_name):
    crop = get_crop_profile(crop_name)
    name = crop["crop_name"]
    category = crop.get("category", "Other crops")

    note = CROP_NOTES.get(
        name,
        CATEGORY_NOTES.get(
            category,
            "Check plant health, water needs, growth and harvest readiness regularly."
        )
    )

    return {
        "crop_name": name,
        "category": category,
        "suitable_seasons": crop.get("seasons", []),
        "soil_ph_range": {
            "minimum": crop.get("min_ph"),
            "maximum": crop.get("max_ph")
        },
        "water_need": crop.get("water_need", "Depends on local conditions"),
        "crop_specific_note": note,
        "stages": STAGES,
        "validation_notice": (
            "This is a learning guide, not a guaranteed farming prescription. "
            "Planting dates, spacing, water and fertiliser needs vary by variety "
            "and location. Confirm important decisions with your local KVK "
            "or agricultural officer."
        )
    }


def ask_handbook(crop_name, question):
    handbook = build_handbook(crop_name)

    query_words = {
        word.strip(".,?!:;").casefold()
        for word in question.split()
        if len(word.strip(".,?!:;")) > 2
    }

    matches = []

    keyword_groups = {
        "water": ["water", "irrigation", "dry", "rain", "moisture"],
        "seed": ["seed", "seeds", "variety", "planting"],
        "soil": ["soil", "field", "land", "prepare"],
        "pest": ["pest", "insect", "disease", "spots", "leaves"],
        "harvest": ["harvest", "store", "storage", "mature"],
        "fertiliser": ["fertiliser", "fertilizer", "nutrient", "compost"]
    }

    expanded_words = set(query_words)
    for words in keyword_groups.values():
        if query_words.intersection(words):
            expanded_words.update(words)

    for stage in handbook["stages"]:
        for item in stage["guidance"]:
            words = set(item.casefold().split())
            score = len(expanded_words.intersection(words))
            if score:
                matches.append((score, stage["stage"], item))

    matches.sort(key=lambda result: result[0], reverse=True)

    if not matches:
        answer = (
            f"For {crop_name}: {handbook['crop_specific_note']} "
            "For more detailed local advice, contact your KVK."
        )
        sources = ["Agnes AI crop handbook"]
    else:
        answer = "\n".join(
            f"{stage}: {guidance}"
            for _, stage, guidance in matches[:5]
        )
        sources = ["Agnes AI crop handbook"]

    return {
        "answer": answer,
        "sources": sources,
        "notice": handbook["validation_notice"]
    }
