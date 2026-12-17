from io import StringIO

import pandas as pd

from app.results.domain.export_placements import (
    csv_placement_rows,
    insert_finisher_at_position,
    remove_finisher_row,
)

SAMPLE = (
    "Pos,Last Name,First Name,Team\n"
    "2,SMITH,Bob,RC\n"
    "1,JONES,Ann,VC\n"
    "DNF,BROWN,Sam,RC\n"
)


def test_csv_placement_rows_orders_finishers_by_position():
    rows = csv_placement_rows(SAMPLE)
    assert [row.position_label for row in rows[:2]] == ["1", "2"]
    assert rows[0].last_name == "JONES"
    assert rows[-1].position_label == "DNF"


def test_remove_finisher_renumbers_below():
    updated = remove_finisher_row(SAMPLE, 0)
    df = pd.read_csv(StringIO(updated))
    positions = sorted(int(row["Pos"]) for _, row in df.iterrows() if str(row["Pos"]).isdigit())
    assert positions == [1]
    assert len(df) == 2


def test_insert_finisher_shifts_down():
    updated = insert_finisher_at_position(
        SAMPLE,
        1,
        last_name="NEW",
        first_name="Rider",
        team="Club",
    )
    df = pd.read_csv(StringIO(updated))
    by_pos = {
        int(row["Pos"]): row
        for _, row in df.iterrows()
        if str(row["Pos"]).isdigit()
    }
    assert by_pos[1]["Last Name"] == "NEW"
    assert by_pos[2]["Last Name"] == "JONES"
    assert by_pos[3]["Last Name"] == "SMITH"