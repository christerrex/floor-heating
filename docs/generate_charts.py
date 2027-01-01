"""Draw the charts in the documentation from simulations of the real control code.

Run from the project folder: python -m docs.generate_charts
"""

from pathlib import Path
from xml.sax.saxutils import escape

from custom_components.smart_floor_heating.mixing import HeatingCurve
from custom_components.smart_floor_heating.predictor import PredictiveControl
from custom_components.smart_floor_heating.valve import ValveTravel
from tests.rooms import HOUR, ROOMS, Room, daily

IMAGES = Path(__file__).parent / "images"
STEP = 30
MIN_PHASE = 360
RAISE = 8 * 24 * HOUR  # When the target goes from 21 to 22 °C

WIDTH, LEFT, RIGHT = 800, 56, 24
PLOT = WIDTH - LEFT - RIGHT
STYLE = """
text { font: 13px system-ui, -apple-system, "Segoe UI", sans-serif; fill: #666666 }
.title { font-size: 17px; font-weight: 600; fill: #191919 }
.note { fill: #191919 }
.surface { fill: #ffffff } .ring { stroke: #ffffff }
.grid { stroke: #e7e7e7 } .axis { stroke: #c2c2c2 } .leader { stroke: #666666 }
.target { stroke: #666666; stroke-width: 1.5; stroke-dasharray: 6 4; fill: none }
.line { stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; fill: none }
.s1 { stroke: #257de0 } .s2 { stroke: #f47230 }
.o1 { stroke: #84b9f3 } .o2 { stroke: #257de0 } .o3 { stroke: #0f4a96 }
.f1 { fill: #257de0 } .f2 { fill: #f47230 } .track { fill: #efefef }
@media (prefers-color-scheme: dark) {
text { fill: #9c9c9c } .title, .note { fill: #efefef }
.surface { fill: #191919 } .ring { stroke: #191919 }
.grid { stroke: #303030 } .axis { stroke: #474747 }
.leader, .target { stroke: #9c9c9c }
.s1 { stroke: #338ced } .s2 { stroke: #e76624 }
.o1 { stroke: #1757ac } .o2 { stroke: #338ced } .o3 { stroke: #b6d5f8 }
.f1 { fill: #338ced } .f2 { fill: #e76624 } .track { fill: #303030 }
}
"""


def simulate(*, predictive):
    """Return samples of (seconds, room, predicted, target, valve commanded open)."""
    room = Room(*ROOMS["standard"])
    control = PredictiveControl(hysteresis=0.3, min_phase_seconds=MIN_PHASE)
    control.enabled = predictive
    travel = ValveTravel(180, 180, is_open=False)
    is_open, changed, samples = False, -HOUR, []
    for now in range(0, RAISE + 24 * HOUR, STEP):
        position = travel.position(now)
        room.step(STEP, position, daily(now))
        measured = round(room.air, 1)
        target = 22.0 if now >= RAISE else 21.0
        control.advance(now, position, measured, target=target)
        wanted = control.wants_heat(target, measured, is_open)
        if wanted != is_open and now - changed >= MIN_PHASE:
            is_open, changed = wanted, now
            travel.command(wanted, now)
        predicted = control.settles_at(room.air)
        samples.append((now, room.air, predicted, target, is_open))
    return samples


def openings(samples):
    """Return (start, end) of every period with the valve commanded open."""
    result, start = [], None
    for sample in samples:
        if sample[4] and start is None:
            start = sample[0]
        elif not sample[4] and start is not None:
            result.append((start, sample[0]))
            start = None
    if start is not None:
        result.append((start, samples[-1][0]))
    return result


