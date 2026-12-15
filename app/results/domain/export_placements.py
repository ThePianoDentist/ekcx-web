"""Placement view and edits on an export CSV (finish order)."""

from __future__ import annotations

from dataclasses import dataclass
from io import StringIO
from typing import List

import pandas as pd

from app.results.domain.positions import classify_position, normalize_position_cell


class PlacementError(Exception):
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


@dataclass
class PlacementViewRow:
    """One scored row in display order."""

    index: int
    position_label: str
    outcome: str
    last_name: str
    first_name: str
    team: str
    _sort: tuple


def _df_to_csv(df: pd.DataFrame) -> str:
    buf = StringIO()
    df.to_csv(buf, index=False)
    return buf.getvalue()


def _finisher_position(df: pd.DataFrame, idx: int) -> int | None:
    pos_raw = df.at[idx, "Pos"]
    if classify_position(pos_raw) != "finished":
        return None
    text = normalize_position_cell(pos_raw)
    return int(text) if text.isdigit() else None


def _bump_finisher_positions(df: pd.DataFrame, from_position: int, delta: int) -> None:
    for idx in df.index:
        pos = _finisher_position(df, idx)
        if pos is not None and pos >= from_position:
            df.at[idx, "Pos"] = pos + delta


def _template_row(df: pd.DataFrame) -> dict:
    if df.empty:
        return {}
    sample = df.iloc[0].to_dict()
    for key in sample:
        val = sample[key]
        if pd.isna(val):
            sample[key] = ""
        else:
            sample[key] = val
    return sample


def csv_placement_rows(csv_text: str) -> List[PlacementViewRow]:
    df = pd.read_csv(StringIO(csv_text))
    rows: List[PlacementViewRow] = []
    for idx, row in df.iterrows():
        pos_raw = row.get("Pos", "")
        outcome = classify_position(pos_raw)
        label = normalize_position_cell(pos_raw) or outcome.upper()
        last = str(row.get("Last Name", "")) if pd.notna(row.get("Last Name")) else ""
        first = str(row.get("First Name", "")) if pd.notna(row.get("First Name")) else ""
        team = str(row.get("Team", "")).strip() if "Team" in df.columns and pd.notna(row.get("Team")) else ""
        if outcome == "finished":
            sort = (0, int(label))
        elif outcome == "dnf":
            sort = (1, idx)
            label = "DNF"
        elif outcome == "dns":
            sort = (2, idx)
            label = "DNS"
        else:
            sort = (3, idx)
        rows.append(
            PlacementViewRow(
                index=int(idx),
                position_label=label,
                outcome=outcome,
                last_name=last,
                first_name=first,
                team=team,
                _sort=sort,
            )
        )
    rows.sort(key=lambda item: item._sort)
    return rows


def remove_finisher_row(csv_text: str, row_index: int) -> str:
    df = pd.read_csv(StringIO(csv_text))
    if row_index not in df.index:
        raise PlacementError("That row was not found.")
    position = _finisher_position(df, row_index)
    if position is None:
        raise PlacementError("Only finishers with a numeric position can be removed here.")
    df = df.drop(index=row_index).reset_index(drop=True)
    for idx in df.index:
        pos = _finisher_position(df, idx)
        if pos is not None and pos > position:
            df.at[idx, "Pos"] = pos - 1
    return _df_to_csv(df)


def insert_finisher_at_position(
    csv_text: str,
    position: int,
    *,
    last_name: str,
    first_name: str,
    team: str,
) -> str:
    if position < 1:
        raise PlacementError("Position must be at least 1.")
    if not last_name.strip() and not first_name.strip():
        raise PlacementError("Enter a last or first name.")
    df = pd.read_csv(StringIO(csv_text))
    finisher_count = sum(1 for idx in df.index if _finisher_position(df, idx) is not None)
    if position > finisher_count + 1:
        raise PlacementError(
            f"Position must be between 1 and {finisher_count + 1} (one past the last finisher)."
        )
    _bump_finisher_positions(df, position, 1)
    new_row = _template_row(df)
    if not new_row and len(df.columns):
        new_row = {col: "" for col in df.columns}
    new_row["Pos"] = position
    new_row["Last Name"] = last_name.strip()
    new_row["First Name"] = first_name.strip()
    if "Team" in df.columns:
        new_row["Team"] = team.strip()
    df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)
    return _df_to_csv(df)