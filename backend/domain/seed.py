"""Install demonstration recipes, immutable probe traces and reference days."""
from psycopg.types.json import Jsonb

from domain.demo_probes import DEMO_BLEND, DEMO_ROASTER, references, seeded_traces
from domain.features import extract
from domain.reference import add_reference


def seed(conn):
    conn.execute("""
        INSERT INTO blends(code,display_name,base_origin,accent_origin,accent_percent)
        VALUES (%s,'木埠午后','云南普洱·日晒','危地马拉安提瓜·水洗',35),
               ('DOCK-17','码头试配','云南保山·水洗','哥伦比亚慧兰·水洗',25)
        ON CONFLICT DO NOTHING
        """, (DEMO_BLEND,),
    )
    for body in references():
        add_reference(conn, body, seed=True)
    operator = conn.execute("SELECT id FROM users WHERE username='operator'").fetchone()["id"]
    for sequence, (code, trace) in enumerate(seeded_traces().items(), start=1):
        conn.execute("""
            INSERT INTO roast_batches(code,blend_code,roaster,roasted_at,green_weight_g,registered_by)
            VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING
            """, (code, DEMO_BLEND, DEMO_ROASTER, f"2026-11-29T08:{10 * sequence}:00+08:00", 3600, operator)
        )
        conn.execute("""
            INSERT INTO roast_traces(batch_code,probe_file,first_crack_seconds,drop_seconds,drop_celsius,
                development_percent,final_rise_celsius_per_min,mean_exhaust_celsius,points,recorded_by)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING
            """, (code, trace.probe_file, trace.first_crack_seconds, *extract(trace).row(),
                  Jsonb([point.model_dump() for point in trace.points]), operator),
        )