class Chart:
    """A temperature plot with valve strips below it, on one time axis."""

    def __init__(self, title, subtitle, legend, span, temps, hours, strips):
        """Draw the frame; `span` is in seconds, `hours` are (offset, label)."""
        self.first, self.last = span
        self.low, self.high = temps
        self.top, self.bottom = 104, 344
        self.strips_top = self.bottom + 34
        axis = self.strips_top + 44 * strips - 6
        self.height = axis + 50
        self.items = [
            f'<rect class="surface" width="{WIDTH}" height="{self.height}" rx="8"/>'
        ]
        self.text(LEFT, 30, title, "title")
        self.text(LEFT, 52, subtitle)
        x = LEFT
        for style, name in legend:
            self.items.append(f'<path class="{style}" d="M{x} 75h22"/>')
            self.text(x + 29, 79, name)
            x += 29 + 7 * len(name) + 24
        count = round((self.high - self.low) / temps_step(temps))
        digits = 0 if temps_step(temps) >= 1 else 1
        for index in range(count + 1):
            temp = self.low + index * temps_step(temps)
            y = self.y(temp)
            self.items.append(f'<path class="grid" d="M{LEFT} {y:.1f}h{PLOT}"/>')
            self.text(LEFT - 8, y + 4, f"{temp:.{digits}f}", anchor="end")
        self.text(LEFT - 8, self.top - 10, "°C", anchor="end")
        for hour, label in hours:
            x = self.x(self.first + hour * HOUR)
            self.items.append(f'<path class="axis" d="M{x:.1f} {axis}v5"/>')
            self.text(x, axis + 20, label, anchor="middle")
        self.items.append(f'<path class="axis" d="M{LEFT} {axis}h{PLOT}"/>')
        self.axis = axis

    def x(self, seconds):
        return LEFT + PLOT * (seconds - self.first) / (self.last - self.first)

    def y(self, temp):
        share = (temp - self.low) / (self.high - self.low)
        return self.bottom - share * (self.bottom - self.top)

    def text(self, x, y, text, style="", anchor="start"):
        self.items.append(
            f'<text x="{x:.1f}" y="{y:.1f}" class="{style}" text-anchor="{anchor}">'
            f"{escape(text)}</text>"
        )

    def line(self, samples, column, style, every=2):
        points = " ".join(
            f"{self.x(sample[0]):.1f},{self.y(sample[column]):.1f}"
            for sample in samples[::every]
        )
        self.items.append(f'<polyline class="{style}" points="{points}"/>')

    def strip(self, index, samples, label, style):
        """Draw when the valve is open."""
        y = self.strips_top + 44 * index
        self.text(LEFT, y - 5, label)
        self.items.append(
            f'<rect class="track" x="{LEFT}" y="{y}" width="{PLOT}" height="16"/>'
        )
        for start, end in openings(samples):
            x = self.x(start)
            width = max(self.x(end) - x, 1)
            self.items.append(
                f'<rect class="{style}" x="{x:.1f}" y="{y}" '
                f'width="{width:.1f}" height="16"/>'
            )

    def mark(self, number, seconds, temp, style, dx, dy):
        """Put a numbered marker beside a point; the text below explains it."""
        x, y = self.x(seconds), self.y(temp)
        self.items.append(
            f'<path class="leader" d="M{x:.1f} {y:.1f}l{dx} {dy}"/>'
            f'<circle class="{style} ring" stroke-width="2" cx="{x:.1f}" '
            f'cy="{y:.1f}" r="5"/>'
            f'<circle class="surface leader" cx="{x + dx:.1f}" cy="{y + dy:.1f}" r="10"/>'
        )
        self.text(x + dx, y + dy + 4.5, str(number), "note", "middle")

    def save(self, name, axis_title, description):
        self.text(LEFT + PLOT / 2, self.axis + 40, axis_title, anchor="middle")
        body = "\n".join(self.items)
        (IMAGES / name).write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} '
            f'{self.height}" width="{WIDTH}" height="{self.height}" role="img">\n'
            f"<title>{escape(description)}</title>\n<style>{STYLE}</style>\n"
            f"{body}\n</svg>\n",
            encoding="utf-8",
        )


def temps_step(temps):
    """Return the distance between gridlines."""
    if temps[1] - temps[0] > 10:
        return 5
    return 0.5 if temps[1] - temps[0] > 1 else 0.1


def between(samples, first, last):
    """Return the samples in a time span."""
    return [sample for sample in samples if first <= sample[0] <= last]


