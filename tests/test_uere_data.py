"""ui/uere_data.py: the four cases per place and window, on satellites held still at GNSS height over Kolkata."""
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pytest
from skyfield.api import wgs84

from analysis import uere_model as um
from data import last_good
from ui import geometry_settings as gs, uere_data, uere_settings as us

PUBLISHED = uere_data.published   # the real one: conftest puts a stand-in in its place for every test

KOLKATA = (22.57, 88.36)
DAY, MAP_DAY = date(2026, 12, 17), date(2026, 12, 16)
COEFFS = {"GPSA": [1.3970e-08, -1.4901e-08, -5.9605e-08, 1.1921e-07],
          "GPSB": [1.1878e05, -2.4576e05, 0.0, 8.5197e05]}


class _Still:
    """Stands in for an EarthSatellite: the same Earth-fixed position at every instant."""

    def __init__(self, km):
        self.km = np.asarray(km, float)

    def at(self, times):
        km, n = self.km, len(times)
        return type("P", (), {"frame_xyz": lambda _self, _frame: type("K", (), {"km": np.repeat(km[:, None], n, 1)})()})()


def _sky(seed, n):
    """n satellites 20 000 km away in directions above 15° from Kolkata."""
    here = wgs84.latlon(*KOLKATA).itrs_xyz.km
    up, rng, out = here / np.linalg.norm(here), np.random.default_rng(seed), []
    while len(out) < n:
        v = rng.normal(size=3)
        v /= np.linalg.norm(v)
        if v @ up > 0.3:
            out.append(_Still(here + 20000 * v))
    return out


def _gim(tec_by_hour):
    """A world map with the same TEC everywhere, a different value each hour of MAP_DAY."""
    lats, lons = np.arange(87.5, -88, -2.5), np.arange(-180, 181, 5.0)
    tec = np.stack([np.full((len(lats), len(lons)), float(v)) for v in tec_by_hour])
    start = datetime(MAP_DAY.year, MAP_DAY.month, MAP_DAY.day, tzinfo=timezone.utc)
    return {"epochs": [start + timedelta(hours=h) for h in range(len(tec_by_hour))], "lats": lats, "lons": lons,
            "tec": tec, "height_km": 450.0, "radius_km": 6371.0}


def _cases(own, others=None, dual=None, accuracy=None, gim=None, times=None):
    times = times or [datetime(2026, 12, 17, 6, tzinfo=timezone.utc)]
    return uere_data.day_cases(own, others or {}, dual, accuracy or {}, gim or _gim([20.0] * 25), COEFFS,
                               np.array([KOLKATA[0]]), np.array([KOLKATA[1]]), times, 5.0, MAP_DAY, "G")


def test_one_case_equals_the_model_worked_by_hand(monkeypatch):
    monkeypatch.setattr(uere_data.us, "SIS_SOURCE", "broadcast")
    sats = _sky(1, 7)
    own = {f"G{i}": s for i, s in enumerate(sats)}
    accuracy = {name: (name, 2.0) for name in own}
    when = datetime(2026, 12, 17, 6, tzinfo=timezone.utc)
    case = _cases(own, accuracy=accuracy, times=[when])["own_single"]
    km = np.stack([s.km for s in sats])
    enu = um.look(km, [KOLKATA[0]], [KOLKATA[1]])
    terms = um.range_terms(enu, [KOLKATA[0]], [KOLKATA[1]], ["G"] * 7, [2.0] * 7, _gim([20.0] * 25),
                           when - timedelta(days=1), COEFFS, 6 * 3600)
    # by hand, plain numpy: weights 1/UERE², error propagated as K R Kᵀ + (K b)(K b)ᵀ, K = (AᵀWA)⁻¹AᵀW
    t = {k: v[0] for k, v in terms.items()}
    A = np.hstack([enu[0], np.ones((7, 1))])
    uere = np.sqrt(t["sis"] ** 2 + t["iono_single"] ** 2 + t["tropo"] ** 2 + t["noise_single"] ** 2)
    W = np.diag(1 / uere ** 2)
    K = np.linalg.inv(A.T @ W @ A) @ A.T @ W
    R = np.diag(t["sis"] ** 2 + t["noise_single"] ** 2) + np.outer(t["tropo"], t["tropo"])
    b = K @ t["iono_signed"]
    expected = np.sqrt(np.trace((K @ R @ K.T)[:3, :3]) + b[:3] @ b[:3])
    assert case["sigma"][0, 0] == pytest.approx(expected)
    assert case["seen"][0, 0] == 7
    assert case["terms"]["sis"][0, 0] == pytest.approx(2.0)


