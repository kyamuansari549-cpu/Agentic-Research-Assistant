"""Fixed chart renderer with no executable input or arbitrary file paths."""

import base64
import io
import math
import re
from threading import Lock

from pydantic import BaseModel, ConfigDict, Field

from app.tools.evidence import numbers

_render_lock = Lock()


class Point(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    label: str = Field(min_length=1, max_length=32)
    value: float = Field(allow_inf_nan=False, ge=-1e12, le=1e12)
    source: str = Field(pattern=r"^S\d{1,2}$")


class Chart(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    title: str = Field(min_length=1, max_length=70)
    unit: str = Field(max_length=18)
    points: list[Point] = Field(min_length=2, max_length=8)


def render_chart(raw, evidence):
    if len(raw) > 4096:
        return None
    try:
        chart = Chart.model_validate_json(raw.strip().removeprefix("```json").removesuffix("```"))
    except ValueError:
        return None
    passages = {s["id"]: s["passage"] for s in evidence}
    labels = [p.label for p in chart.points]
    if len(set(labels)) != len(labels) or any(
        re.search(r"[\x00-\x1f$\\]", s) for s in [*labels, chart.title, chart.unit]
    ):
        return None
    lines = []
    for point in chart.points:
        passage = passages.get(point.source, "")
        if not any(
            math.isclose(point.value, float(n.rstrip("%")), rel_tol=0)
            and (chart.unit != "%" or n.endswith("%"))
            for n in numbers(passage)
        ):
            return None
        if point.label.casefold() not in passage.casefold():
            return None
        lines.append(f"{point.label} {point.value:g} {chart.unit} [{point.source}]")
    with _render_lock:
        from matplotlib.figure import Figure

        fig = Figure(figsize=(8, 4.5), layout="constrained")
        ax = fig.subplots()
        ax.barh(
            [f"{p.label} [{p.source}]" for p in chart.points],
            [p.value for p in chart.points],
            color="#37877c",
        )
        ax.set(title=chart.title, xlabel=chart.unit)
        buffer = io.BytesIO()
        fig.savefig(buffer, format="png", dpi=110)
    return "\n".join(lines), "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode(
        "ascii"
    )