def draw_curve():
    """Draw the heating curve for three slopes."""
    chart = Chart(
        "The heating curve",
        "Base 25 °C, desired indoor temperature 20 °C, highest water temperature 40 °C",
        [("line o3", "Slope 0.7"), ("line o2", "Slope 0.5"), ("line o1", "Slope 0.3")],
        (0, 40 * HOUR),
        (20, 45),
        [(20 - outdoor, str(outdoor)) for outdoor in range(20, -21, -5)],
        0,
    )
    limit = [(0, 40.0), (40 * HOUR, 40.0)]
    chart.line(limit, 1, "target", 1)
    chart.text(LEFT + 6, chart.y(40) - 7, "Highest water temperature, 40 °C")
    for slope, style in ((0.3, "o1"), (0.5, "o2"), (0.7, "o3")):
        curve = HeatingCurve(25, slope, 20, 40, 20)
        points = [
            ((20 - tenth / 10) * HOUR, curve.water(tenth / 10))
            for tenth in range(200, -201, -1)
        ]
        chart.line(points, 1, f"line {style}", 1)
    chart.save(
        "heating-curve.svg",
        "Outdoor temperature, °C",
        "The colder it is outdoors, the warmer the water, up to the limit.",
    )


def main():
    """Draw all charts and print the numbers used in the text."""
    IMAGES.mkdir(exist_ok=True)
    draw_curve()
    predictive, fixed = simulate(predictive=True), simulate(predictive=False)
    note = "Simulated standard floor, around 0 °C outdoors"
    room, forecast, goal = "line s1", "line s2", "target"

    span = (RAISE - HOUR, RAISE + 8 * HOUR)
    hours = [(hour, str(hour - 1)) for hour in range(10)]
    part = between(predictive, *span)
    chart = Chart(
        "Raising the target from 21 to 22 °C",
        note,
        [(room, "Room temperature"), (forecast, "Predicted"), (goal, "Target")],
        span,
        (20.5, 22.5),
        hours,
        1,
    )
    chart.line(part, 3, goal, 1)
    chart.line(part, 2, forecast)
    chart.line(part, 1, room)
    chart.strip(0, part, "Valve open", "f1")
    at = {sample[0]: sample for sample in part}
    long = max(openings(part), key=lambda period: period[1] - period[0])
    arrived = next(s for s in part if s[0] > long[1] and s[1] >= 21.9)
    chart.mark(1, long[0], at[long[0]][1], "f1", -22, 34)
    chart.mark(2, long[1], at[long[1]][1], "f1", 26, 30)
    chart.mark(3, arrived[0], arrived[1], "f1", 20, 40)
    chart.save(
        "raised-target.svg",
        "Hours after the target was raised",
        "The valve closes as the predicted temperature approaches the target, "
        "well before the room does. The stored heat does the rest.",
    )
    for name, sample in (("open", at[long[0]]), ("close", at[long[1]]), ("3", arrived)):
        print(name, round((sample[0] - RAISE) / 60), "min", sample[1:3])
    later = between(predictive, RAISE, span[1])
    print("peak predictive", max(sample[1] for sample in later))

    old = between(fixed, *span)
    chart = Chart(
        "The same change with and without prediction",
        note,
        [
            (room, "Predictive control"),
            (forecast, "Fixed hysteresis"),
            (goal, "Target"),
        ],
        span,
        (20.5, 23.0),
        hours,
        2,
    )
    chart.line(part, 3, goal, 1)
    chart.line(old, 1, forecast)
    chart.line(part, 1, room)
    chart.strip(0, part, "Valve open, predictive control", "f1")
    chart.strip(1, old, "Valve open, fixed hysteresis 0.3 °C", "f2")
    chart.save(
        "comparison.svg",
        "Hours after the target was raised",
        "With fixed hysteresis the valve closes too late and the room gets too warm. "
        "With predictive control the room stops at the target.",
    )
    print("peak fixed", max(s[1] for s in between(fixed, RAISE, span[1])))
    print("closes fixed", [(a - RAISE) / 60 for p in openings(old) for a in p])

    span = (7 * 24 * HOUR, 7 * 24 * HOUR + 12 * HOUR)
    part = between(predictive, *span)
    chart = Chart(
        "Holding a steady target",
        f"{note}. Note the enlarged temperature scale",
        [(room, "Room temperature"), (goal, "Target")],
        span,
        (20.7, 21.3),
        [(hour, str(hour)) for hour in range(0, 13, 2)],
        1,
    )
    chart.line(part, 3, goal, 1)
    chart.line(part, 1, room)
    chart.strip(0, part, "Valve open", "f1")
    chart.save(
        "steady-target.svg",
        "Hours",
        "Many short valve openings keep the room close to the target.",
    )
    temps = [sample[1] for sample in part]
    share = sum(sample[4] for sample in part) / len(part)
    print("steady", min(temps), max(temps), len(openings(part)), share)


if __name__ == "__main__":
    main()