def test_more_constellations_never_make_the_error_larger():
    own = {f"G{i}": s for i, s in enumerate(_sky(2, 5))}
    others = {"Galileo": {f"E{i}": s for i, s in enumerate(_sky(3, 6))}}
    cases = _cases(own, others, accuracy={n: (n, 2.0) for n in own})
    assert cases["multi_single"]["sigma"][0, 0] <= cases["own_single"]["sigma"][0, 0]
    assert cases["multi_single"]["seen"][0, 0] == 11


def test_dual_frequency_uses_only_the_satellites_tracked_on_two_bands():
    own = {f"G{i}": s for i, s in enumerate(_sky(4, 8))}
    dual = {"G0", "G1", "G2", "G3", "G4"}
    cases = _cases(own, dual=dual)
    assert cases["own_dual"]["satellites"] == ["G0", "G1", "G2", "G3", "G4"]
    assert cases["own_dual"]["seen"][0, 0] == 5
    # the dual ionosphere residual is SDD Table 34's 0.03 m zenith value mapped down to each satellite
    assert cases["own_dual"]["terms"]["iono"][0, 0] < 0.09


def test_no_signals_file_and_no_dual_satellite_say_which():
    own = {f"G{i}": s for i, s in enumerate(_sky(5, 6))}
    unreadable, none = _cases(own, dual=None), _cases(own, dual=set())
    assert unreadable["own_dual"] == {"satellites": [], "no_data": "unreadable"}
    assert none["multi_dual"]["no_data"] == "none"
    assert unreadable["own_single"]["no_data"] is None


def test_three_satellites_give_no_position():
    case = _cases({f"G{i}": s for i, s in enumerate(_sky(6, 3))})["own_single"]
    assert np.isnan(case["sigma"][0, 0]) and case["seen"][0, 0] == 3


def test_broadcast_source_takes_each_satellites_own_and_the_published_figure_where_none(monkeypatch):
    monkeypatch.setattr(uere_data.us, "SIS_SOURCE", "broadcast")
    own = {f"G{i}": s for i, s in enumerate(_sky(7, 5))}
    others = {"GLONASS": {"R1": _sky(8, 1)[0]}}
    cases = _cases(own, others, accuracy={n: (n, 2.0) for n in own})
    assert cases["multi_single"]["sis_assumed"] == ["R1"]
    rms = cases["multi_single"]["terms"]["sis"][0, 0]
    assert rms == pytest.approx(np.sqrt((5 * 2.0 ** 2 + us.SIS_PUBLISHED_M["R"] ** 2) / 6))


def test_published_source_is_the_default_and_a_self_flagged_satellite_is_left_out():
    assert us.SIS_SOURCE == "published"
    own = {f"I{i}": s for i, s in enumerate(_sky(14, 6))}
    accuracy = {n: (n, 2.0) for n in own} | {"I0": ("I05", 8192.0)}   # NavIC sent 8192 m on 17 Dec 2026
    case = uere_data.day_cases(own, {}, None, accuracy, _gim([20.0] * 25), COEFFS, np.array([KOLKATA[0]]),
                               np.array([KOLKATA[1]]), [datetime(2026, 12, 17, 6, tzinfo=timezone.utc)], 5.0, MAP_DAY,
                               "I")["own_single"]
    assert case["flagged"] == ["I0"] and "I0" not in case["satellites"] and case["seen"][0, 0] == 5
    assert case["terms"]["sis"][0, 0] == pytest.approx(us.SIS_IN_AREA_M["I"])   # Kolkata is in the service area
    assert case["sis_assumed"] == []
    assert case["pdop"][0, 0] > 0


