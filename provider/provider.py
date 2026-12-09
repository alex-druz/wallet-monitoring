"""A fake game provider: plays rounds against the wallet, forever.

Most rounds are normal (bet, then sometimes a win). Some go wrong on purpose, the way they do
in production, so the logs have something to investigate:

  retry           the same bet sent twice (the network dropped the first answer)
  no_funds        a bet bigger than the balance
  timeout         the wallet answers after 6 s, the provider gives up after 5 s and refunds the bet
  wallet_500      the wallet fails with HTTP 500, the provider retries the bet
  slow            the wallet answers after 2 s
  bad_signature   the provider signs with a wrong secret (a config mistake)
  win_no_bet      a win for a round the wallet never saw

The provider writes its own JSON log line for every call, so its view (what it sent, what it got,
how long it waited) can be compared with the wallet's log of the same transactionId.
Python standard library only.
"""
import hashlib
import hmac
import json
import os
import random
import socket
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

WALLET_URL = os.environ.get("WALLET_URL", "http://localhost:8080")
SECRET = os.environ.get("WALLET_SECRET", "test-secret")
CLIENT_TIMEOUT = 5  # seconds the provider waits for the wallet

# How often each kind of round happens (out of 100)
SCENARIOS = {
    "normal": 78,
    "retry": 5,
    "no_funds": 4,
    "slow": 4,
    "timeout": 3,
    "wallet_500": 2,
    "bad_signature": 2,
    "win_no_bet": 2,
}

PLAYERS = ["player-1001", "player-1003"]  # player-1002 has 3 EUR and is used for no_funds
round_counter = 0


def log(**fields):
    entry = {"time": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
             "service": "provider", **fields}
    print(json.dumps({k: v for k, v in entry.items() if v is not None}), flush=True)


def call(path, body, scenario, simulate=None, secret=SECRET):
    """Sends one signed request. Returns the JSON answer, or None if there was no usable answer."""
    raw = json.dumps(body)
    timestamp = str(int(time.time()))
    signature = hmac.new(secret.encode(), f"{timestamp}.{raw}".encode(), hashlib.sha256).hexdigest()
    headers = {"Content-Type": "application/json", "X-Timestamp": timestamp, "X-Signature": signature}
    if simulate:
        headers["X-Simulate"] = simulate
    request = urllib.request.Request(WALLET_URL + path, data=raw.encode(), method="POST", headers=headers)

    started = time.monotonic()
    status, answer, outcome = None, None, "ok"
    try:
        with urllib.request.urlopen(request, timeout=CLIENT_TIMEOUT) as response:
            status, answer = response.status, json.load(response)
    except urllib.error.HTTPError as error:
        status, outcome = error.code, "http_error"
    except (TimeoutError, socket.timeout):
        outcome = "timeout"
    except urllib.error.URLError as error:
        outcome = "timeout" if isinstance(error.reason, (TimeoutError, socket.timeout)) else "connection_error"

    code = answer.get("error") if answer else None
    if outcome == "ok" and code != 0:
        outcome = "business_error"
    log(level={"ok": "info", "business_error": "warn"}.get(outcome, "error"),
        event="wallet_call",
        scenario=scenario,
        endpoint=path.removeprefix("/wallet/"),
        playerId=body.get("playerId"),
        roundId=body.get("roundId"),
        transactionId=body.get("transactionId"),
        httpStatus=status,
        errorCode=code,
        outcome=outcome,
        durationMs=round((time.monotonic() - started) * 1000))
    return answer


def bet_body(player, round_id, amount):
    return {"playerId": player, "roundId": round_id, "transactionId": f"{round_id}-bet", "amount": amount}


def win_body(player, round_id, amount):
    return {"playerId": player, "roundId": round_id, "transactionId": f"{round_id}-win", "amount": amount}


def play(scenario):
    global round_counter
    round_counter += 1
    round_id = f"round-{int(time.time())}-{round_counter}"
    player = random.choice(PLAYERS)
    stake = random.choice([0.5, 1, 2, 5])

    if scenario == "no_funds":
        call("/wallet/bet", bet_body("player-1002", round_id, 50), scenario)
        return

    if scenario == "bad_signature":
        call("/wallet/bet", bet_body(player, round_id, stake), scenario, secret="old-secret")
        return

    if scenario == "win_no_bet":
        call("/wallet/win", win_body(player, round_id, stake * 2), scenario)
        return

    if scenario == "timeout":
        answer = call("/wallet/bet", bet_body(player, round_id, stake), scenario, simulate="timeout")
        if answer is None:
            # No answer in 5 s: the provider does not know if the money was taken, so it cancels the bet
            call("/wallet/refund", {"playerId": player, "transactionId": f"{round_id}-bet"}, scenario)
        return

    if scenario == "wallet_500":
        answer = call("/wallet/bet", bet_body(player, round_id, stake), scenario, simulate="error500")
        if answer is None:
            answer = call("/wallet/bet", bet_body(player, round_id, stake), scenario)  # retry
    else:
        simulate = "slow" if scenario == "slow" else None
        answer = call("/wallet/bet", bet_body(player, round_id, stake), scenario, simulate=simulate)
        if scenario == "retry":
            answer = call("/wallet/bet", bet_body(player, round_id, stake), scenario)

    if answer and answer.get("error") == 1:
        # A test player ran out of money: start the test data again
        urllib.request.urlopen(urllib.request.Request(WALLET_URL + "/admin/reset", method="POST"), timeout=5)
        log(level="info", event="test_data_reset", playerId=player)
        return

    if answer and answer.get("error") == 0 and random.random() < 0.45:
        call("/wallet/win", win_body(player, round_id, round(stake * random.choice([1.5, 2, 3, 5]), 2)), scenario)


def main():
    log(level="info", event="started", walletUrl=WALLET_URL)
    names, weights = list(SCENARIOS), list(SCENARIOS.values())
    while True:
        play(random.choices(names, weights)[0])
        time.sleep(random.uniform(0.5, 1.5))


if __name__ == "__main__":
    main()
