import argparse
import collections
import http.client
import statistics
import threading
import time
from urllib.parse import urlsplit

parser = argparse.ArgumentParser(description="Send HTTP requests and count which instance answered each one.")
parser.add_argument("--url", default="http://localhost:8090/reviews")
parser.add_argument("-n", "--requests", type=int, default=300, help="total requests (ignored with --duration)")
parser.add_argument("-c", "--concurrency", type=int, default=4)
parser.add_argument("--duration", type=float, default=0, help="run for N seconds instead of a fixed count")
parser.add_argument("--timeline", action="store_true", help="print one line per second")
parser.add_argument("--timeout", type=float, default=5)
parser.add_argument("--rps", type=float, default=0, help="limit to N requests per second in total (0 = as fast as possible)")
args = parser.parse_args()

url = urlsplit(args.url)
path = url.path + ("?" + url.query if url.query else "")
lock = threading.Lock()
by_instance = collections.Counter()
by_status = collections.Counter()
errors = collections.Counter()
latencies = []
per_second = collections.defaultdict(collections.Counter)
sent = 0
start = time.time()
next_slot = start


def one_request():
    t0 = time.time()
    conn = http.client.HTTPConnection(url.hostname, url.port or 80, timeout=args.timeout)
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        resp.read()
        return resp.status, resp.getheader("X-Instance-Id") or "?", time.time() - t0, None
    except Exception as error:
        return None, None, time.time() - t0, type(error).__name__
    finally:
        conn.close()


def worker():
    global sent, next_slot
    while True:
        with lock:
            if args.duration:
                if time.time() - start >= args.duration:
                    return
            elif sent >= args.requests:
                return
            sent += 1
            slot = 0
            if args.rps:
                slot = max(time.time(), next_slot)
                next_slot = slot + 1 / args.rps
        if slot:
            time.sleep(max(0.0, slot - time.time()))
            if args.duration and time.time() - start >= args.duration:
                return
        status, instance, latency, error = one_request()
        second = int(time.time() - start)
        with lock:
            latencies.append(latency)
            if error:
                errors[error] += 1
                per_second[second]["ERROR"] += 1
            else:
                by_status[status] += 1
                key = instance if status < 500 else f"{instance}:{status}"
                by_instance[key] += 1
                per_second[second][key] += 1


def print_timeline(stop):
    shown = 0
    while not stop.is_set() or shown < int(time.time() - start):
        time.sleep(0.2)
        now = int(time.time() - start)
        while shown < now:
            with lock:
                row = per_second.get(shown, collections.Counter())
                line = "  ".join(f"{k}={row[k]:>3}" for k in sorted(row))
            print(f"t={shown:>3}s  {line or '(no responses)'}", flush=True)
            shown += 1


threads = [threading.Thread(target=worker) for _ in range(args.concurrency)]
stop = threading.Event()
printer = threading.Thread(target=print_timeline, args=(stop,)) if args.timeline else None
if printer:
    printer.start()
for t in threads:
    t.start()
for t in threads:
    t.join()
elapsed = time.time() - start
stop.set()
if printer:
    printer.join()

total = sum(by_status.values()) + sum(errors.values())
print(f"\n{args.url}  requests={total}  concurrency={args.concurrency}  time={elapsed:.1f}s  rps={total / elapsed:.1f}")
print("by instance: " + ", ".join(
    f"{k}={v} ({100 * v / total:.1f}%)" for k, v in sorted(by_instance.items())))
print("by status:   " + (", ".join(f"{k}={v}" for k, v in sorted(by_status.items())) or "-"))
print("errors:      " + (", ".join(f"{k}={v}" for k, v in sorted(errors.items())) or "0"))
if latencies:
    ordered = sorted(latencies)
    p95 = ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]
    print(f"latency ms:  avg={1000 * statistics.mean(ordered):.1f}  p50={1000 * statistics.median(ordered):.1f}"
          f"  p95={1000 * p95:.1f}  max={1000 * ordered[-1]:.1f}")