def test_the_ionosphere_comes_from_the_same_hour_of_the_map_day():
    own = {f"G{i}": s for i, s in enumerate(_sky(9, 6))}
    quiet, busy = _gim([5.0] * 25), _gim([5.0] * 6 + [80.0] * 19)
    at_three = [datetime(2026, 12, 17, 3, tzinfo=timezone.utc)]
    at_nine = [datetime(2026, 12, 17, 9, tzinfo=timezone.utc)]
    assert _cases(own, gim=busy, times=at_three)["own_single"]["terms"]["iono"][0, 0] == pytest.approx(
        _cases(own, gim=quiet, times=at_three)["own_single"]["terms"]["iono"][0, 0])
    assert (_cases(own, gim=busy, times=at_nine)["own_single"]["terms"]["iono"][0, 0]
            > _cases(own, gim=quiet, times=at_nine)["own_single"]["terms"]["iono"][0, 0] + 1)


def test_payload_is_point_by_window_in_whole_centimetres(monkeypatch):
    monkeypatch.setattr(uere_data.cd, "cells", lambda _name: (np.array([22.5]), np.array([87.5])))
    monkeypatch.setattr(uere_data.us, "UERE_WINDOW_MINUTES", 360)
    own = {f"G{i}": s for i, s in enumerate(_sky(10, 6))}
    sources = {"ionosphere": {"file": "x.inx", "day": MAP_DAY.isoformat(), "kind": "measured"}}
    payload = uere_data.build("GPS", own, {}, [], None, {}, _gim([20.0] * 25), COEFFS, DAY, MAP_DAY, sources,
                              now=datetime(2026, 12, 18, tzinfo=timezone.utc))
    points = 1 + len({**gs.PLACES["GPS"], **gs.CITIES})
    assert len(payload["points"]["lat"]) == points and payload["points"]["place"][0] is None
    assert list(payload["cases"]) == [kind for kind, *_ in gs.CASE_ROW_LABELS]
    single = payload["cases"]["own_single"]
    assert len(single["sigma_cm"]) == points and len(single["sigma_cm"][0]) == payload["windows"] == 4
    assert all(isinstance(v, int) for v in single["sigma_cm"][0])
    assert payload["cases"]["own_dual"]["no_data"] == "unreadable"
    assert payload["models"]["G"]["if_factor"] == pytest.approx(2.5883, abs=1e-4)


def test_no_satellites_to_count_raises():
    with pytest.raises(ValueError):
        uere_data.build("GPS", {}, {}, [], None, {}, _gim([5.0]), COEFFS, DAY, MAP_DAY, {})


