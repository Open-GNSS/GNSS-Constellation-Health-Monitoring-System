"""scripts/uere_map.py: what the job refuses to write."""
import pytest

from scripts import uere_map


def test_no_broadcast_accuracy_rows_stops_the_job():
    # Grok review: an unreadable orbit-gap file gave {} and every satellite silently took the assumed figure
    with pytest.raises(SystemExit):
        uere_map._accuracy_dict({})
    assert uere_map._accuracy_dict({"satellites": [{"satellite": "NAVSTAR 64", "signal_id": "G05",
                                                    "accuracy_m": 2.0}]}) == {"NAVSTAR 64": ("G05", 2.0)}
