"""Risk rules v1: pure inputs to assertions, and snapshot evidence to plain card data."""
from datetime import date, datetime, timedelta
import hashlib
import json
import math

from almanac import settings
from analysis import meo_geometry
from config.meo_nominal import NOMINAL
from evidence.registry_tables import launch_corrected_from, launch_date


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _years(day, years):
    """Calendar anniversaries (29 Feb becomes 28 Feb); fractional years use 365.25 days."""
    whole = int(years)
    try:
        anniversary = day.replace(year=day.year + whole)
    except ValueError:
        anniversary = day.replace(year=day.year + whole, day=28)
    return anniversary + timedelta(days=round((years - whole) * 365.25))


def worst(words):
    return max(words, key=settings.RISK_SEVERITY.index, default="no data")


MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def month(day):
    """"Nov 2029" in English whatever the locale: the words are in the evidence, so they are part of the batch key."""
    return f"{MONTHS[day.month - 1]} {day.year}"


def _finding(rule, word, says, *used):
    return {"word": word, "says": says, "rule": rule, "used": list(used)}


def _system(row):
    return "BeiDou-3 MEO" if row.get("constellation") == "BeiDou" else row.get("constellation")


def plane_name(plane, constellation):
    """The same registry-to-display mapping used by meo_geometry and ui/meo_overview."""
    system = "BeiDou-3 MEO" if constellation == "BeiDou" else constellation
    nominal = NOMINAL.get(system, {})
    if plane == "X" and "extended" in nominal:
        return "Eccentric orbit"
    mapping = nominal.get("registry_planes")
    if mapping and plane in mapping.value:
        return f"Plane {mapping.value[plane]}"
    # Regional and geosynchronous satellites: the page groups them by orbit type (ui/limits.py ORBIT_TYPES).
    if plane == "G":
        return "GEO"
    if plane == "I":
        return "QZO" if constellation == "QZSS" else "IGSO"
    return "Other orbit" if plane == "X" else f"Plane {plane}"


def _fitted(inputs, registry):
    newest = {}
    for row in inputs["orbit_rows"]:
        norad = str(row["NORAD_CAT_ID"])
        at = datetime.fromisoformat(row["EPOCH"].replace("Z", "+00:00"))
        # OMM epochs are UTC, with or without the explicit offset.
        at = at.replace(tzinfo=None)
        if norad not in newest or at > newest[norad]["EPOCH"]:
            newest[norad] = {**row, "EPOCH": at}
    fitted = {}
    for system in NOMINAL:
        own = {svn: row for svn, row in registry.items() if _system(row) == system
               and (row["plane"] in NOMINAL[system]["registry_planes"].value
                    or (row["plane"] == "X" and "extended" in NOMINAL[system]))}
        elements = {svn: newest[row["catalogue_no"]] for svn, row in own.items() if row["catalogue_no"] in newest}
        if elements:
            fitted.update({row["name"]: row for row in meo_geometry.assess(system, elements, own)})
    return fitted


