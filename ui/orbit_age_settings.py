"""Words and mappings for the orbit-age section of the Overview."""

# Time-system correction codes from a RINEX header, in the order the orbit-age section reads them,
# with the plain words the dashboard shows. Values are stored as seconds and shown as nanoseconds.
TIME_CORRECTION_WORDS = {
    "GPUT": "GPS−UTC",
    "GAUT": "Galileo−UTC",
    "GAGP": "Galileo−GPS",
    "GLUT": "GLONASS−UTC",
    "BDUT": "BeiDou−UTC",
    "QZUT": "QZSS−UTC",
}
# QZSS broadcast health, IS-QZSS-PNT-005 section 4.1.2.3(4), Tables 4.1.2-5-1 and 4.1.2-5-2: six bits, one per
# signal, and a set bit means that signal must not be used. L1C/A and L1C/B are never sent at once, so one of the
# two is set on purpose when the other signal is sent.
QZSS_HEALTH_BITS = {32: "L1", 16: "L1C/A", 8: "L2C", 4: "L5", 2: "L1C", 1: "L1C/B"}

# The details section (ui/orbit_age.py show). Two independent descriptions of where a satellite is are compared: the
# public orbit record (a general-perturbations element set from CelesTrak or Space-Track) and the broadcast ephemeris
# the satellite itself sends, read from the IGS daily RINEX navigation file; then what the satellite says of itself in
# that file. (heading, what it is: the heading's tooltip)
TITLE = "Orbit record against the broadcast ephemeris, and the health each satellite broadcasts"
COLUMNS = [
    ("Position difference", "Between the orbit record (element set) and the satellite's own broadcast ephemeris in the "
                            "IGS daily RINEX navigation file: the typical distance over that day, in km. \"fit\": the "
                            "record was fitted to the broadcast ephemeris, and this is how closely."),
    ("Broadcast health", "The health flag in the satellite's navigation message, from the same RINEX file."),
    ("Broadcast accuracy", "The range accuracy the satellite states for its own signal in its navigation message "
                           "(user range accuracy; Galileo calls it SISA), in metres."),
    ("Orbit record epoch (UTC)", "When the element set was made."),
    ("Record age", "Days since that epoch."),
    ("Record source", "Who published the element set."),
]