def test_each_dual_satellite_takes_the_pair_its_bands_allow():
    # a GPS satellite heard on L1 and L2C only (no L5) gets the L1/L2 factor 2.978, one heard on L1, L2C and L5 the
    # smaller L1/L5 factor 2.588, as a receiver would choose
    payload = {"satellites": [{"satellite": "G0", "signal_id": "G01", "signals": {"L1 C/A": {}, "L2C": {}}},
                              {"satellite": "G1", "signal_id": "G02", "signals": {"L1 C/A": {}, "L2C": {}, "L5": {}}},
                              {"satellite": "I0", "signal_id": "I02", "signals": {"L5": {}, "S": {}}}]}
    factors = uere_data.dual_factors(payload)
    assert factors["G0"] == pytest.approx(2.978, abs=1e-3)
    assert factors["G1"] == pytest.approx(2.588, abs=1e-3)
    assert factors["I0"] == pytest.approx(1.318, abs=1e-3)
    # Grok review: the carriers heard, not the band's stand-in: BeiDou B1I (1561.098) + B2a gives 2.662, not B1C/B2a's
    # 2.588; Galileo E1 + E5b (1207.14) gives 2.809
    beidou = {"satellites": [{"satellite": "C0", "signal_id": "C41", "signals": {"B1I": {}, "B2a": {}}},
                             {"satellite": "E0", "signal_id": "E05", "signals": {"E1": {}, "E5b": {}}},
                             {"satellite": "C1", "signal_id": "C42", "signals": {"B1I": {}, "B1C": {}}}]}
    other = uere_data.dual_factors(beidou)
    assert other["C0"] == pytest.approx(2.662, abs=1e-3)
    assert other["E0"] == pytest.approx(2.809, abs=1e-3)
    assert "C1" not in other   # two signals on one band are not dual frequency
    own = {f"G{i}": s for i, s in enumerate(_sky(11, 6))}
    dual = set(own)
    plain = _cases(own, dual=dual)["own_dual"]["terms"]["noise"][0, 0]
    wide = uere_data.day_cases(own, {}, dual, {}, _gim([20.0] * 25), COEFFS, np.array([KOLKATA[0]]),
                               np.array([KOLKATA[1]]), [datetime(2026, 12, 17, 6, tzinfo=timezone.utc)], 5.0, MAP_DAY,
                               "G", factors={n: 2.978 for n in own})["own_dual"]["terms"]["noise"][0, 0]
    assert wide == pytest.approx(plain * 2.978 / 2.5883, rel=1e-3)


def test_a_window_after_midnight_reads_its_own_hour_of_the_map_day():
    # gpt-6-astra review: windows spanning midnight were shifted by the first window's day difference
    own = {f"G{i}": s for i, s in enumerate(_sky(12, 6))}
    gim = _gim([5.0] + [80.0] * 24)
    late = [datetime(2026, 12, 17, 23, 45, tzinfo=timezone.utc), datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc)]
    both = _cases(own, gim=gim, times=late)["own_single"]["terms"]["iono"][0, 1]
    alone = _cases(own, gim=gim, times=late[1:])["own_single"]["terms"]["iono"][0, 0]
    assert both == pytest.approx(alone)


GAL = [80.0, -0.042969, 0.0022583]   # 25 Dec 2026


def test_only_galileo_s_satellites_take_nequick_g():
    own, galileo = ({f"{x}{i}": s for i, s in enumerate(_sky(13, 6))} for x in "GE")
    def iono(letter, sats, coeffs):
        case = uere_data.day_cases(sats, {}, None, {}, _gim([20.0] * 25), coeffs, np.array([KOLKATA[0]]), np.array([KOLKATA[1]]),
                                   [datetime(2026, 12, 17, 6, tzinfo=timezone.utc)], 5.0, MAP_DAY, letter)["own_single"]
        return case["sigma"][0, 0]
    with_gal = dict(COEFFS, GAL=GAL)
    for letter in "GRCJI":
        assert iono(letter, {f"{letter}{i}": s for i, s in enumerate(own.values())}, with_gal) == iono(
            letter, {f"{letter}{i}": s for i, s in enumerate(own.values())}, COEFFS)
    assert iono("E", galileo, with_gal) != pytest.approx(iono("E", galileo, COEFFS))


def test_galileo_s_range_error_is_the_map_less_nequick_g_at_the_map_s_month_and_utc_hour():
    from analysis import nequick_g
    sat = _sky(3, 1)[0]
    enu = um.look(np.array([sat.km]), [KOLKATA[0]], [KOLKATA[1]])
    when = datetime(2026, 12, 16, 6, 45, tzinfo=timezone.utc)
    terms = um.range_terms(enu, [KOLKATA[0]], [KOLKATA[1]], ["E"], [0.2], _gim([20.0] * 25), when, dict(COEFFS, GAL=GAL), 0)
    az, el = np.arctan2(enu[0, 0, 0], enu[0, 0, 1]), np.arcsin(enu[0, 0, 2])
    metres = 40.3e16 / 1575.42e6 ** 2   # of delay on E1 for each TECU
    said = metres * nequick_g.stec(*KOLKATA, az, el, GAL, 12, 6.75)
    measured = metres * 20.0 * um.mapping(el, 6371.0, 450.0)
    assert terms["iono_signed"][0, 0] == pytest.approx(measured - said, abs=1e-9)


