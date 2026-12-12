# Incident 02: the wallet answered HTTP 500, the provider retried the bet

| | |
|---|---|
| **Symptom** | "Errors" on the dashboard is above 0; red `http_error` bars in "Provider view: calls by outcome" |
| **Severity** | Low here (every retry went through), but worth checking every time: a retry can charge twice |
| **Root cause** | The wallet failed with an internal error; the provider sent the same bet again |
| **Outcome** | 4 errors in one hour, 4 successful retries, every player charged once |

## What the dashboard showed

- **Errors**: above 0 (red). This panel also counts timeouts, so the next step is to split them by HTTP status
- **Provider view**: a few `http_error` bars, each with an `ok` in the same minute
- The failed calls were fast (`durationMs` 3 on the wallet side): the wallet was not slow, it failed at once

The question for support: **did the retry charge the player a second time?**

## Investigation

**1. Find the failed calls on the wallet side**

```logql
{service="wallet"} | json | httpStatus="500"
```

4 lines in one hour. One of them:

```json
{"time": "2026-12-12T12:53:28.434Z", "service": "wallet", "level": "error", "event": "wallet_request",
 "endpoint": "bet", "playerId": "player-1003", "roundId": "round-1797080008-1",
 "transactionId": "round-1797080008-1-bet", "amount": 5, "httpStatus": 500, "description": "internal_error",
 "durationMs": 3, "simulate": "error500"}
```

No `balance` and no `errorCode` in the line: the request failed before the bet was processed.
(`simulate` shows the failure was injected by the test setup; in production this field would not be there.)

**2. Follow the round on both sides**

```logql
{service=~"wallet|provider"} |= "round-1797080008-1"
```

| Time (UTC) | Side | Line (short) |
|---|---|---|
| 12:53:28.433 | provider | `bet` → `httpStatus: 500`, `outcome: http_error`, `durationMs: 23` |
| 12:53:28.434 | wallet | `bet` → `httpStatus: 500`, `internal_error` |
| 12:53:28.437 | wallet | `bet` → `httpStatus: 200`, `errorCode: 0`, `balance: 995.0` SEK |
| 12:53:28.437 | provider | `bet` → `httpStatus: 200`, `outcome: ok`, `durationMs: 4` |

Two things to notice:

- **The same `transactionId` twice.** The retry was the same bet, not a new one. That is what makes it safe:
  the wallet processes a `transactionId` only once.
- **The provider's line comes 1 ms before the wallet's line** of the same call. Each side writes its line
  when *it* finishes: the wallet after sending the answer, the provider after receiving it. Log order is not
  always event order; read both sides and think about who writes when.

**3. Prove the player was charged once**

player-1003 started with 1000 SEK. The bet was 5 SEK. The successful retry shows `balance: 995.0`:
exactly one charge. The same check for all four cases at once:

```logql
sum(count_over_time({service="provider"} | json | scenario="wallet_500" | outcome="http_error" [1h]))
sum(count_over_time({service="provider"} | json | scenario="wallet_500" | endpoint="bet" | outcome="ok" [1h]))
```

Both return **4**: every failed bet was retried once and went through.

## Why it ended well, and when it would not

Here the wallet failed **before** taking the money, so the retry was the first real charge.
In production a 500 can also come **after** the money was taken (for example, the database write worked but
building the answer failed). Then:

- a retry with the **same `transactionId`** is still safe: the wallet sees it was processed and returns the
  first answer without charging again (see the `retry` scenario and the note `already processed`);
- a retry with a **new `transactionId`** would charge twice. This is the first thing to check in the
  provider's logs when a player complains about a double charge.

## Actions

| Who | Action |
|---|---|
| Support | For each 500: find the retry with the same `transactionId` and check the balance moved once |
| Wallet team | Find the cause of the 500s; an error rate above ~1% of requests is worth an alert |
| Provider | Keep the same `transactionId` on retries; wait a little before retrying (here it retried after 4 ms) and give up after a few tries, so a struggling wallet is not flooded with retries |
| Monitoring | Alert on wallet `httpStatus="500"` per minute, and on any `transactionId` with two successful charges |

## The same search in AWS CloudWatch Logs Insights

```
fields @timestamp, service, endpoint, transactionId, httpStatus, outcome, balance
| filter roundId = "round-1797080008-1"
| sort @timestamp asc
```

Count of 500s per 5 minutes, for a graph or an alarm:

```
filter service = "wallet" and httpStatus = 500
| stats count(*) as errors by bin(5m)
```
