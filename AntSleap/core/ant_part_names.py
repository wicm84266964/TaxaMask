"""Standard ant mask labels. Existing project and model keys remain valid aliases."""

ANT_PART_NAMES = {
    "Head": "头部（Head）",
    "Mesosoma": "中躯（Mesosoma）",
    "Gaster": "腹膨部（Gaster）",
    "Petiole": "腹柄节（Petiole）",
    "Postpetiole": "后腹柄节（Postpetiole）",
    "Antenna": "触角（Antenna）",
    "Compound eye": "复眼（Compound eye）",
    "Mandible": "大颚（Mandible）",
    "Leg": "足（Leg）",
    "Tarsus": "跗节（Tarsus）",
    "Scape base": "触角柄节基部（Scape base）",
    "Coxa": "基节（Coxa）",
    "Pronotum": "前胸背板（Pronotum）",
}

ANT_PART_ENGLISH = {value: key for key, value in ANT_PART_NAMES.items()}