def test_a_file_without_galileo_s_coefficients_takes_gps_s_model_and_says_so():
    own = {f"E{i}": s for i, s in enumerate(_sky(13, 6))}
    args = (np.array([KOLKATA[0]]), np.array([KOLKATA[1]]), [datetime(2026, 12, 17, 6, tzinfo=timezone.utc)], 5.0, MAP_DAY)
    galileo = uere_data.day_cases(own, {}, None, {}, _gim([20.0] * 25), COEFFS, *args, "E")["own_single"]["terms"]["iono"]
    gps = uere_data.day_cases(own, {}, None, {}, _gim([20.0] * 25), COEFFS, *args, "G")["own_single"]["terms"]["iono"]
    assert galileo == pytest.approx(gps)   # E1 is L1
    fell_back, own_model = uere_data.model_words("E", COEFFS), uere_data.model_words("E", dict(COEFFS, GAL=[0.0, 0.0, 0.0]))
    assert fell_back["iono_model"] == "klobuchar-gps" and "no Galileo coefficients" in fell_back["iono_words"]
    assert own_model["iono_model"] == "nequick-g"   # three zeros are an answer: NeQuick-G's own default


def test_klobuchar_reads_gps_time():
    # gpt-6-astra review: the model's time is GPS time, UTC + the header's leap seconds. With a map the same at every
    # hour, an hour of "leap seconds" at 06:00 UTC must give what no leap seconds gives at 07:00.
    own = {f"G{i}": s for i, s in enumerate(_sky(13, 6))}
    six, seven = (datetime(2026, 12, 17, h, tzinfo=timezone.utc) for h in (6, 7))
    lagged = uere_data.day_cases(own, {}, None, {}, _gim([20.0] * 25), dict(COEFFS, leap_seconds=3600),
                                 np.array([KOLKATA[0]]), np.array([KOLKATA[1]]), [six], 5.0, MAP_DAY, "G")
    later = _cases(own, times=[seven])
    plain = _cases(own, times=[six])
    iono = lambda c: c["own_single"]["terms"]["iono"][0, 0]
    assert iono(lagged) == pytest.approx(iono(later)) and iono(lagged) != pytest.approx(iono(plain))


def test_nothing_to_count_returns_empty_cases():
    cases = uere_data.day_cases({}, {}, set(), {}, _gim([5.0]), COEFFS, np.array([0.0]), np.array([0.0]),
                                [datetime(2026, 12, 17, tzinfo=timezone.utc)], 5.0, MAP_DAY, "G")
    assert all(case["no_data"] == "none" for case in cases.values())


def _payload(monkeypatch):
    monkeypatch.setattr(uere_data.cd, "cells", lambda _name: (np.array([22.5, 40.0]), np.array([87.5, 140.0])))
    own = {f"G{i}": s for i, s in enumerate(_sky(15, 6))}
    return uere_data.build("GPS", own, {}, [], {"G0", "G1"}, {}, _gim([20.0] * 25), COEFFS, DAY, MAP_DAY,
                           {"ionosphere": {"file": "x.inx", "day": MAP_DAY.isoformat(), "kind": "measured"}},
                           now=datetime(2026, 12, 17, tzinfo=timezone.utc))


