"""App-specific metric panels ("what the app does"), inserted by gen.py between the status strip and the trends.

Each builder takes the gen module `H` (panel helpers), a panel-id counter and the y to start at, and returns
(panels, next_y). Everything is derived from logs already in VictoriaLogs, so there is no extra scrape config.

Log contracts the dashboards depend on:
  poke-hub               action:capability.call  toolName, status (completed|failed), durationMs   (already shipped)
  friendly-actual-budget action:<operation>      status, durationMs; action:http-request method, path, httpStatus
  sentence-gym           event:user.action       action, outcome (ok|failed), duration_ms, detail, value
                         event:api.request       route, method, status, duration_ms               (already shipped)
  article-archive        source of truth: npty/article-archive src/lib/log.ts (see article_archive below)
  copystamp              event:api.request       route, status, outcome, duration_ms; /api/sign: layout, signature, moved, ...
  vegapunk               event:query.completed   channel, outcome (ok|not_found|failed), duration_ms (needs app change)
  bank-statements        source of truth: npty/bank-statements src/events.ts (one JSON line per event, on stderr)
                         event:statement.processed  bank, card (ENBD 9982 | ADCB last 4 | unknown | n/a), month,
                                                    outcome (uploaded|already_filed|exists|duplicate|not_pdf|conflict|
                                                    would_upload|failed), downloaded, unlocked, uploaded, verified (bool),
                                                    failed_step (download|unlock|upload|verify), bytes, pages, dry_run
                         event:bank.checked         bank, month, status (ok|missing|error), uploaded, already_filed, dry_run
                         event:run.completed        mode, dry_run, exit_code (0 ok|1 error|2 missing), duration_ms, uploaded,
                                                    already_filed, errors, missing_current
                         event:run.failed           stage (config|crash), message
  bird-eyes              source of truth: npty/bird-eyes api/_lib/log.ts. market is crypto|us|set|lse
                         event:quote             market, symbol, outcome (ok|failed), provider, price, change_pct, age_s
                         event:market.refresh    market, phase, tracked, attempted, refreshed, failed, stale, missing,
                                                 newest_age_s, oldest_age_s
                         event:refresh.run       outcome, duration_ms; event:quote.rescued; event:premarket.refresh
                         event:provider.request  provider, outcome (ok|partial|empty|failed|not_configured), markets,
                                                 requested, returned, duration_ms
                         event:api.request       route, method, status, outcome, duration_ms
                         event:history.request   market, outcome (cached|fetched|stale|failed)
                         event:watchlist.change | watchlist.search | auth.login | price.manual | maintenance.task
"""

BIG = {"valueSize": 44, "titleSize": 14}
HUGE = {"valueSize": 96, "titleSize": 16}


def _hero(H, ids, title, expr, x, y, w, h, thr, unit="short", desc="", text=BIG, decimals=None, no_value="0"):
    p = H.stat(ids, title, [H.lq(expr, qtype="stats")], x, y, w, h, thr, unit=unit, desc=desc, decimals=decimals,
               no_value=no_value, color_mode="value")
    p["options"]["text"] = dict(text)
    return p