def assertions(inputs):
    """One claim per tracked satellite, every registry plane and constellation; never reads files or the clock.

    snapshot_sha256 hashes the exact immutable snapshot bytes. Reader source hashes name the SATCAT and orbit
    copies; each assertion's hash covers its exact JSON inputs (including the snapshot reference).
    """
    snap = inputs["snapshot"]
    today = datetime.strptime(snap["published_at"], "%Y-%m-%dT%H:%M:%SZ").date()
    reference = {"version": snap["version"], "sha256": inputs["snapshot_sha256"], "published_at": snap["published_at"]}
    registry = {row["svn"]: row for row in inputs["satellites_rows"]}
    tracked = {row["svn"]: row["dashboard_name"] for row in inputs["dashboard_rows"]}
    satellites = {row["svn"]: row for row in snap["satellites"]}
    slots = {row["id"]: row["plane"] for row in snap["slots"]}
    operating = {row["entity"]: row for row in snap["decisions"] if row["kind"] == settings.STATUS_KIND}
    lives = {row["block"]: row for row in inputs["design_life_rows"]}
    budgets = {row["satellite"]: row for row in inputs["budget_rows"]}
    satcat = {str(row["NORAD_CAT_ID"]): row for row in inputs["satcat_rows"]}
    names = {row["id"]: row["name"] for row in snap["constellations"]}
    fitted = _fitted(inputs, {svn: registry[svn] for svn in tracked if svn in registry})
    out, facts, assigned, omitted = {}, {}, {}, {}

    def add(entity, name, findings, used):
        used = {"snapshot": reference, "name": name, **used}
        # Worst first: the card's one line for a plane is its first finding, so it is the one that sets the word.
        findings = sorted(findings, key=lambda f: settings.RISK_SEVERITY.index(f["word"]), reverse=True)
        evidence = {"snapshot": reference, "findings": findings, "inputs": used}
        out[entity] = {"ref": f"{entity}/risk/{settings.RISK_SOURCE}", "entity": entity, "kind": settings.RISK_KIND,
                       "value": worst(f["word"] for f in findings), "valid_from": snap["published_at"],
                       "valid_to": None, "observed_at": snap["published_at"], "basis": "projected",
                       "method": settings.RISK_METHOD, "source": settings.RISK_SOURCE, "evidence": _json(evidence),
                       "evidence_sha256": hashlib.sha256(_json(used).encode()).hexdigest()}

    for svn, name in sorted(tracked.items()):
        row = registry.get(svn, {})
        status = operating.get(svn, {"value": "unknown", "inputs": []})
        value = status["value"]
        block = lives.get(row.get("block"), {})
        override = budgets.get(svn) or budgets.get(name) or {}
        chosen = override if override.get("design_life_years") else block
        years = float(chosen.get("design_life_years" if chosen is override else "years") or 0)
        if not math.isfinite(years) or years < 0:
            raise ValueError(f"{svn}: invalid design life")
        life = {"years": years or None, "block": block, "override": override,
                "source": chosen.get("source_name" if chosen is override else "source"),
                "file": "registry/bus_budgets.csv" if chosen is override else "registry/design_life.csv"}
        launched = launch_date(row.get("note"))
        check_row = satcat.get(row.get("catalogue_no"), {})
        checked = date.fromisoformat(check_row["LAUNCH_DATE"]) if check_row.get("LAUNCH_DATE") else None
        disagrees = launched is not None and checked is not None and launched != checked
        check = ("launch date sources disagree" if disagrees else "checked against SATCAT" if checked and launched
                 else "not checked: no registry launch date" if checked else "not checked: no launch date from SATCAT")
        launch = {"date": launched.isoformat() if launched else None, "source": "IGS satellite metadata file via registry/satellites.csv",
                  "satcat": check_row, "check": check, "satcat_sources": inputs["satcat_sources"]}
        if igs_date := launch_corrected_from(row.get("note")):
            launch["source"] = f"registry/launch_corrections.csv via registry/satellites.csv (the IGS file has {igs_date})"
        valid_launch = launched is not None and launched <= today and not disagrees
        end = _years(launched, years) if valid_launch and years else None
        used = None
        if end:
            age = today.year - launched.year
            age -= today < _years(launched, age)
            birthday, next_birthday = _years(launched, age), _years(launched, age + 1)
            used = (age + (today - birthday).days / (next_birthday - birthday).days) / years
        findings = []
        if value in ("not usable", "retired"):
            winner = next((r for r in status.get("inputs", []) if r["role"] == "won"), {})
            origin = (winner.get("source") or {}).get("origin")
            confirmed = any(r["role"] == "confirms" and r.get("value") == value
                            and (r.get("source") or {}).get("origin") not in (None, origin)
                            for r in status.get("inputs", [])) and origin is not None
            findings.append(_finding("S1", "out of service", f"{name} is {value}; {'confirmed by an independent source' if confirmed else 'not yet confirmed by an independent source'}.", "operating_status"))
        if value == "unknown":
            findings.append(_finding("S2", "no data", f"The operating status of {name} is unknown.", "operating_status"))
        if not years:
            findings.append(_finding("S3", "no data", f"No design life is held for {name}.", "design_life"))
        if not valid_launch:
            reason = check if disagrees else "the launch date is missing" if not launched else "the launch date is after this snapshot"
            findings.append(_finding("S6", "no data", f"For {name}, {reason}; age cannot be assessed.", "launch"))
        if used is not None:
            sentence = (f"{name} has used {math.floor(used * 100)}% of its {years:g}-year design life; "
                        f"it {'reached' if used >= 1 else 'reaches'} design life in {month(end)}.")
            if used >= 1:
                findings.append(_finding("S4", "high", sentence, "launch", "design_life", "snapshot"))
            elif used >= settings.RISK_LATE_LIFE:
                findings.append(_finding("S5", "moderate", sentence, "launch", "design_life", "snapshot"))
        if not findings:
            findings.append(_finding("S0", "low", f"No risk rule is raised for {name}.", "operating_status", "launch", "design_life"))
        add(svn, name, findings, {"operating_status": status, "launch": launch, "design_life": life,
                                 "registry": row, "satellite": satellites.get(svn),
                                 "used_fraction": used, "design_life_date": end.isoformat() if end else None})
        facts[svn] = {"design_life": bool(years), "end": end, "status": value}
        slot = satellites.get(svn, {}).get("slot")
        plane = slots.get(slot) if slot else None
        registry_plane = f"{svn[0]}/{row['plane']}" if row.get("plane") else None
        if not slot and registry_plane:
            measured = fitted.get(svn)
            if measured and measured["plane_agrees"] and measured["registry_plane"] is not None:
                plane = registry_plane
            else:
                reason = "no orbit data" if not measured else "the fitted plane disagrees"
                if _system(row) not in NOMINAL:
                    reason = "slotless plane membership is checked only for MEO satellites"
                omitted.setdefault(registry_plane, []).append({"svn": svn, "says": f"{name} is left out: {reason}."})
        if plane:
            assigned.setdefault(plane, []).append(svn)

    planes = {f"{r['svn'][0]}/{r['plane']}": {"id": f"{r['svn'][0]}/{r['plane']}", "constellation": r["svn"][0], "name": r["plane"]}
              for r in registry.values() if r.get("plane")}
    planes.update({row["id"]: row for row in snap["planes"]})
    for entity, plane in sorted(planes.items()):
        own = assigned.get(entity, [])
        if not own and entity not in omitted:
            continue   # no tracked satellite is in it (NavIC's plane X holds only a left-out satellite): nothing to assess
        members = [svn for svn in own if facts[svn]["status"] == "in service"]
        count = len(members)
        held = sum(facts[svn]["design_life"] for svn in members)
        ends = sorted((facts[svn]["end"], svn) for svn in members if facts[svn]["end"] is not None)
        findings, windows = [], []
        if not count or 2 * held < count:
            findings.append(_finding("P1", "no data", f"Design life is held for {held} of {count} in-service satellites." if count else "There are no in-service satellites to assess in this plane.", "members", "satellites"))
        for start, _ in ends:
            within = [(day, svn) for day, svn in ends if start <= day <= _years(start, 2)]
            if count and 2 * len(within) >= count:
                windows.append({"start": start.isoformat(), "end": within[-1][0].isoformat(),
                                "count": len(within), "total": count, "members": [svn for _, svn in within],
                                "word": "high" if start <= _years(today, 3) else "moderate"})
        window = min(windows, key=lambda w: (-settings.RISK_SEVERITY.index(w["word"]), -w["count"], w["start"])) if windows else None
        if window:
            first, last = date.fromisoformat(window["start"]), date.fromisoformat(window["end"])
            k = window["count"]
            when = "in " + month(first) if month(first) == month(last) else month(first) + " – " + month(last)
            if last < today:
                verb = "reached"
            else:
                verb = "reaches" if k == 1 else "reach"
            noun = f"in-service satellite{'' if count == 1 else 's'}"
            findings.append(_finding("P2", window["word"], f"{k} of {count} {noun} {verb} design life {when}.",
                                      "members", "satellites", "window", "snapshot"))
        def of_assigned(n):
            return f"{n} of {len(own)} satellite{'' if len(own) == 1 else 's'} assigned to this plane {'is' if n == 1 else 'are'}"
        lost = [svn for svn in own if out[svn]["value"] == "out of service"]
        if own and 2 * len(lost) >= len(own):
            findings.append(_finding("P4", "high", f"{of_assigned(len(lost))} out of service.", "assigned", "satellites"))
        raised = [svn for svn in own if out[svn]["value"] in ("high", "out of service")]   # whatever its status
        if raised:
            findings.append(_finding("P3", "moderate", f"{of_assigned(len(raised))} high risk or out of service.", "assigned", "satellites"))
        if not findings:
            findings.append(_finding("P0", "low", f"No plane risk rule is raised for the {count} in-service satellites.", "members", "satellites"))
        add(entity, plane_name(plane["name"], names[plane["constellation"]]), findings,
            {"plane": plane, "members": members, "assigned": own, "left_out": omitted.get(entity, []),
             "design_life_held": held, "window": window, "orbit": inputs["orbit_source"],
             "plane_checks": {svn: {key: fitted[svn][key] for key in ("plane", "registry_plane", "plane_agrees")}
                              for svn in (*own, *(r["svn"] for r in omitted.get(entity, []))) if svn in fitted},
             "satellites": {svn: {"word": out[svn]["value"], "evidence_sha256": out[svn]["evidence_sha256"],
                                   "design_life_date": facts[svn]["end"].isoformat() if facts[svn]["end"] else None}
                            for svn in own}})
    for entity, name in sorted(names.items()):
        own = [p for p in planes if planes[p]["constellation"] == entity and p in out]   # assessed planes only
        high = sum(out[p]["value"] == "high" for p in own)
        word = worst(out[p]["value"] for p in own)
        add(entity, name, [_finding("C1", word, f"{high} of {len(own)} planes are high risk.", "planes")],
            {"planes": {p: {"word": out[p]["value"], "evidence_sha256": out[p]["evidence_sha256"]} for p in sorted(own)},
             "high_planes": high, "total_planes": len(own)})
    return [out[key] for key in sorted(out)]


def card(snapshot, entity):
    """Plain data for a future constellation/plane card; no UI, read or clock access."""
    if snapshot is None:
        return {"word": None, "says": "Risk not read", "findings": [], "inputs": {}}
    decision = next((row for row in snapshot.get("decisions", []) if row["entity"] == entity and row["kind"] == settings.RISK_KIND), {})
    evidence = json.loads(decision["evidence"]) if decision.get("evidence") else {}
    used = evidence.get("inputs", {})
    return {"word": settings.RISK_WORDS.get(decision.get("value"), "No data"), "name": used.get("name", entity),
            "as_of": evidence.get("snapshot", {}).get("published_at"),
            "findings": [{**finding, "word": settings.RISK_WORDS[finding["word"]],
                          "how": settings.RISK_FINDING_RULES[finding["rule"]]} for finding in evidence.get("findings", [])],
            "inputs": used}
