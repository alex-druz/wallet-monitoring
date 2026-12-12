# Incident 03: the secret was changed on one side, every request failed

| | |
|---|---|
| **Symptom** | Wallet requests by result turn orange; "invalid signature" jumps in "Business errors and rejected requests"; no game round goes through |
| **Severity** | Critical: a full outage between the provider and the wallet, about 1.5 minutes |
| **Root cause** | The provider started signing with a new secret, the wallet still had the old one |
| **Outcome** | Fixed by putting the right secret back; one bet taken during the restart needs a check |

This one was caused on purpose, the way it happens in real life: the provider was restarted with another
signing secret (`PROVIDER_SECRET=rotated-secret-2026 docker compose up -d provider`) and put back after
90 seconds. See [Break it yourself](../README.md#break-it-yourself).

## What the dashboard showed

- **Wallet requests by result**: from 13:36 almost every request is `warn`, the green `info` bars disappear
- **Business errors and rejected requests**: `invalid signature` goes from a few per hour to over 30 per 30 s
- **Errors**: no change. A 401 is logged as `warn`, not `error`. The outage is in the orange, not the red

Normal traffic has a few `invalid signature` lines too (the `bad_signature` scenario, 2% of rounds).
The difference is the **shape**: a few spread out vs. **all of them, starting at one moment**.

## Investigation

**1. Count the answers by HTTP status, 30 s steps**

```logql
sum by (httpStatus) (count_over_time({service="wallet"} | json | event="wallet_request" [30s]))
```

| From (UTC) | 200 | 401 |
|---|---|---|
| 13:35:00 | 28 | 1 |
| 13:35:30 | 32 | 2 |
| 13:36:00 | 22 | 16 |
| 13:36:30 | **0** | 36 |
| 13:37:00 | **0** | 35 |
| 13:37:30 | 13 | 21 |

(The query counts lines in the 30 s *before* each point, so the edges are blurred by one step.)

**2. Find the exact start and end**

```logql
{service="wallet"} | json | httpStatus="401"
```

- First 401 of the outage: **13:35:45.561**, the very first request of the restarted provider
- Last 401: **13:37:20.514**
- Between them: **108 requests rejected**, every round of every player

**3. What happened at 13:35:45?**

```logql
{service="provider"} | json | event="started"
```

```json
{"time": "2026-12-12T13:35:45.545Z", "service": "provider", "level": "info", "event": "started"}
```

The provider restarted **16 ms** before the first 401. A restart followed at once by "every request fails"
points to a change in its configuration, and `invalid signature` points to the secret.
The wallet did not change: its own log has no restart.

**4. Make sure it is the secret, not the clock**

The wallet rejects a request with `invalid signature` (wrong secret or wrong body) or with
`request expired` (the provider's clock is more than 5 minutes off). All 108 lines say `invalid signature`.

## A side finding: a bet taken while the provider was restarting

During the outage the wallet logged **one** successful bet:

```json
{"time": "2026-12-12T13:35:46.790Z", "service": "wallet", "level": "error", "endpoint": "bet",
 "playerId": "player-1003", "transactionId": "round-1797082544-2016-bet", "amount": 0.5,
 "httpStatus": 200, "errorCode": 0, "balance": 1258.75, "currency": "SEK", "durationMs": 2005,
 "simulate": "slow", "clientGone": true}
```

This bet was sent by the **old** provider (with the right secret) 2 s before it was stopped. The wallet was
slow, took the money, and by the time it answered the provider was gone (`clientGone: true`). Nobody
refunded it: the new provider does not know about the round.

This is incident 01 again, but caused by a **restart**, not a timeout. Restarting a service in the middle of
requests leaves rounds unfinished. Such bets have to be found and settled: refunded or finished.

## Timeline (UTC)

| Time | What happened |
|---|---|
| 13:35:43 | last normal requests |
| 13:35:45.545 | provider restarted with the new secret |
| 13:35:45.561 | first `invalid signature` |
| 13:35:46.790 | the old provider's last bet is taken, the answer goes nowhere |
| 13:35:45 – 13:37:20 | 108 requests rejected, no round goes through |
| ~13:37:20 | provider restarted with the old secret |
| 13:37:21.963 | first successful bet again |

## Actions

| Who | Action |
|---|---|
| Support | Tell the operator rounds failed 13:35:45–13:37:20; no money moved for them (a 401 is rejected before anything happens) |
| Support | Settle the one unfinished bet `round-1797082544-2016-bet` |
| Both teams | Rotate secrets without an outage: the wallet accepts **both** the old and the new secret for a while, then the provider switches, then the old one is removed |
| Provider | Finish or cancel open rounds before a restart (graceful shutdown) |
| Monitoring | Alert on the **share** of 401s (for example over 20% of requests in 1 minute), not on single 401s: a few are normal, a jump is an outage |

## The same search in AWS CloudWatch Logs Insights

```
filter service = "wallet" and event = "wallet_request"
| stats count(*) as requests by bin(30s) as period, httpStatus
| sort period asc
```

```
filter service = "wallet" and httpStatus = 401
| stats min(@timestamp) as first, max(@timestamp) as last, count(*) as rejected by description
```