def _table(H, ids, title, expr, x, y, w, h, first, cols, desc="", no_value="No data yet"):
    """Leaderboard table. `first` = (field, header) of the label column, `cols` = [(field, header, kind, thr)].

    kind: "bar" (gauge cell, scaled to the column max), "ms" (latency, coloured by thr), "n" (plain number).
    """
    overrides = [{"matcher": {"id": "byName", "options": first[0]},
                  "properties": [{"id": "displayName", "value": first[1]}, {"id": "custom.width", "value": 230}]}]
    for field, header, kind, thr in cols:
        props = [{"id": "displayName", "value": header}, {"id": "decimals", "value": 0}]
        if kind == "bar":
            props += [{"id": "custom.cellOptions", "value": {"type": "gauge", "mode": "gradient", "valueDisplayMode": "text"}},
                      {"id": "color", "value": {"mode": "fixed", "fixedColor": "blue"}},
                      {"id": "custom.width", "value": 170}]
        elif kind == "ms":
            props += [{"id": "unit", "value": "ms"},
                      {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                      {"id": "color", "value": {"mode": "thresholds"}},
                      {"id": "thresholds", "value": {"mode": "absolute", "steps": thr}}]
        elif kind == "fail":
            props += [{"id": "custom.cellOptions", "value": {"type": "color-text"}},
                      {"id": "color", "value": {"mode": "thresholds"}},
                      {"id": "thresholds", "value": {"mode": "absolute", "steps": H.steps((H.GREEN, None), (H.RED, 1))}}]
        overrides.append({"matcher": {"id": "byName", "options": field}, "properties": props})
    order = {field: i + 1 for i, (field, *_rest) in enumerate([first] + cols)}
    return {"id": ids(), "type": "table", "title": title, "description": desc, "datasource": H.VL,
            "gridPos": {"x": x, "y": y, "w": w, "h": h},
            "targets": [H.lq(expr, qtype="stats")],
            "transformations": [{"id": "organize", "options": {
                "excludeByName": {"Time": True}, "indexByName": order, "renameByName": {}}}],
            "fieldConfig": {"defaults": {"noValue": no_value, "custom": {"align": "auto", "cellOptions": {"type": "auto"}}},
                            "overrides": overrides},
            "options": {"showHeader": True, "cellHeight": "sm", "footer": {"show": False}}}


def _lat_thr(H, warn, bad):
    return H.steps((H.GREEN, None), (H.ORANGE, warn), (H.RED, bad))


def _section(H, ids, y, title):
    # A row, not a "###" text panel: one grid row is too short for a heading and Grafana clips it.
    return H.row(ids, title, y)


# -- Poke Hub ---------------------------------------------------------------------------------------------------

def poke_hub(H, ids, y):
    base = "service.name:poke-hub action:capability.call status:in(completed,failed)"
    ok = "service.name:poke-hub action:capability.call status:completed"
    lat = _lat_thr(H, 2000, 6000)
    P = [_section(H, ids, y, "Tool usage")]
    y += 1
    P.append(_hero(H, ids, "Tool calls", f"{base} | stats count() calls", 0, y, 6, 5, H.steps((H.BLUE, None)),
                   desc="Completed and failed MCP tool calls in the selected range."))
    P.append(_hero(H, ids, "Success rate",
                   f"{base} | stats count() if (status:completed) ok, count() total | math ok*100/total as rate | fields rate",
                   6, y, 6, 5, H.steps((H.RED, None), (H.ORANGE, 90), (H.GREEN, 98)), unit="percent", decimals=1,
                   desc="Share of tool calls that completed.", no_value="n/a"))
    P.append(_hero(H, ids, "Median latency", f"{ok} | stats quantile(0.5, durationMs) p50", 12, y, 6, 5, lat, unit="ms",
                   desc="Half of tool calls finish faster than this.", no_value="n/a"))
    P.append(_hero(H, ids, "Slow calls (p95)", f"{ok} | stats quantile(0.95, durationMs) p95", 18, y, 6, 5, lat, unit="ms",
                   desc="95% of tool calls finish faster than this.", no_value="n/a"))
    y += 5

    P.append(_table(
        H, ids, "Tool leaderboard",
        f"{base} | stats by (toolName) count() calls, count() if (status:failed) failed, quantile(0.5, durationMs) p50, "
        f"quantile(0.95, durationMs) p95, max(durationMs) max | sort by (calls desc) | limit 30",
        0, y, 14, 10, ("toolName", "Tool"),
        [("calls", "Calls", "bar", None), ("failed", "Failed", "fail", None), ("p50", "Median", "ms", lat),
         ("p95", "p95", "ms", lat), ("max", "Max", "ms", lat)],
        desc="Every tool, most used first. Latency is the time the hub spent on the call (durationMs)."))
    P.append(H.timeseries(
        ids, "Calls per hour by integration",
        [H.lq(f'{base} | extract "<integration>.<_>" from toolName | stats by (integration) count() calls',
              "A", "statsRange", "1h")], 14, y, 10, 10, stack=True,
        desc="Tool calls grouped by the part of the tool name before the dot (gmail, nextcloud, homebox...)."))
    y += 10

    P.append(H.timeseries(
        ids, "Latency per hour",
        [H.lq(f"{ok} | stats quantile(0.5, durationMs) p50, quantile(0.95, durationMs) p95", "A", "statsRange", "1h")],
        0, y, 12, 8, unit="ms", desc="Median and p95 tool latency, hourly."))
    P.append(_table(
        H, ids, "Slowest tools (p95, 3+ calls)",
        f"{ok} | stats by (toolName) count() calls, quantile(0.95, durationMs) p95, max(durationMs) max "
        f"| filter calls:>=3 | sort by (p95 desc) | limit 10",
        12, y, 12, 8, ("toolName", "Tool"),
        [("p95", "p95", "ms", lat), ("max", "Max", "ms", lat), ("calls", "Calls", "n", None)],
        desc="Where the waiting is. Tools called fewer than 3 times are left out."))
    return P, y + 8


# -- Friendly Actual Budget -------------------------------------------------------------------------------------

def friendly_actual_budget(H, ids, y):
    base = "service.name:friendly-actual-budget status:in(completed,failed) durationMs:*"
    lat = _lat_thr(H, 1500, 4000)
    P = [_section(H, ids, y, "API latency")]
    y += 1
    P.append(_hero(H, ids, "Operations", f"{base} | stats count() calls", 0, y, 6, 5, H.steps((H.BLUE, None)),
                   desc="Timed operations (ingest, queue, Actual Budget calls) in the selected range."))
    P.append(_hero(H, ids, "Receipts confirmed",
                   "service.name:friendly-actual-budget action:transaction-confirmed status:completed | stats count() n",
                   6, y, 6, 5, H.steps((H.BLUE, None)), desc="Transactions that reached Actual Budget."))
    P.append(_hero(H, ids, "Failed", f"{base} status:failed | stats count() n", 12, y, 6, 5,
                   H.steps((H.GREEN, None), (H.ORANGE, 1), (H.RED, 5)), desc="Operations that ended failed."))
    P.append(_hero(H, ids, "Slow calls (p95)", f"{base} | stats quantile(0.95, durationMs) p95", 18, y, 6, 5, lat,
                   unit="ms", desc="95% of operations finish faster than this.", no_value="n/a"))
    y += 5

    P.append(_table(
        H, ids, "Latency per API call",
        f"{base} | stats by (action) count() calls, count() if (status:failed) failed, quantile(0.5, durationMs) p50, "
        f"quantile(0.95, durationMs) p95, max(durationMs) max | sort by (p95 desc) | limit 30",
        0, y, 14, 10, ("action", "Operation"),
        [("calls", "Calls", "bar", None), ("failed", "Failed", "fail", None), ("p50", "Median", "ms", lat),
         ("p95", "p95", "ms", lat), ("max", "Max", "ms", lat)],
        desc="One row per logged operation (actual-connect, queue-enqueue, ingest-wallet...), slowest first."))
    P.append(H.timeseries(
        ids, "p95 latency by operation",
        [H.lq(f"{base} | stats by (action) quantile(0.95, durationMs) p95", "A", "statsRange", "1h")],
        14, y, 10, 10, unit="ms", desc="Hourly p95 per operation."))
    y += 10

    P.append(_table(
        H, ids, "HTTP routes",
        "service.name:friendly-actual-budget action:http-request | stats by (method, path) count() calls, "
        "count() if (status:failed) failed, quantile(0.5, durationMs) p50, quantile(0.95, durationMs) p95 "
        "| sort by (calls desc) | limit 20",
        0, y, 14, 8, ("path", "Route"),
        [("method", "Method", "n", None), ("calls", "Calls", "bar", None), ("failed", "Failed", "fail", None),
         ("p50", "Median", "ms", lat), ("p95", "p95", "ms", lat)],
        desc="Per-route request counts and latency from the access log (needs the request-logging release)."))
    P.append(H.timeseries(
        ids, "Receipts per hour",
        [H.lq("service.name:friendly-actual-budget action:wallet-ingest-queued | stats count() n", "A", "statsRange", "1h"),
         H.lq("service.name:friendly-actual-budget action:transaction-confirmed | stats count() n", "B", "statsRange", "1h")],
        14, y, 10, 8, overrides=[H.ref_override("A", "Queued", H.BLUE), H.ref_override("B", "Confirmed", H.GREEN)],
        desc="Receipts queued vs confirmed. A gap means receipts are stuck in the queue."))
    return P, y + 8


# -- Sentence Gym -----------------------------------------------------------------------------------------------

def sentence_gym(H, ids, y):
    ns = '{kubernetes.pod_namespace="sentence-gym"}'
    act = f"{ns} event:user.action"
    api = f"{ns} event:api.request"
    lat = _lat_thr(H, 1000, 3000)
    blue = H.steps((H.BLUE, None))
    P = [_section(H, ids, y, "Practice")]
    y += 1

    def count(title, action, x, w, desc, extra="", thr=blue):
        return _hero(H, ids, title, f"{act} action:{action} {extra} | stats count() n", x, y, w, 5, thr, desc=desc, no_value="0")

    # Row 1: what was produced and done
    P.append(count("Challenges generated", "situation_generated", 0, 4,
                   "Teammate messages written by the AI coach (a failed call is not counted).", "outcome:ok"))
    P.append(count("Sets started", "set_started", 4, 4, "Daily sets opened, including extra sets."))
    P.append(count("Sets completed", "set_completed", 8, 4, "Sets finished with Finish the set."))
    P.append(count("Replies submitted", "coach_graded", 12, 4, "Written replies graded by the coach.", "outcome:ok"))
    P.append(count("Fixes settled", "fix_settled", 16, 4, "Marked slips fixed, fixed with a hint, or shown."))
    P.append(count("Recall answers", "recall_answered", 20, 4, "Recall cards answered or shown at the start of a set."))
    y += 5

    # Row 2: quality and health
    P.append(_hero(H, ids, "Completion rate",
                   f"{act} | stats count() if (action:set_completed) done, count() if (action:set_started) started "
                   f"| filter started:>0 | math done*100/started as pct | fields pct", 0, y, 4, 5,
                   H.steps((H.RED, None), (H.ORANGE, 40), (H.GREEN, 70)), unit="percent", decimals=0,
                   desc="Sets completed as a share of sets started.", no_value="n/a"))
    P.append(_hero(H, ids, "First-draft score", f"{act} action:coach_graded outcome:ok | stats avg(value) v", 4, y, 4, 5,
                   H.steps((H.RED, None), (H.ORANGE, 55), (H.GREEN, 70)), decimals=0,
                   desc="Average English score of first drafts (0-100).", no_value="n/a"))
    P.append(_hero(H, ids, "Offline scenarios",
                   f"{act} action:set_started | stats count() if (detail:local) local, count() total "
                   f"| filter total:>0 | math local*100/total as pct | fields pct", 8, y, 4, 5,
                   H.steps((H.GREEN, None), (H.ORANGE, 20), (H.RED, 50)), unit="percent", decimals=0,
                   desc="Sets that used a built-in scenario because the AI did not answer in time.", no_value="n/a"))
    P.append(count("Phrases practised", "phrase_practised", 12, 4, "Times Practise today started a set with a chosen phrase."))
    P.append(_hero(H, ids, "Failed actions", f"{act} outcome:failed | stats count() n", 16, y, 4, 5,
                   H.steps((H.GREEN, None), (H.ORANGE, 1), (H.RED, 5)), desc="Actions that ended failed."))
    P.append(_hero(H, ids, "Slow API (p95)", f"{api} | stats quantile(0.95, duration_ms) p95", 20, y, 4, 5, lat,
                   unit="ms", desc="95% of API requests finish faster than this.", no_value="n/a"))
    y += 5

    # Trends
    daily = "action:in(situation_generated, set_started, coach_graded, set_completed)"
    P.append(H.timeseries(
        ids, "Challenges, replies and sets per hour",
        [H.lq(f"{act} {daily} outcome:ok | stats by (action) count() n", "A", "statsRange", "1h")],
        0, y, 12, 8, stack=False,
        desc="situation_generated = challenges, coach_graded = replies, set_started / set_completed = sets."))
    P.append(H.timeseries(
        ids, "First-draft score per hour",
        [H.lq(f"{act} action:coach_graded outcome:ok | stats avg(value) score", "A", "statsRange", "1h")],
        12, y, 12, 8, desc="Average first-draft score of replies, hourly."))
    y += 8

    # Breakdown tables
    def by_detail(title, action, header, x, w, desc, extra=""):
        return _table(H, ids, title, f"{act} action:{action} {extra} | stats by (detail) count() times | sort by (times desc)",
                      x, y, w, 8, ("detail", header), [("times", "Times", "bar", None)], desc=desc,
                      no_value="Waiting for events")

    P.append(by_detail("Fix outcomes", "fix_settled", "How it ended", 0, 6,
                       "self = fixed alone, hint = fixed with a hint, shown = answer shown, mine = kept as written."))
    P.append(by_detail("Recall answers", "recall_answered", "Answer", 6, 6,
                       "correct, miss, unchanged (left as it was) or shown."))
    P.append(by_detail("Slips per reply", "coach_graded", "Slips found", 12, 6,
                       "How many slips the coach found in each graded reply (slips_0 = clean first draft).", "outcome:ok"))
    P.append(by_detail("Scenario kinds", "situation_generated", "Kind", 18, 6,
                       "Kinds of teammate message the AI wrote.", "outcome:ok"))
    y += 8

    # Every action
    P.append(_table(
        H, ids, "All actions",
        f"{act} | stats by (action) count() times, count() if (outcome:failed) failed, quantile(0.5, duration_ms) p50, "
        f"quantile(0.95, duration_ms) p95 | sort by (times desc) | limit 40",
        0, y, 12, 12, ("action", "Action"),
        [("times", "Times", "bar", None), ("failed", "Failed", "fail", None), ("p50", "Median", "ms", lat),
         ("p95", "p95", "ms", lat)],
        desc="Every logged action, most used first. Browser actions have no duration.", no_value="Waiting for user.action events"))
    P.append(H.timeseries(
        ids, "Actions per hour", [H.lq(f"{act} | stats by (action) count() n", "A", "statsRange", "1h")],
        12, y, 12, 12, stack=True, desc="All user actions per hour, stacked by action."))
    y += 12

    P.append(_table(
        H, ids, "API routes",
        f"{api} | stats by (route) count() calls, quantile(0.5, duration_ms) p50, quantile(0.95, duration_ms) p95 "
        f"| sort by (calls desc) | limit 20",
        0, y, 12, 8, ("route", "Route"),
        [("calls", "Calls", "bar", None), ("p50", "Median", "ms", lat), ("p95", "p95", "ms", lat)],
        desc="Server routes: request count and latency."))
    P.append(H.timeseries(
        ids, "API latency per hour",
        [H.lq(f"{api} | stats quantile(0.5, duration_ms) p50, quantile(0.95, duration_ms) p95", "A", "statsRange", "1h")],
        12, y, 12, 8, unit="ms", desc="Median and p95 API latency, hourly."))
    return P, y + 8


# -- Vegapunk ---------------------------------------------------------------------------------------------------

def vegapunk(H, ids, y):
    q = '{kubernetes.pod_namespace="vegapunk"} event:query.completed'
    ok = f"{q} outcome:ok"
    lat = _lat_thr(H, 10000, 30000)
    P = [_section(H, ids, y, "Questions")]
    y += 1
    P.append(_hero(H, ids, "Questions asked", f"{q} | stats count() n", 0, y, 8, 7, H.steps((H.BLUE, None)),
                   desc="Answers produced by the web UI, MCP and API in the selected range. Change the range for 7d or 30d totals.",
                   text=HUGE, no_value="n/a"))
    P.append(_hero(H, ids, "Typical answer time", f"{ok} | stats quantile(0.5, duration_ms) p50", 8, y, 5, 7, lat,
                   unit="ms", desc="Half of answers arrive faster than this.", no_value="n/a"))
    P.append(_hero(H, ids, "Slow answers (p95)", f"{ok} | stats quantile(0.95, duration_ms) p95", 13, y, 5, 7, lat,
                   unit="ms", desc="95% of answers arrive faster than this.", no_value="n/a"))
    P.append(_hero(H, ids, "Not found", f"{q} | stats count() if (outcome:not_found) nf, count() total "
                   f"| filter total:>0 | math nf*100/total as pct | fields pct", 18, y, 6, 7,
                   H.steps((H.GREEN, None), (H.ORANGE, 15), (H.RED, 35)), unit="percent", decimals=0,
                   desc="Share of questions with no relevant document found.", no_value="n/a"))
    y += 7

    P.append(H.timeseries(
        ids, "Questions per hour", [H.lq(f"{q} | stats by (channel) count() n", "A", "statsRange", "1h")],
        0, y, 12, 8, stack=True, desc="Questions per hour, stacked by channel (web, mcp, api)."))
    P.append(H.timeseries(
        ids, "Answer time per hour",
        [H.lq(f"{ok} | stats quantile(0.5, duration_ms) p50, quantile(0.95, duration_ms) p95", "A", "statsRange", "1h")],
        12, y, 12, 8, unit="ms", desc="Median and p95 answer time, hourly."))
    y += 8

    P.append(_table(
        H, ids, "By channel",
        f"{q} | stats by (channel) count() questions, count() if (outcome:failed) failed, "
        f"quantile(0.5, duration_ms) p50, quantile(0.95, duration_ms) p95 | sort by (questions desc)",
        0, y, 24, 5, ("channel", "Channel"),
        [("questions", "Questions", "bar", None), ("failed", "Failed", "fail", None), ("p50", "Median", "ms", lat),
         ("p95", "p95", "ms", lat)],
        desc="Where questions come from and how fast each channel is answered.", no_value="Waiting for query.completed events"))
    return P, y + 5


# -- CopyStamp --------------------------------------------------------------------------------------------------

def copystamp(H, ids, y):
    """Agent API only: the browser app never calls the server.

    Log contract (npty/copystamp server/app.ts): event:api.request route, method, status, outcome (ok|rejected|failed),
    duration_ms; /api/sign adds layout (card|full), signature (bool), moved (bool), transparency_set (bool), fit, bytes.
    """
    q = '{kubernetes.pod_namespace="copystamp"} event:api.request'
    sign = f'{q} route:"/api/sign"'
    ok = f"{sign} outcome:ok"
    lat = _lat_thr(H, 2000, 5000)
    P = [_section(H, ids, y, "Stamps")]
    y += 1
    P.append(_hero(H, ids, "Copies stamped", f"{ok} | stats count() n", 0, y, 8, 7, H.steps((H.BLUE, None)),
                   desc="PDFs made through the API in the selected range. Change the range for 7d or 30d totals.",
                   text=HUGE, no_value="n/a"))
    P.append(_hero(H, ids, "Typical stamp time", f"{ok} | stats quantile(0.5, duration_ms) p50", 8, y, 5, 7, lat,
                   unit="ms", desc="Half of stamps finish faster than this.", no_value="n/a"))
    P.append(_hero(H, ids, "Slow stamps (p95)", f"{ok} | stats quantile(0.95, duration_ms) p95", 13, y, 5, 7, lat,
                   unit="ms", desc="95% of stamps finish faster than this.", no_value="n/a"))
    P.append(_hero(H, ids, "Rejected or failed", f"{sign} | stats count() if (!outcome:ok) bad, count() total "
                   f"| filter total:>0 | math bad*100/total as pct | fields pct", 18, y, 6, 7,
                   H.steps((H.GREEN, None), (H.ORANGE, 10), (H.RED, 30)), unit="percent", decimals=0,
                   desc="Share of sign calls that did not produce a PDF (no signature saved, unreadable photo, bad input).",
                   no_value="n/a"))
    y += 7

    P.append(H.timeseries(
        ids, "Stamps per hour", [H.lq(f"{sign} | stats by (outcome) count() n", "A", "statsRange", "1h")],
        0, y, 12, 8, stack=True, desc="Sign calls per hour, stacked by outcome."))
    P.append(H.timeseries(
        ids, "Stamp time per hour",
        [H.lq(f"{ok} | stats quantile(0.5, duration_ms) p50, quantile(0.95, duration_ms) p95", "A", "statsRange", "1h")],
        12, y, 12, 8, unit="ms", desc="Median and p95 stamp time, hourly."))
    y += 8

    P.append(_table(
        H, ids, "By layout",
        f"{sign} | stats by (layout) count() stamps, count() if (!outcome:ok) failed, "
        f"count() if (moved:true) moved, count() if (transparency_set:true) transparency, "
        f"quantile(0.5, duration_ms) p50, quantile(0.95, duration_ms) p95 | sort by (stamps desc)",
        0, y, 24, 5, ("layout", "Layout"),
        [("stamps", "Stamps", "bar", None), ("failed", "Failed", "fail", None), ("moved", "Stamp moved", "n", None),
         ("transparency", "Transparency set", "n", None), ("p50", "Median", "ms", lat), ("p95", "p95", "ms", lat)],
        desc="Card vs full page, and how often callers move the stamp or change its transparency.",
        no_value="Waiting for api.request events"))
    y += 5

    P.append(_table(
        H, ids, "All API routes",
        f"{q} | stats by (route, method) count() calls, count() if (!outcome:ok) failed, "
        f"quantile(0.95, duration_ms) p95 | sort by (calls desc)",
        0, y, 24, 5, ("route", "Route"),
        [("calls", "Calls", "bar", None), ("failed", "Failed", "fail", None), ("p95", "p95", "ms", lat)],
        desc="Every API route, including signature save/delete and auth failures (401 counts as rejected).",
        no_value="Waiting for api.request events"))
    return P, y + 5


# -- Bird Eyes --------------------------------------------------------------------------------------------------

BIRD_MARKETS = (("crypto", "Crypto"), ("us", "US"), ("set", "Thai (SET)"), ("lse", "London"))


def _stats_table(H, ids, title, expr, x, y, w, h, keys, cols, desc="", no_value="No data yet"):
    """A table with one row per group. A stats query answers with one series per group and column, so the labels are
    turned into columns and the series merged. `keys` = [(field, header)] of the group-by fields, `cols` as in _table."""
    p = _table(H, ids, title, expr, x, y, w, h, keys[0], cols, desc=desc, no_value=no_value)
    columns = [field for field, _ in keys] + [field for field, *_ in cols]
    p["transformations"] = [
        {"id": "labelsToFields", "options": {"valueLabel": "__name__"}},
        {"id": "merge", "options": {}},
        {"id": "organize", "options": {"excludeByName": {"Time": True}, "renameByName": {},
                                        "indexByName": {field: i for i, field in enumerate(columns)}}}]
    p["fieldConfig"]["overrides"] += [
        {"matcher": {"id": "byName", "options": field}, "properties": [{"id": "displayName", "value": header}]}
        for field, header in keys[1:]]
    return p


def _counts(H, ids, title, targets, x, y, w, h, label, desc="", stack=True):
    """Hourly counts as bars (a lone point draws no line), each series named by one label."""
    p = H.timeseries(ids, title, targets, x, y, w, h, stack=stack, desc=desc)
    p["fieldConfig"]["defaults"]["custom"].update(drawStyle="bars", fillOpacity=70, lineWidth=1)
    p["fieldConfig"]["defaults"]["displayName"] = "${__field.labels.%s}" % label
    return p


def bird_eyes(H, ids, y):
    ns = '{kubernetes.pod_namespace="bird-eyes"}'
    quote = f"{ns} event:quote"
    state = f"{ns} event:market.refresh"
    run = f"{ns} event:refresh.run"
    prov = f"{ns} event:provider.request"
    api = f"{ns} event:api.request"
    lat = _lat_thr(H, 2000, 8000)
    blue = H.steps((H.BLUE, None))
    bad = H.steps((H.GREEN, None), (H.ORANGE, 1), (H.RED, 10))
    waiting = "Waiting for events"

    P = [_section(H, ids, y, "Quotes saved, by market")]
    y += 1
    for i, (market, label) in enumerate(BIRD_MARKETS):
        P.append(_hero(H, ids, f"{label} quotes", f"{quote} market:={market} outcome:ok | stats count() n", i * 6, y, 6, 5,
                       blue, desc=f"{label} quotes fetched and saved in the selected range. Closed markets are not fetched."))
    y += 5

    P.append(_stats_table(
        H, ids, "Market status now (last 6 minutes)",
        f"{state} _time:6m | stats by (market, phase) max(tracked) tracked, max(stale) stale, max(missing) missing, "
        f"min(newest_age_s) newest, max(oldest_age_s) oldest | sort by (market)",
        0, y, 24, 6, [("market", "Market"), ("phase", "Phase")],
        [("tracked", "Tracked", "n", None), ("stale", "Stale", "fail", None),
         ("missing", "No price", "fail", None), ("newest", "Newest quote age (s)", "n", None),
         ("oldest", "Oldest quote age (s)", "n", None)],
        desc="The refresh runs every 5 minutes and reports every market, open or closed. Stale = older than the "
             "market's trading hours explain.", no_value="No refresh in the last 6 minutes"))
    stale = H.timeseries(
        ids, "Stale or unpriced assets",
        [H.lq(f"{state} | stats by (market) max(stale) stale", "A", "statsRange", "15m"),
         H.lq(f"{state} | stats by (market) max(missing) missing", "B", "statsRange", "15m")],
        0, y + 6, 24, 6, desc="Assets per market with an old quote or none at all.")
    stale["fieldConfig"]["defaults"]["displayName"] = "${__field.labels.market} ${__field.labels.__name__}"
    P.append(stale)
    y += 12

    P.append(_counts(
        H, ids, "Quotes per hour by market",
        [H.lq(f"{quote} outcome:ok | stats by (market) count() quotes", "A", "statsRange", "1h")], 0, y, 12, 8,
        "market", desc="Saved quotes per hour."))
    P.append(_counts(
        H, ids, "Failed quotes per hour by market",
        [H.lq(f"{quote} outcome:failed | stats by (market) count() failed", "A", "statsRange", "1h")], 12, y, 12, 8,
        "market", desc="Assets a refresh tried and no provider priced."))
    y += 8

    last = H.logs(
        ids, "Latest quote per asset",
        [H.lq(f"{quote} outcome:ok | last 1 by (_time) partition by (market, symbol) "
              f"| sort by (market, symbol) | fields _time, _msg, market, symbol, price, change_pct, currency, provider, age_s")],
        0, y, 24, 12, desc="The newest saved quote of every asset in the selected range.")
    last.update(type="table", fieldConfig={"defaults": {"noValue": waiting, "custom": {"align": "auto"}}, "overrides": []},
                options={"showHeader": True, "cellHeight": "sm", "footer": {"show": False}},
                transformations=[
                    {"id": "extractFields", "options": {"source": "labels", "format": "json", "replace": False}},
                    {"id": "filterFieldsByName", "options": {"include": {"names": [
                        "market", "symbol", "price", "change_pct", "currency", "provider", "age_s", "Time"]}}},
                    {"id": "organize", "options": {"excludeByName": {}, "renameByName": {
                        "change_pct": "change %", "age_s": "age when saved (s)", "Time": "saved at"},
                        "indexByName": {"market": 0, "symbol": 1, "price": 2, "change_pct": 3, "currency": 4,
                                        "provider": 5, "age_s": 6, "Time": 7}}}])
    P.append(last)
    y += 12
    P.append(_stats_table(
        H, ids, "Failing assets",
        f"{quote} outcome:failed | stats by (market, symbol) count() failed | sort by (failed desc) | limit 20",
        0, y, 24, 6, [("symbol", "Asset"), ("market", "Market")], [("failed", "Failed", "bar", None)],
        desc="Assets that could not be priced, worst first. Empty is good.", no_value="No failures"))
    y += 6

    P.append(_section(H, ids, y, "Refresh and providers"))
    y += 1
    P.append(_hero(H, ids, "Refresh runs", f"{run} | stats count() n", 0, y, 6, 5, blue,
                   desc="Price refresh runs (one every 5 minutes)."))
    P.append(_hero(H, ids, "Failed runs", f"{run} outcome:failed | stats count() n", 6, y, 6, 5, bad,
                   desc="Runs where many assets failed or the store was unreachable."))
    P.append(_hero(H, ids, "Slow refresh (p95)", f"{run} | stats quantile(0.95, duration_ms) p95", 12, y, 6, 5,
                   _lat_thr(H, 10000, 60000), unit="ms", desc="95% of runs finish faster than this.", no_value="n/a"))
    P.append(_hero(H, ids, "Late quotes accepted", f"{ns} event:quote.rescued | stats count() n", 18, y, 6, 5, blue,
                   desc="Quotes older than 10 minutes, saved because no provider had a newer one."))
    y += 5

    P.append(_stats_table(
        H, ids, "Providers",
        f"{prov} | stats by (provider) count() calls, count() if (outcome:failed) failed, "
        f"count() if (outcome:not_configured) no_key, sum(requested) asked, sum(returned) got, "
        f"quantile(0.5, duration_ms) p50, quantile(0.95, duration_ms) p95 | sort by (calls desc)",
        0, y, 24, 7, [("provider", "Provider")],
        [("calls", "Calls", "bar", None), ("failed", "Failed", "fail", None), ("no_key", "No API key", "fail", None),
         ("asked", "Assets asked", "n", None), ("got", "Assets returned", "n", None), ("p50", "Median", "ms", lat),
         ("p95", "p95", "ms", lat)],
        desc="One call is one batch sent to a provider. No API key = this server has no credential for it, so the "
             "next provider in line is used.", no_value=waiting))
    y += 7

    P.append(_section(H, ids, y, "Use of the app"))
    y += 1
    P.append(_hero(H, ids, "API requests", f"{api} | stats count() n", 0, y, 6, 5, blue,
                   desc="Includes the status monitor's health checks."))
    P.append(_hero(H, ids, "Charts loaded", f"{ns} event:history.request | stats count() n", 6, y, 6, 5, blue,
                   desc="Chart history requests."))
    P.append(_hero(H, ids, "Watchlist changes", f"{ns} event:watchlist.change outcome:ok | stats count() n", 12, y, 6, 5,
                   blue, desc="Assets added or removed, and lists reordered."))
    P.append(_hero(H, ids, "Failed sign-ins", f"{ns} event:auth.login outcome:failed | stats count() n", 18, y, 6, 5, bad,
                   desc="Wrong password entered."))
    y += 5

    P.append(_stats_table(
        H, ids, "API routes",
        f"{api} | stats by (route) count() calls, count() if (outcome:failed) failed, quantile(0.5, duration_ms) p50, "
        f"quantile(0.95, duration_ms) p95 | sort by (calls desc) | limit 20",
        0, y, 24, 8, [("route", "Route")],
        [("calls", "Calls", "bar", None), ("failed", "5xx", "fail", None), ("p50", "Median", "ms", lat),
         ("p95", "p95", "ms", lat)], desc="Server routes: request count and latency.", no_value=waiting))
    P.append(_stats_table(
        H, ids, "Chart history by market",
        f"{ns} event:history.request | stats by (market) count() requests, count() if (outcome:cached) cached, "
        f"count() if (outcome:fetched) fetched, count() if (outcome:stale) stale, count() if (outcome:failed) failed, "
        f"quantile(0.95, duration_ms) p95 | sort by (requests desc)",
        0, y + 8, 24, 6, [("market", "Market")],
        [("requests", "Requests", "bar", None), ("cached", "Cached", "n", None), ("fetched", "Fetched", "n", None),
         ("stale", "Stale", "fail", None), ("failed", "Failed", "fail", None), ("p95", "p95", "ms", lat)],
        desc="Where chart data came from.", no_value="No charts opened"))
    y += 14

    P.append(_stats_table(
        H, ids, "Other events",
        f"{ns} event:in(premarket.refresh, maintenance.task, watchlist.change, watchlist.search, auth.login, "
        f"price.manual, instrument.resolve, watchlist.restore, server.started) "
        f"| stats by (event) count() times, count() if (outcome:failed) failed | sort by (times desc)",
        0, y, 24, 7, [("event", "Event")],
        [("times", "Times", "bar", None), ("failed", "Failed", "fail", None)],
        desc="Everything else the app reports.", no_value=waiting))
    return P, y + 7


# -- Bank Statements --------------------------------------------------------------------------------------------

def bank_statements(H, ids, y):
    """Daily statement filer (CronJob). Live runs only (dry_run:false). Per-card tables skip card "n/a", which marks
    attachments skipped as already filed before any download.

    Log contract: see the module docstring (npty/bank-statements src/events.ts).
    """
    ns = '{kubernetes.pod_namespace="bank-statements"}'
    live = f"{ns} dry_run:false"
    st = f"{live} event:statement.processed"
    runs = f"{live} event:run.completed"
    carded = f'{st} -card:"n/a"'
    waiting = "Waiting for the first statement event"
    P = [_section(H, ids, y, "Daily runs")]
    y += 1

    result = H.stat(ids, "Run result", [H.lq(f"{runs} | stats max(exit_code) worst", qtype="stats")], 0, y, 6, 6,
                    H.steps((H.GREEN, None), (H.RED, 1), (H.ORANGE, 2)), no_value="no runs",
                    mappings=[{"type": "value", "options": {
                        "0": {"text": "OK", "color": H.GREEN, "index": 0},
                        "1": {"text": "FAILED", "color": H.RED, "index": 1},
                        "2": {"text": "MISSING", "color": H.ORANGE, "index": 2}}}],
                    desc="Worst result of the runs in the selected range: OK, FAILED (an error: password, Gmail, hub, "
                         "upload), or MISSING (a statement is overdue). A run that crashed before logging shows in Errors "
                         "and Since last success instead.", color_mode="value")
    result["options"]["text"] = dict(BIG)
    P.append(result)
    P.append(_hero(H, ids, "Runs", f"{runs} | stats count() n", 6, y, 6, 6, H.steps((H.BLUE, None)),
                   desc="Completed runs in the selected range (one per day, plus any manual run).", no_value="0"))
    P.append(_hero(H, ids, "Run time (p95)", f"{runs} | stats quantile(0.95, duration_ms) p95", 12, y, 6, 6,
                   _lat_thr(H, 60000, 180000), unit="ms", desc="95% of runs finish faster than this.", no_value="n/a"))
    P.append(_hero(H, ids, "Waiting for statement", f"{runs} | stats max(missing_current) n", 18, y, 6, 6,
                   H.steps((H.GREEN, None), (H.ORANGE, 1)),
                   desc="Banks with no statement yet for the current month, at the latest run in the range. "
                        "Normal early in the month; the run only fails after day 12.", no_value="n/a"))
    y += 6

    P.append(_counts(H, ids, "Runs per day by result",
                     [H.lq(f"{runs} | stats by (exit_code) count() n", "A", "statsRange", "1d")],
                     0, y, 12, 7, "exit_code", desc="Runs per day. exit_code 0 = ok, 1 = error, 2 = statement missing."))
    P.append(H.timeseries(ids, "Run time per day",
                          [H.lq(f"{runs} | stats quantile(0.5, duration_ms) p50, quantile(0.95, duration_ms) p95",
                                "A", "statsRange", "1d")],
                          12, y, 12, 7, unit="ms", desc="Median and p95 run time, daily."))
    y += 7

    P.append(_section(H, ids, y, "Statements by step and card"))
    y += 1
    steps4 = [("Downloaded", "downloaded:true", "From Gmail, a real PDF."),
              ("Unlocked", "unlocked:true", "Password removed with qpdf."),
              ("Uploaded", "uploaded:true", "Written to Nextcloud (never overwrites)."),
              ("Verified", "verified:true", "Read back from Nextcloud, SHA-256 matches.")]
    for i, (title, cond, desc) in enumerate(steps4):
        P.append(_hero(H, ids, title, f"{carded} | stats count() if ({cond}) n", i * 6, y, 6, 5, H.steps((H.BLUE, None)),
                       desc=f"{desc} Statements that reached this step in the selected range, all cards.", no_value="0"))
    y += 5

    P.append(_stats_table(
        H, ids, "Steps by card",
        f"{carded} | stats by (bank, card) count() looked, count() if (downloaded:true) downloaded, "
        f"count() if (unlocked:true) unlocked, count() if (uploaded:true) uploaded, count() if (verified:true) verified, "
        f"count() if (outcome:failed) failed | sort by (bank, card)",
        0, y, 14, 8, [("bank", "Bank"), ("card", "Card")],
        [("looked", "Seen", "bar", None), ("downloaded", "Downloaded", "n", None), ("unlocked", "Unlocked", "n", None),
         ("uploaded", "Uploaded", "n", None), ("verified", "Verified", "n", None), ("failed", "Failed", "fail", None)],
        desc="One row per card: ENBD 9982, each ADCB card by its last 4 digits, and ADCB `unknown` when the card number "
             "could not be read (or the PDF failed before it was opened). Columns are the steps a statement got through; "
             "a number lower than the column to its left is where statements were lost. Already-filed attachments are not "
             "counted here (they are not downloaded again).", no_value=waiting))
    P.append(_stats_table(
        H, ids, "Where it failed",
        f"{st} outcome:failed | stats by (bank, card, failed_step) count() n | sort by (n desc)",
        14, y, 10, 8, [("bank", "Bank"), ("card", "Card"), ("failed_step", "Step")],
        [("n", "Failures", "fail", None)],
        desc="Failed statements by the step they failed at: download (Gmail), unlock (wrong password or bad PDF), "
             "upload (hub / Nextcloud), verify (checksum mismatch). Empty is good.", no_value="No failures"))
    y += 8

    P.append(H.timeseries(
        ids, "Steps per day",
        [H.lq(f"{carded} | stats count() if (downloaded:true) downloaded, count() if (unlocked:true) unlocked, "
              f"count() if (uploaded:true) uploaded, count() if (verified:true) verified", "A", "statsRange", "1d")],
        0, y, 12, 7, stack=False, desc="How many statements reached each step per day, all cards."))
    P.append(_counts(H, ids, "Uploaded per card",
                     [H.lq(f"{st} uploaded:true | stats by (card) count() n", "A", "statsRange", "1d")],
                     12, y, 12, 7, "card", desc="Statements filed per day, one colour per card."))
    y += 7

    P.append(_section(H, ids, y, "Banks and month"))
    y += 1
    P.append(_hero(H, ids, "ADCB card not read", f'{st} bank:ADCB card:unknown outcome:uploaded | stats count() n',
                   0, y, 6, 5, H.steps((H.GREEN, None), (H.ORANGE, 1)),
                   desc="ADCB statements filed with the numbered fallback name because the card number was not found in "
                        "the PDF. 0 is good; otherwise run `statements inspect` and tune findCardLast4."))
    P.append(_stats_table(
        H, ids, "By bank and month",
        f"{live} event:bank.checked | stats by (bank, month) count() checks, sum(uploaded) uploaded, "
        f"sum(already_filed) already_filed, count() if (status:missing) missing, count() if (status:error) errors "
        f"| sort by (month desc, bank)",
        6, y, 18, 5, [("bank", "Bank"), ("month", "Month")],
        [("checks", "Checks", "n", None), ("uploaded", "Filed", "n", None), ("already_filed", "Already filed", "n", None),
         ("missing", "Missing", "n", None), ("errors", "Errors", "fail", None)],
        desc="Per bank and month, counted over every run in the range (each daily run re-checks the previous and the "
             "current month, so Checks is runs, not statements). Missing is normal until the statement arrives.",
        no_value="Waiting for the first run"))
    y += 5

    recent = H.logs(ids, "Statements in the last 14 days", [H.lq(f"{st} | sort by (_time desc)")], 0, y, 24, 8,
                    desc="Every statement the job looked at, newest first, whatever the dashboard time range.")
    recent["timeFrom"] = "14d"
    P.append(recent)
    return P, y + 8


# -- Article Archive --------------------------------------------------------------------------------------------

def _rows(H, ids, title, expr, x, y, w, h, columns, desc="", no_value="Nothing in this range"):
    """A table of single log lines, newest first. `columns` = [(field, header)]; time is always first."""
    p = H.logs(ids, title, [H.lq(expr)], x, y, w, h, desc=desc)
    fields = ["Time"] + [field for field, _ in columns]
    p.update(type="table",
             fieldConfig={"defaults": {"noValue": no_value, "custom": {"align": "auto"}}, "overrides": []},
             options={"showHeader": True, "cellHeight": "sm", "footer": {"show": False}},
             transformations=[
                 {"id": "extractFields", "options": {"source": "labels", "format": "json", "replace": False}},
                 {"id": "filterFieldsByName", "options": {"include": {"names": fields}}},
                 {"id": "organize", "options": {"excludeByName": {}, "renameByName": dict(columns, Time="When"),
                                                "indexByName": {field: i for i, field in enumerate(fields)}}}])
    return p


def article_archive(H, ids, y):
    """Saving, reading and sending articles.

    Log contract (npty/article-archive src/lib/log.ts, one JSON line per event; status is ok|created|exists|failed):
      library.stats             total, read, unread, words, unread_minutes (after each change and hourly)
      api.articles.add|create   status, id, title, host, via (api|web), source (url|content|html), words, images,
                                images_failed, fetch_status, reason, error, duration_ms
      api.fetch | api.recapture status, host or id, reason, error, duration_ms
      page.article              status, id, title          api.articles.read  status, read (bool), title
      api.kindle                status, id, title, bytes, error, duration_ms
      auth.login | auth.rejected  status, reason, method, route
    """
    ns = '{kubernetes.pod_namespace="article-archive"}'
    now = f"{ns} event:library.stats | last 1 by (_time)"
    saves = f"{ns} event:in(api.articles.add, api.articles.create)"
    failed = f"{ns} event:in(api.articles.add, api.articles.create, api.fetch, api.recapture) status:failed"
    opens = f"{ns} event:page.article status:ok"
    kindle = f"{ns} event:api.kindle"
    blue = H.steps((H.BLUE, None))
    bad = H.steps((H.GREEN, None), (H.ORANGE, 1), (H.RED, 5))

    P = [_section(H, ids, y, "Library")]
    y += 1
    for i, (title, field, unit, desc) in enumerate((
            ("Saved articles", "total", "short", "Everything in the library now."),
            ("Unread", "unread", "short", "Saved and not marked read."),
            ("Read", "read", "short", "Marked read."),
            ("Unread reading time", "unread_minutes", "m", "Estimated time to clear the unread pile."))):
        P.append(_hero(H, ids, title, f"{now} | stats max({field}) n", i * 6, y, 6, 5, blue, unit=unit, desc=desc,
                       no_value="n/a"))
    y += 5
    P.append(H.timeseries(
        ids, "Library over time",
        [H.lq(f"{ns} event:library.stats | stats max(total) saved, max(unread) unread", "A", "statsRange", "1h")],
        0, y, 24, 6, desc="Saved and unread articles, hourly."))
    y += 6

    P.append(_section(H, ids, y, "Saving, reading, Kindle (selected range)"))
    y += 1
    tiles = (
        ("Saved", f"{saves} status:created", blue, "New articles added."),
        ("Failed saves", failed, bad, "Links that could not be fetched or saved."),
        ("Opened", opens, blue, "Article pages viewed."),
        ("Marked read", f"{ns} event:api.articles.read status:ok read:true", blue, "Articles marked as read."),
        ("Sent to Kindle", f"{kindle} status:ok", blue, "EPUBs mailed to the Kindle."),
        ("Kindle failures", f"{kindle} status:failed", bad, "Sends that did not go out."),
    )
    for i, (title, query, thr, desc) in enumerate(tiles):
        P.append(_hero(H, ids, title, f"{query} | stats count() n", i * 4, y, 4, 5, thr, desc=desc))
    y += 5

    P.append(_rows(
        H, ids, "Recently saved", f"{saves} status:created | sort by (_time desc) | limit 50", 0, y, 24, 8,
        [("title", "Title"), ("host", "Site"), ("via", "Via"), ("source", "Text from"), ("words", "Words"),
         ("images", "Images"), ("images_failed", "Images missed"), ("duration_ms", "Took (ms)")],
        desc="Via: api = an agent through Poke Hub, web = the app. Text from: url = fetched by the server."))
    y += 8
    P.append(_rows(
        H, ids, "Failed saves and re-fetches", f"{failed} | sort by (_time desc) | limit 50", 0, y, 24, 7,
        [("event", "Step"), ("host", "Site"), ("reason", "Reason"), ("error", "What happened")],
        desc="Empty is good. 'incomplete' = the page needs JavaScript or a login: send the text as Markdown.",
        no_value="No failures"))
    y += 7

    P.append(_stats_table(
        H, ids, "Most opened",
        f"{opens} | stats by (title) count() opens | sort by (opens desc) | limit 15",
        0, y, 12, 9, [("title", "Article")], [("opens", "Opens", "bar", None)], desc="Which articles you return to."))
    P.append(_stats_table(
        H, ids, "Sites",
        f"{ns} event:api.articles.add host:* | stats by (host) count() if (status:created) saved, "
        f"count() if (status:failed) failed | sort by (saved desc) | limit 15",
        12, y, 12, 9, [("host", "Site")], [("saved", "Saved", "bar", None), ("failed", "Failed", "fail", None)],
        desc="Where articles come from, and which sites resist capture."))
    y += 9

    P.append(_rows(
        H, ids, "Kindle sends", f"{kindle} | sort by (_time desc) | limit 30", 0, y, 24, 7,
        [("title", "Title"), ("status", "Result"), ("bytes", "Size (bytes)"), ("duration_ms", "Took (ms)"),
         ("error", "What happened")], desc="Each Send to Kindle press."))
    y += 7

    P.append(_section(H, ids, y, "Speed and access"))
    y += 1
    P.append(_hero(H, ids, "Save time (p95)", f"{saves} status:created | stats quantile(0.95, duration_ms) p95",
                   0, y, 6, 5, _lat_thr(H, 8000, 30000), unit="ms", no_value="n/a",
                   desc="95% of saves, images included, finish faster than this."))
    P.append(_hero(H, ids, "Kindle time (p95)", f"{kindle} status:ok | stats quantile(0.95, duration_ms) p95",
                   6, y, 6, 5, _lat_thr(H, 20000, 60000), unit="ms", no_value="n/a",
                   desc="Build the EPUB, upload it and mail it."))
    P.append(_hero(H, ids, "Failed sign-ins", f"{ns} event:auth.login status:failed | stats count() n", 12, y, 6, 5,
                   bad, desc="Wrong password, or too many tries."))
    P.append(_hero(H, ids, "Rejected requests", f"{ns} event:auth.rejected | stats count() n", 18, y, 6, 5, bad,
                   desc="API calls or writes without a valid session or token, or from another site."))
    y += 5
    P.append(_stats_table(
        H, ids, "Rejected, by reason",
        f"{ns} event:auth.rejected | stats by (reason, method, route) count() times | sort by (times desc) | limit 10",
        0, y, 24, 5, [("route", "Route"), ("method", "Method"), ("reason", "Reason")], [("times", "Times", "bar", None)],
        desc="bad_token from Poke Hub means the two API tokens no longer match.", no_value="None"))
    return P, y + 5


BUILDERS = {
    "article-archive": article_archive,
    "bank-statements": bank_statements,
    "bird-eyes": bird_eyes,
    "poke-hub": poke_hub,
    "friendly-actual-budget": friendly_actual_budget,
    "sentence-gym": sentence_gym,
    "vegapunk": vegapunk,
    "copystamp": copystamp,
}
