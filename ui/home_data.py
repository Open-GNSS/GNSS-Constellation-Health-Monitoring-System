"""What Home reads beside the scores (ui/scores.py, the one source of those): each part's look ahead, worked out from the
same result, with the same limits, as on the constellation's own pages, so the two always name the same next manoeuvre.
"""
from datetime import datetime, timezone

from data import celestrak
from ui import data, next_step_data


def keys(gap):
    """What a kept count depends on, as words: the UTC hour, the last orbit fetch, the broadcast check read, and the
    newest real-time broadcast record per constellation."""
    return (datetime.now(timezone.utc).strftime("%Y-%m-%dT%H"), str(celestrak.state.get("fetched")),
            str(((gap or {}).get("checked"), (gap or {}).get("broadcast_newest"))))


def next_step(name, params=None):
    """What should happen next in one part, as its own pages say it, from the same result: (the look ahead's figures for
    its card, (text, tone, as_of) in words). ("", None) when it cannot be worked out: the card stands without it."""
    try:
        result = data.load(name, params)
        return (next_step_data.outlook_html(name, result, params, compact=True),
                next_step_data.constellation_line(name, result, params))
    except Exception:
        return "", None


def slots_to_confirm(name, params=None):
    """The satellites of one part kept steadily off the slot in our table, so that slot is to confirm (ui/next_step.py), as
    its own pages say it; none when the look ahead cannot be worked out."""
    try:
        forecasts = next_step_data.look_ahead(name, data.load(name, params), params).get("forecasts", {})
    except Exception:
        return set()
    return {sat for sat, forecast in forecasts.items() if forecast.get("confirm")}
