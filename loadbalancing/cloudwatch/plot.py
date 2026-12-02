import argparse
import json
from datetime import timedelta

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

from cw import aws, metric_data, parse_time, query, window  # noqa: E402

parser = argparse.ArgumentParser(description="Plot CloudWatch metrics (GetMetricData) with alarm states.")
parser.add_argument("--phases", default="cloudwatch/out/phases.json", help="phase file written by scenario.sh")
parser.add_argument("--minutes", type=float, default=10, help="window if there is no phase file")
parser.add_argument("--period", type=int, default=10)
parser.add_argument("--out", default="cloudwatch/out/metrics.png")
parser.add_argument("--error-threshold", type=float, default=5)
parser.add_argument("--latency-threshold", type=float, default=200)
args = parser.parse_args()

try:
    phases = json.load(open(args.phases, encoding="utf-8"))
except FileNotFoundError:
    phases = []
if phases:
    start = parse_time(phases[0]["start"]) - timedelta(seconds=30)
    end = parse_time(phases[-1]["end"]) + timedelta(seconds=90)
else:
    start, end = window(args.minutes)
start = start.replace(second=start.second // 10 * 10, microsecond=0)

p = args.period
queries = [
    query("requests", "Requests", "Sum", p),
    query("errors", "Errors", "Sum", p),
    query("errorrate", "ErrorRate", "Average", p),
    query("latavg", "Latency", "Average", p),
    query("latmax", "Latency", "Maximum", p),
    query("latsum", "Latency", "Sum", p),
    query("latcount", "Latency", "SampleCount", p),
] + [query(f"req_{i}", "Requests", "Sum", p, instance=i) for i in ("app1", "app2", "app3")]
series = metric_data(queries, start, end)


def alarm_intervals(name):
    history = aws("cloudwatch", "describe-alarm-history", "--alarm-name", name, "--history-item-type", "StateUpdate")
    changes = []
    for item in history.get("AlarmHistoryItems", []):
        data = json.loads(item["HistoryData"])
        # LocalStack stores the previous update time in Timestamp; the real evaluation time is queryDate.
        reason = data["newState"].get("stateReasonData") or {}
        when = reason.get("queryDate")
        when = parse_time(when.replace("+0000", "+00:00")) if when else parse_time(item["Timestamp"])
        changes.append((when, data["newState"]["stateValue"]))
    changes.sort()
    intervals, opened = [], None
    for ts, state in changes:
        if state == "ALARM" and opened is None:
            opened = ts
        elif state != "ALARM" and opened is not None:
            intervals.append((opened, ts))
            opened = None
    if opened is not None:
        intervals.append((opened, end))
    return [(a, b) for a, b in intervals if b >= start and a <= end]


error_alarm = alarm_intervals("reviews-high-error-rate")
latency_alarm = alarm_intervals("reviews-high-latency")


def xs(points):
    return [t for t, _ in points]


def ys(points, scale=1.0):
    return [v * scale for _, v in points]


fig, axes = plt.subplots(3, 1, figsize=(13, 10), sharex=True)
fig.suptitle("mini-eshop reviews: CloudWatch metrics (LocalStack), period %ds" % p, fontsize=13)

ax = axes[0]
ax.plot(xs(series["requests"]), ys(series["requests"], 1 / p), color="#0d6e73", lw=2, label="total req/s")
for i, color in zip(("app1", "app2", "app3"), ("#7aa6c2", "#c9a227", "#9b7bb8")):
    ax.plot(xs(series[f"req_{i}"]), ys(series[f"req_{i}"], 1 / p), color=color, lw=1, alpha=0.9, label=i)
ax.set_ylabel("requests / s")
ax.legend(loc="upper right", ncol=4, fontsize=9)

ax = axes[1]
ax.plot(xs(series["errorrate"]), ys(series["errorrate"]), color="#b3261e", lw=2, label="ErrorRate (avg, %)")
ax.axhline(args.error_threshold, color="#b3261e", ls="--", lw=1, label=f"alarm threshold {args.error_threshold:g}%")
for a, b in error_alarm:
    ax.axvspan(a, b, color="#b3261e", alpha=0.12)
ax.set_ylabel("5xx, %")
ax.legend(loc="upper right", fontsize=9)

ax = axes[2]
ax.plot(xs(series["latavg"]), ys(series["latavg"]), color="#1a232c", lw=2, label="Latency average, ms")
ax.plot(xs(series["latmax"]), ys(series["latmax"]), color="#526070", lw=1, ls=":", label="Latency maximum, ms")
ax.axhline(args.latency_threshold, color="#a5590a", ls="--", lw=1, label=f"alarm threshold {args.latency_threshold:g} ms")
for a, b in latency_alarm:
    ax.axvspan(a, b, color="#a5590a", alpha=0.15)
ax.set_ylabel("ms")
ax.set_yscale("log")
top = max(ys(series["latmax"]) + [args.latency_threshold])
ax.set_ylim(1, top * 2.5)
ax.legend(loc="upper right", fontsize=9)

for ax in axes:
    ax.grid(True, alpha=0.3)
    for ph in phases:
        ax.axvline(parse_time(ph["start"]), color="#888888", lw=0.8)
for ph in phases:
    a, b = parse_time(ph["start"]), parse_time(ph["end"])
    axes[0].text(a + (b - a) / 2, 1.02, ph["name"], transform=axes[0].get_xaxis_transform(),
                 ha="center", va="bottom", fontsize=9, color="#333333")
axes[2].xaxis.set_major_locator(mdates.MinuteLocator(tz=start.astimezone().tzinfo))
axes[2].xaxis.set_major_formatter(mdates.DateFormatter("%H:%M", tz=start.astimezone().tzinfo))
axes[2].set_xlabel("time (local); shaded = alarm in ALARM state")
fig.tight_layout()
fig.savefig(args.out, dpi=110)
print(f"saved {args.out}")

if phases:
    print(f"\n{'phase':<14}{'requests':>9}{'req/s':>8}{'errors':>8}{'error %':>9}{'avg ms':>8}{'max ms':>8}")
    def within(key, a, b):
        return [v for t, v in series[key] if a <= t < b]

    for ph in phases:
        a, b = parse_time(ph["start"]), parse_time(ph["end"])
        seconds = (b - a).total_seconds()
        req, err = sum(within("requests", a, b)), sum(within("errors", a, b))
        n, total = sum(within("latcount", a, b)), sum(within("latsum", a, b))
        mx = max(within("latmax", a, b), default=0)
        rate = 100 * err / req if req else 0
        avg = total / n if n else 0
        print(f"{ph['name']:<14}{req:>9.0f}{req / seconds:>8.1f}{err:>8.0f}{rate:>9.1f}{avg:>8.1f}{mx:>8.1f}")
    for name, intervals in (("reviews-high-error-rate", error_alarm), ("reviews-high-latency", latency_alarm)):
        for a, b in intervals:
            print(f"{name}: ALARM {a.astimezone():%H:%M:%S} - {b.astimezone():%H:%M:%S}")
