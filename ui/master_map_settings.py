"""The Master map page's words and mappings, in one place. Change a value here by pull request; nothing else needs editing.
"""

# Every source named in full wherever a reader meets it on this page, never "the catalogue" or "the file":
# {short name the evidence code uses (evidence/settings.py): the name a reader sees}.
IGS = "the IGS satellite metadata file"
GCAT = "GCAT (J. McDowell's catalogue of space objects)"
SOURCE_NAMES = {"IGS satellite file": "IGS satellite metadata file", "GCAT": GCAT,
                "CelesTrak orbit feed": "CelesTrak's orbit feed", "CelesTrak GNSS group": "CelesTrak's GNSS group",
                "our dashboard registry": "this dashboard's list of the satellites it follows"}
ISSUER_NAMES = {"this project's registry": "this dashboard's list of the satellites it follows"}
# How the IGS satellite metadata file and GCAT stand on who a spacecraft is (evidence/settings.py IDENTITY_*).
IDENTITY_WORDS = {"two sources agree": f"{IGS} and GCAT give the same launch designator",
                  "one source only": f"only {IGS} lists it; GCAT does not yet"}
# Each kind of identifier in a few words, for a card's hover tip (evidence/settings.py SCHEME_*).
SCHEME_SHORT = {"US catalogue number (NORAD)": "catalogue number (NORAD)", "Launch designator (COSPAR)": "launch designator",
                "Catalogue of space objects (GCAT)": "GCAT name", "Signal ID today (PRN)": "signal ID",
                "Orbit feed name (CelesTrak)": "CelesTrak name", "Dashboard name": "dashboard name"}
SIGHTING_WORDS ="Stand-in SVN: seen in CelesTrak's GNSS group, not yet in the IGS satellite metadata file"

# The weekly job that rebuilds the registry tables (in .github/workflows/).
REGISTRY_WORKFLOW = "registry-update.yml"

# "Need help reading this page?", in the order every page follows: (icon in ui/icons.py MASKED, heading,
# [(the term in bold, what to know about it)]).
HOW = [
    ("radar", "What is shown", [
        ("Who is who", "Every navigation spacecraft the public records know of, launched or retired, and every name "
         "it goes by. Nothing is measured on this page."),
        ("Signal ID", "The number a satellite broadcasts (its PRN) so receivers can tell it apart. It can pass from an "
         "old satellite to its replacement, so the dashboard keys everything on the physical spacecraft (its SVN)."),
    ]),
    ("calculator", "How", [
        ("Three sources", "The IGS satellite metadata file says which spacecraft exist and which signal ID each holds. "
         "GCAT, J. McDowell's catalogue of space objects, says who owns each one and whether it still works. "
         "CelesTrak's orbit feed gives the name each orbit is published under."),
        ("Disagreements", "Where two of those three disagree, the spacecraft is marked on the map; its card gives the "
         "two names and what each says. Neither is taken as right."),
        ("Approved changes", "We update the tables weekly from the IGS satellite metadata file and GCAT. Each change is "
         "a proposal a person approves, so an addition or a removal can show here a week or more after the source "
         "changed."),
    ]),
    ("alert-triangle", "What is left out", [
        ("Service", "Whether a satellite gives a navigation service is not on this page: the IGS satellite metadata file "
         "does not say, and GCAT's \"still operating\" is not the same thing. It is measured on each constellation's "
         "Overview, on each satellite's tile: which signals IGS receivers recorded from it on the latest day. Heard means a receiver tracked it, not that the signal was good."),
        ("Very new satellites", "One the IGS satellite metadata file does not list yet appears only once CelesTrak's "
         "GNSS group names it, under a stand-in SVN."),
        ("GPS names", "CelesTrak writes a GPS satellite's signal ID as \"(PRN 25)\"; that form is not compared with "
         "the IGS satellite metadata file yet."),
    ]),
    ("rocket", "What comes next", [
        ("Last checked", "When the IGS satellite metadata file and GCAT were last checked, not only when they last "
         "changed, once our weekly update records that."),
    ]),
]

# Signal IDs that changed spacecraft (ui/signal_id_history.py). Each kind of change evidence/master_map.py
# signal_id_changes reads from the IGS satellite metadata file, as (mark drawn at the change, words, what it means).
CHANGE_KINDS = {
    "swap": ("⇄", "swap", "Two spacecraft traded signal IDs within a week: each took the other's."),
    "replaced": ("↻", "retired and replaced", "The old holder has no signal ID after this in the IGS satellite "
                 "metadata file; another spacecraft took its ID."),
    "reassigned": ("→", "reassignment", "The old holder kept working under another signal ID within a month, or a "
                   "notice records the ID being moved to another spacecraft."),
    "unknown": ("?", "reason not recorded", "The IGS satellite metadata file and our notices give no reason for this "
                "change."),
}
# A kind's word for a count of several, where it differs ("20 swaps").
KIND_PLURALS = {"swap": "swaps", "reassigned": "reassignments"}
# Notices (ui/changes.py CHANGES, by id) that bear on a change, matched by the month of the change and by signal ID or
# SVN. "kind" is the reason the notice gives, which then stands over what the table alone shows; without one, the
# notice is only quoted in the change's tooltip.
ID_NOTICES = {
    "beidou3-signal-ids": {"month": "2026-04", "signal_ids": ("C01", "C02", "C03", "C04"), "kind": "reassigned"},
    "beidou3-slot-swap": {"month": "2026-04", "svns": ("C217", "C231")},   # BeiDou-3 G1 and G4
}
FEATURED_MAX = 4   # cards brought forward: most spacecraft on one ID, a swap, a notice, then the most per constellation

# Each satellite design (registry/satellites.csv block) to its orbit type (ui/limits.py ORBIT_TYPES), the first pattern
# that matches: the signal-ID timelines are grouped by it under each constellation.
ORBIT_TYPE_OF_BLOCK = [
    (r"^(BDS-\d+S?G|IRS-\d+G|QZS-\d+G)", "GEO"),
    (r"^(BDS-\d+S?I|IRS-\d+I)", "IGSO"),
    (r"^QZS-", "QZO"),
    (r"", "MEO"),
]
