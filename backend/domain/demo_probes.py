"""Repeatable drum exports spanning independently labeled roast days."""
from datetime import date
from random import Random

from domain.contracts import CupClass, ReferenceIn, TraceIn

DEMO_BLEND = "BROWN-42"
DEMO_ROASTER = "drum-a"
DAYS = tuple(date(2026, 11, number) for number in (23, 24, 25, 26, 27))
CENTERS = {
    CupClass.UNDER: (555, 183.0, 525, 22.0, 184.0),
    CupClass.BALANCED: (632, 203.0, 534, 7.0, 205.0),
    CupClass.OVER: (718, 221.5, 544, 4.0, 226.0),
}


def probe(profile: CupClass, filename: str, jitter: Random | None = None):
    drop, temperature, crack, rise, exhaust = CENTERS[profile]
    if jitter is not None:
        drop += jitter.randint(-9, 9)
        crack += jitter.randint(-7, 7)
        temperature += jitter.uniform(-2.2, 2.2)
        rise += jitter.uniform(-1.0, 1.0)
        exhaust += jitter.uniform(-3.0, 3.0)
    final_interval = min(20, drop - crack - 1)
    return {
        "probe_file": filename,
        "first_crack_seconds": crack,
        "points": [
            {"seconds": 0, "bean_celsius": 143.2, "exhaust_celsius": 185.0},
            {"seconds": 72, "bean_celsius": 87.0, "exhaust_celsius": 160.0},
            {"seconds": 270, "bean_celsius": 148.0, "exhaust_celsius": exhaust - 6},
            {"seconds": crack, "bean_celsius": round(temperature - 11.0, 2), "exhaust_celsius": exhaust - 2},
            {"seconds": drop - final_interval, "bean_celsius": round(temperature - rise * final_interval / 60, 2),
             "exhaust_celsius": exhaust},
            {"seconds": drop, "bean_celsius": temperature, "exhaust_celsius": exhaust + 2},
        ],
    }


def references():
    random = Random(1325)
    for day in DAYS:
        for number, label in enumerate(CupClass, start=1):
            for replicate in range(1, 4):
                code = f"REF-{day.day}-{number}{replicate}"
                yield ReferenceIn(
                    reference_code=code, blend_code=DEMO_BLEND, roaster=DEMO_ROASTER, roast_day=day,
                    cup_class=label, **probe(label, f"{code.lower()}.csv", random),
                )


def seeded_traces():
    return {
        "BR-1129-01": TraceIn(**probe(CupClass.BALANCED, "br-1129-01-drum-a.csv")),
        "BR-1129-02": TraceIn(**probe(CupClass.OVER, "br-1129-02-drum-a.csv")),
    }
