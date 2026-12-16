A one-off frozen copy of the bundled orbit data (data/*_tles.json, data/*_gp_history.json, 4 Oct 2026),
read only by the tests, through ORBIT_HISTORY_DIR set in tests/conftest.py. It is not the norm: the app and jobs
read orbit history from the private archive folder, and new tests should check behaviour without pinning this
snapshot's dates or values. The weekly "Orbit history" job never rewrites these fixture files; refresh them only on
purpose, then re-record the golden scores (RECORD_GOLDEN=1, see tests/test_golden_scores.py).