def test_a_named_place_reads_its_own_point_and_the_window_now(monkeypatch):
    payload = _payload(monkeypatch)
    now = datetime(2026, 12, 17, 6, 20, tzinfo=timezone.utc)   # the 06:15 window, the 25th
    read = uere_data.at_place(payload, "Kolkata, India", 22.57, 88.36, now)
    i = payload["points"]["place"].index("Kolkata, India")
    assert read["status"] == "ok" and read["km"] == 0
    assert read["cases"]["own_single"]["metres"] == payload["cases"]["own_single"]["sigma_cm"][i][25] / 100
    dual = read["cases"]["own_dual"]   # 2 satellites tracked on two bands: a case, but no position
    assert dual["no_data"] is None and dual["metres"] is None and dual["seen"] == 2


def test_any_other_place_reads_the_nearest_point_and_says_how_far(monkeypatch):
    payload = _payload(monkeypatch)
    read = uere_data.at_place(payload, "My position", 22.0, 87.0, datetime(2026, 12, 17, 6, tzinfo=timezone.utc))
    assert 70 < read["km"] < 80   # 22.5° N 87.5° E, the nearest grid point


def test_a_file_for_another_day_or_none_says_so(monkeypatch):
    payload = _payload(monkeypatch)
    stale = uere_data.at_place(payload, "Kolkata, India", 22.57, 88.36, datetime(2026, 12, 18, 6, tzinfo=timezone.utc))
    assert stale["status"] == "stale" and stale["day"] == "2026-12-17" and stale["cases"] == {}
    assert uere_data.at_place({}, "Kolkata, India", 22.57, 88.36, datetime(2026, 12, 18, tzinfo=timezone.utc))[
        "status"] == "missing"


# ---- Grok and DeepSeek review of the Geometry integration ----

def test_each_days_file_has_its_own_name_so_tomorrows_never_replaces_todays():
    # Grok: the 23:30 UTC run replaced today's file with tomorrow's, and the page said "no data" until midnight
    assert us.file_name("BeiDou-3 MEO", date(2026, 12, 19)) == "BeiDou-3-MEO-2026-12-19"


def test_the_page_asks_for_the_days_own_file(monkeypatch):
    # Grok: a one-hour cache of a single file kept yesterday's after midnight; the day is now in the name and the key
    monkeypatch.setattr(last_good, "unheld", lambda name, day: ({"version": 1, "asked": (name, day)}, "its SHA-256"))
    page = PUBLISHED("BeiDou-3 MEO", "2026-12-17")
    assert page["asked"] == ("uere-BeiDou-3-MEO", "2026-12-17") and page["sha256"] == "its SHA-256"


def test_flagged_satellites_are_listed_only_in_the_cases_that_would_count_them():
    own = {f"G{i}": s for i, s in enumerate(_sky(16, 6))}
    others = {"NavIC": {"IRNSS-1I": _sky(17, 1)[0]}}
    cases = uere_data.day_cases(own, others, None, {"IRNSS-1I": ("I09", 8192.0)}, _gim([20.0] * 25), COEFFS,
                                np.array([KOLKATA[0]]), np.array([KOLKATA[1]]),
                                [datetime(2026, 12, 17, 6, tzinfo=timezone.utc)], 5.0, MAP_DAY, "G")
    assert cases["own_single"]["flagged"] == [] and cases["multi_single"]["flagged"] == ["IRNSS-1I"]


def test_a_window_with_satellites_off_the_map_says_how_many(monkeypatch):
    own = {f"G{i}": s for i, s in enumerate(_sky(18, 6))}
    blank = _gim([np.nan] * 25)
    case = _cases(own, gim=blank)["own_single"]
    assert case["no_map"][0, 0] == 6
    payload = _payload(monkeypatch)
    read = uere_data.at_place(payload, "Kolkata, India", 22.57, 88.36, datetime(2026, 12, 17, 6, tzinfo=timezone.utc))
    assert read["cases"]["own_single"]["no_map"] == 0


def test_no_live_position_means_no_metres_for_this_constellation_alone(monkeypatch):
    payload = _payload(monkeypatch)
    read = uere_data.at_place(payload, "Kolkata, India", 22.57, 88.36, datetime(2026, 12, 17, 6, tzinfo=timezone.utc),
                              live_fix=False)
    assert read["cases"]["own_single"]["metres"] is None and read["cases"]["own_single"]["seen"] == 6


