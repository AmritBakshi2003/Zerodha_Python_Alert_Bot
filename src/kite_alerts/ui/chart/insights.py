"""Deterministic, evidence-backed insights for the chart page.

Every sentence is a template filled from a value that is already in the page
payload. Each insight carries an ``evidence`` list (``what``, ``value``,
``source``, ``age``) and a link target, so the future assistant can answer
"from data" without inventing numbers. Missing data simply produces no insight.
"""

from __future__ import annotations

from typing import Any

MAX_INSIGHTS = 3


def _age(seconds: float | None) -> str:
    if seconds is None:
        return "unknown age"
    seconds = max(0.0, float(seconds))
    if seconds < 60:
        return "less than a minute old"
    minutes = int(seconds // 60)
    if minutes < 120:
        return f"{minutes} min old"
    hours = int(seconds // 3600)
    if hours < 48:
        return f"{hours} h old"
    return f"{int(seconds // 86400)} d old"


def build_insights(inputs: dict[str, Any]) -> dict[str, Any]:
    """Return at most three deterministic insights, each with evidence."""
    symbol = str(inputs.get("symbol", ""))
    signal = inputs.get("signal") or {}
    market = inputs.get("market") or {}
    freshness = inputs.get("freshness") or {}
    alert_count = int(inputs.get("alert_count", 0) or 0)
    win_rate = inputs.get("win_rate") or {}
    sector = inputs.get("sector") or {}
    news = list(inputs.get("news") or [])
    as_of = str(inputs.get("as_of", ""))
    data_age = freshness.get("age_seconds")
    insights: list[dict[str, Any]] = []

    if signal.get("summary"):
        insights.append(
            {
                "id": "signal",
                "text": f"{symbol}: {signal['summary']}.",
                "link": "#chart-panel",
                "evidence": [
                    {
                        "what": "Signal meter",
                        "value": str(signal["summary"]),
                        "source": "five chart rules (informational)",
                        "age": _age(data_age),
                    }
                ],
            }
        )

    if sector and sector.get("change_pct") is not None:
        insights.append(
            {
                "id": "sector",
                "text": (
                    f"{sector.get('name', 'Sector')} median "
                    f"{float(sector['change_pct']):+.2f}%, breadth "
                    f"{float(sector.get('breadth_pct', 0.0)):.0f}%, coverage "
                    f"{int(sector.get('coverage', 0))}/{int(sector.get('total', 0))}."
                ),
                "link": "#sector-board",
                "evidence": [
                    {
                        "what": "Sector median change",
                        "value": f"{float(sector['change_pct']):+.2f}%",
                        "source": "constituent candles",
                        "age": _age(data_age),
                    },
                    {
                        "what": "Sector coverage",
                        "value": f"{int(sector.get('coverage', 0))}/{int(sector.get('total', 0))}",
                        "source": "config/sectors.yaml",
                        "age": _age(data_age),
                    },
                ],
            }
        )

    if win_rate and int(win_rate.get("total_alerts", 0) or 0) > 0:
        total = int(win_rate["total_alerts"])
        wins = int(win_rate.get("wins", 0) or 0)
        insights.append(
            {
                "id": "win_rate",
                "text": (
                    f"{symbol} graded alerts: {float(win_rate.get('win_rate_pct', 0.0)):.0f}% "
                    f"win rate ({wins}/{total})."
                ),
                "link": "#page-alerts",
                "evidence": [
                    {
                        "what": "Graded alert win rate",
                        "value": f"{wins}/{total}",
                        "source": "alert history (eod_atr_multiple)",
                        "age": "stored history",
                    }
                ],
            }
        )

    if alert_count > 0:
        insights.append(
            {
                "id": "alerts",
                "text": f"{alert_count} labelled alerts for {symbol} today.",
                "link": "#page-alerts",
                "evidence": [
                    {
                        "what": "Alerts today",
                        "value": str(alert_count),
                        "source": "labelled alert store",
                        "age": "today",
                    }
                ],
            }
        )

    sources = sorted({str(item.get("source", "")) for item in news if item.get("source")})
    if len(sources) >= 2:
        bullish = sum(1 for item in news if str(item.get("sentiment")).upper() == "BULLISH")
        bearish = sum(1 for item in news if str(item.get("sentiment")).upper() == "BEARISH")
        mood = "positive" if bullish > bearish else "negative" if bearish > bullish else "mixed"
        insights.append(
            {
                "id": "news",
                "text": (
                    f"{len(sources)} sources mention {symbol} with a {mood} keyword tone "
                    "(low confidence)."
                ),
                "link": "#page-news",
                "evidence": [
                    {
                        "what": "Tagged news items",
                        "value": str(len(news)),
                        "source": ", ".join(sources),
                        "age": "this month",
                    }
                ],
            }
        )

    quality = (freshness.get("quality") or {}).get("text", "")
    if quality:
        insights.append(
            {
                "id": "data_quality",
                "text": f"{symbol}: {quality}.",
                "link": "#chart-freshness",
                "evidence": [
                    {
                        "what": "Dropped candles",
                        "value": str((freshness.get("quality") or {}).get("dropped", 0)),
                        "source": "shared candle sanity filter",
                        "age": _age(data_age),
                    }
                ],
            }
        )

    payload = {
        "ok": True,
        "symbol": symbol,
        "as_of": as_of,
        "market_state": market.get("state"),
        "insights": insights[:MAX_INSIGHTS],
        "state": "ok" if insights else "insufficient_data",
        "note": "Deterministic templates; every number has evidence. Not advice.",
    }
    if not insights:
        payload["degraded_reason"] = "No usable signal, history, sector or news data yet."
    return payload


__all__ = ["MAX_INSIGHTS", "build_insights"]
