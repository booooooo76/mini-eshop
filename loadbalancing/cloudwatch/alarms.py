import json

from cw import aws, parse_time

alarms = aws("cloudwatch", "describe-alarms", "--alarm-name-prefix", "reviews-")["MetricAlarms"]
print("Current state:")
for a in alarms:
    print(f"  {a['AlarmName']:<26}{a['StateValue']:<19}{a['MetricName']} {a['Statistic']} "
          f"> {a['Threshold']:g} ({a['EvaluationPeriods']} x {a['Period']}s)")

print("\nState changes (time from stateReasonData.queryDate):")
rows = []
for a in alarms:
    history = aws("cloudwatch", "describe-alarm-history", "--alarm-name", a["AlarmName"], "--history-item-type", "StateUpdate")
    for item in history.get("AlarmHistoryItems", []):
        data = json.loads(item["HistoryData"])
        when = (data["newState"].get("stateReasonData") or {}).get("queryDate")
        when = parse_time(when.replace("+0000", "+00:00")) if when else parse_time(item["Timestamp"])
        points = (data["newState"].get("stateReasonData") or {}).get("recentDatapoints", [])
        rows.append((when, a["AlarmName"], data["oldState"]["stateValue"], data["newState"]["stateValue"],
                     ", ".join(f"{p:.1f}" for p in points[-2:])))
for when, name, old, new, points in sorted(rows):
    print(f"  {when.astimezone():%H:%M:%S}  {name:<26}{old:>17} -> {new:<6} last datapoints: {points or '-'}")

url = aws("sqs", "get-queue-url", "--queue-name", "reviews-alarms-inbox")["QueueUrl"]
messages = aws("sqs", "receive-message", "--queue-url", url, "--max-number-of-messages", "10",
               "--visibility-timeout", "0", "--wait-time-seconds", "1").get("Messages", [])
print(f"\nSNS notifications in SQS queue reviews-alarms-inbox ({len(messages)} shown, max 10):")
for m in messages:
    body = json.loads(m["Body"])
    alarm = json.loads(body["Message"])
    print(f"  {parse_time(alarm['StateChangeTime']).astimezone():%H:%M:%S}  {body['Subject']}")