def test_no_live_position_gives_the_live_count_for_the_reason(monkeypatch):
    payload = _payload(monkeypatch)
    read = uere_data.at_place(payload, "Kolkata, India", 22.57, 88.36, datetime(2026, 12, 17, 6, tzinfo=timezone.utc),
                              live_fix=False, live_seen=3)
    alone = read["cases"]["own_single"]
    assert alone["live_seen"] == 3 and alone["metres"] is None
    assert alone["seen"] == 6 and alone["terms"]["sis"] is not None   # the tooltip's count and terms stay the file's
    assert "live_seen" not in read["cases"]["multi_single"]


def test_each_terms_share_of_the_position_error_adds_up_to_it():
    # the founder (19 Dec): a glanceable tooltip names the term that dominates the position error now
    own = {f"G{i}": s for i, s in enumerate(_sky(19, 8))}
    for kind in ("own_single", "own_dual"):
        case = _cases(own, dual=set(own))[kind]
        shares = np.array([case["share"][t][0, 0] for t in uere_data.TERMS])
        assert np.sqrt((shares ** 2).sum()) == pytest.approx(case["sigma"][0, 0])


def _navic_at(places, area_at=None, others=None, letter="I"):
    own = {f"{letter}{i}": s for i, s in enumerate(_sky(14, 6))}
    lats, lons = (np.array(v) for v in zip(*places))
    return uere_data.day_cases(own, others or {}, None, {}, _gim([20.0] * 25), COEFFS, lats, lons,
                               [datetime(2026, 12, 17, 6, tzinfo=timezone.utc)], 5.0, MAP_DAY, letter, area_at=area_at)


HONG_KONG = (22.32, 114.17)   # outside NavIC's service area, and under the test's satellites


def test_navic_s_orbit_and_clock_error_is_2_m_in_its_service_area_and_5_m_outside():
    case = _navic_at([KOLKATA, HONG_KONG])["own_single"]
    assert case["terms"]["sis"][:, 0] == pytest.approx([2.0, 5.0])
    before = _navic_at([KOLKATA, HONG_KONG], area_at=([0.0, 0.0], [0.0, 0.0]))["own_single"]   # nowhere in the area
    assert case["sigma"][0, 0] < before["sigma"][0, 0] and case["sigma"][1, 0] == before["sigma"][1, 0]
    assert (case["pdop"] == before["pdop"]).all()   # the layout of the satellites is not touched


def test_only_navic_s_satellites_take_the_service_area_s_figure():
    assert _navic_at([KOLKATA], letter="G")["own_single"]["terms"]["sis"][0, 0] == pytest.approx(us.SIS_PUBLISHED_M["G"])
    mixed = _navic_at([KOLKATA], letter="G", others={"NavIC": {"NavIC-1": _sky(8, 1)[0]}})["multi_single"]
    assert mixed["terms"]["sis"][0, 0] == pytest.approx(np.sqrt((6 * us.SIS_PUBLISHED_M["G"] ** 2 + 2.0 ** 2) / 7))


def test_a_broadcast_accuracy_is_not_replaced_by_the_service_area_s_figure(monkeypatch):
    monkeypatch.setattr(uere_data.us, "SIS_SOURCE", "broadcast")
    own = {f"I{i}": s for i, s in enumerate(_sky(14, 6))}
    case = uere_data.day_cases(own, {}, None, {n: (n, 3.0) for n in list(own)[1:]}, _gim([20.0] * 25), COEFFS, np.array([KOLKATA[0]]),
                               np.array([KOLKATA[1]]), [datetime(2026, 12, 17, 6, tzinfo=timezone.utc)], 5.0, MAP_DAY, "I")
    assert case["own_single"]["terms"]["sis"][0, 0] == pytest.approx(np.sqrt((5 * 3.0 ** 2 + 2.0 ** 2) / 6))   # I0 sent none
