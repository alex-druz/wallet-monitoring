# The same queries in AWS CloudWatch Logs Insights

In AWS the wallet would run in ECS or EKS and send the same JSON lines to **CloudWatch Logs** (one log group
per service, for example `/wallet/prod` and `/provider/prod`). Logs Insights finds the JSON fields by itself,
so every LogQL query from this repo has a direct translation.

No AWS account is used here: the queries are written for the log format of this setup, so they can be
pasted into Logs Insights once the logs are there.

## LogQL and Logs Insights side by side

| Question | LogQL (Loki) | CloudWatch Logs Insights |
|---|---|---|
| All wallet lines | `{service="wallet"}` | select the log group `/wallet/prod` |
| Only errors | `{service="wallet", level="error"}` | `filter level = "error"` |
| One transaction, both sides | `{service=~"wallet\|provider"} \|= "round-1-bet"` | select both log groups, `filter transactionId = "round-1-bet"` |
| Slow answers | `... \| json \| durationMs > 1000` | `filter durationMs > 1000` |
| Count per minute | `sum(count_over_time({...}[1m]))` | `stats count(*) by bin(1m)` |
| Split by a field | `sum by (httpStatus) (...)` | `stats count(*) by httpStatus` |
| Slowest answer | `max_over_time(... \| unwrap durationMs [5m])` | `stats max(durationMs)` |

The main difference: in Loki `service` and `level` are labels chosen in advance (fast), and the rest is read
with `| json` at query time. In Logs Insights every JSON field can be filtered on directly.

## Queries

**Errors per minute, by service** (dashboard and alarm)

```
filter level = "error"
| stats count(*) as errors by service, bin(1m)
```

**Follow one transaction on both sides** (incidents 01, 02, 04)

```
fields @timestamp, service, endpoint, httpStatus, errorCode, outcome, balance, durationMs, clientGone
| filter transactionId = "round-1797080008-1-bet"
| sort @timestamp asc
```

**Calls where the provider gave up** (incident 01)

```
fields @timestamp, playerId, roundId, transactionId, durationMs
| filter service = "provider" and outcome = "timeout"
| sort @timestamp desc
```

**Bets taken while nobody was listening** (incidents 01 and 03)

```
fields @timestamp, playerId, transactionId, amount, durationMs
| filter service = "wallet" and ispresent(clientGone) and errorCode = 0
| sort @timestamp desc
```

`clientGone` is only in the line when it is true, so `ispresent()` is enough. Each line here is money that
moved without the provider knowing: check that a refund or retry followed.

**HTTP 500 and whether each was retried** (incident 02)

```
filter service = "provider" and endpoint = "bet" and scenario = "wallet_500"
| stats count(*) as calls, min(httpStatus) as best, max(httpStatus) as worst by transactionId
```

A row with `calls = 2, best = 200, worst = 500` failed once and went through on the retry; `best = 500`
means it never went through and needs a look.

**Outage from a wrong secret** (incident 03)

```
filter service = "wallet" and event = "wallet_request"
| stats count(*) as requests by bin(30s) as period, httpStatus
| sort period asc
```

**Wins without a bet** (incident 04)

```
fields @timestamp, playerId, roundId, amount
| filter service = "wallet" and endpoint = "win" and errorCode = 5
| sort @timestamp desc
```

**Answer time per endpoint, with percentiles**

```
filter service = "wallet" and event = "wallet_request"
| stats count(*) as requests, avg(durationMs) as avg_ms, pct(durationMs, 95) as p95_ms, max(durationMs) as max_ms by endpoint
```

## Alarms

Logs Insights is for searching. For alerts, CloudWatch uses **metric filters**: a pattern on the log group
turns matching lines into a metric, and an alarm watches the metric. For example:

| Metric filter pattern | Alarm |
|---|---|
| `{ $.level = "error" }` | more than 5 in 5 minutes |
| `{ $.service = "provider" && $.outcome = "timeout" }` | more than 0 in 5 minutes |
| `{ $.httpStatus = 401 }` | more than 20 in 1 minute (a few 401s are normal, a jump is an outage) |
