import argparse

from cw import metric_statistics, window

parser = argparse.ArgumentParser(description="Requests, error rate and latency per interval from CloudWatch (GetMetricStatistics).")
parser.add_argument("--minutes", type=float, default=5, help="look back N minutes (default 5)")
parser.add_argument("--start", help="ISO start time, overrides --minutes")
parser.add_argument("--end", help="ISO end time (default now)")
parser.add_argument("--period", type=int, default=60, help="interval length in seconds (default 60)")
parser.add_argument("--instance", help="app1, app2 or app3 (default: whole service)")
args = parser.parse_args()

start, end = window(args.minutes, args.start, args.end)
requests = metric_statistics("Requests", ["Sum"], start, end, args.period, args.instance)
errors = metric_statistics("Errors", ["Sum"], start, end, args.period, args.instance)
latency = metric_statistics("Latency", ["Average", "Maximum", "SampleCount", "Sum"], start, end, args.period, args.instance)

scope = args.instance or "service"
print(f"CloudWatch MiniEshop/Reviews, {scope}, period {args.period}s, {start:%H:%M:%S}-{end:%H:%M:%S} UTC")
print(f"{'interval':<10}{'requests':>10}{'req/s':>9}{'errors':>9}{'error %':>9}{'avg ms':>9}{'max ms':>9}")
total_req = total_err = latency_sum = latency_count = 0
latency_max = 0.0
for ts in sorted(requests):
    req = requests[ts]["Sum"]
    err = errors.get(ts, {}).get("Sum", 0)
    lat = latency.get(ts)
    avg = f"{lat['Average']:.1f}" if lat else "-"
    mx = f"{lat['Maximum']:.1f}" if lat else "-"
    rate = f"{100 * err / req:.1f}" if req else "-"
    print(f"{ts.astimezone():%H:%M:%S}  {req:>10.0f}{req / args.period:>9.1f}{err:>9.0f}{rate:>9}{avg:>9}{mx:>9}")
    total_req += req
    total_err += err
    if lat:
        latency_sum += lat["Sum"]
        latency_count += lat["SampleCount"]
        latency_max = max(latency_max, lat["Maximum"])

seconds = (end - start).total_seconds()
print("-" * 65)
print(f"total requests:  {total_req:.0f}  ({total_req / seconds:.1f} req/s over {seconds:.0f}s)")
print(f"error rate:      {100 * total_err / total_req:.2f}% ({total_err:.0f} errors)" if total_req else "error rate:      - (no requests)")
print(f"avg latency:     {latency_sum / latency_count:.1f} ms (max {latency_max:.1f} ms)" if latency_count else "avg latency:     -")
