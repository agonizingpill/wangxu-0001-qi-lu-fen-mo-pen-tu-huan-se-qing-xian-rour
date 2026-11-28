"""Set up the Vela booth and reference coupons without replacing recorded work."""
from domain.calibration_history import samples


def seed(conn):
    conn.execute(
        """
        INSERT INTO coating_lines(code,booth,mounted_color) VALUES
            ('LINE-V7','Vela 车间南侧喷房','graphite'), ('LINE-V8','Vela 车间北侧喷房','teal')
        ON CONFLICT (code) DO NOTHING
        """
    )
    rows = list(samples())
    furnace_codes = sorted({row[1] for row in rows})
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO furnace_lots(code) VALUES (%s) ON CONFLICT (code) DO NOTHING",
            [(code,) for code in furnace_codes],
        )
        cursor.executemany(
            """
            INSERT INTO pigment_history(sample_id,furnace_code,previous_color,target_color,purge_seconds,
                specks,color_delta,residue_mg,contaminated)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (sample_id) DO NOTHING
            """,
            rows,
        )
