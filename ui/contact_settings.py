"""The contact form's words, limits and names (ui/contact.py).

A message goes to the newsletters Worker's POST /contact (cloudflare/newsletters) and lands in the private contact
inbox the console reads (console/contact.py). It is never published.
"""
from evidence.console_settings import CONTACT_ADDRESS

# Where to send, from the dashboard's environment or else its secrets ([contact] url and token). Either missing:
# no form is drawn. The token is the Worker's CONTACT_WRITE_TOKEN, which can add a message but never read one.
URL_ENV, TOKEN_ENV = "CONTACT_FORM_URL", "CONTACT_FORM_TOKEN"
SECRETS_SECTION, URL_KEY, TOKEN_KEY = "contact", "url", "token"
SEND_TIMEOUT_SECONDS = 10

# What the Worker accepts (cloudflare/newsletters/lib.js formMessage), checked here first.
ADDRESS_CHARACTERS = 254
TEXT_CHARACTERS = 4000
# Attachments, as the Worker accepts them (lib.js ATTACHMENT_*). Each is scanned for viruses before the team can open it.
FILE_TYPES = ["pdf", "png", "jpg", "jpeg", "gif", "webp", "txt", "csv", "json", "docx", "xlsx"]
# One file a message on the form: Streamlit (1.54) cannot cap how many files one uploader takes, and each sits in server
# memory, so one uploader of one file (maxUploadSize 5 MB in .streamlit/config.toml) is the bound. Mail may carry 3.
FILES = 1
FILE_BYTES = 5 * 1024 * 1024   # all of one message's files together
# Limits that keep the Worker's store (1000 writes a day, shared with the newsletter feed) safe.
SESSION_COOLDOWN_SECONDS = 60   # one message a minute from one visitor
SENDS_PER_WINDOW = 20           # from every visitor together, in one window
WINDOW_SECONDS = 3600

TITLE = "Contact us"
SUMMARY = "write to the team; only the team reads it, and we reply by email"
ADDRESS_LABEL = "Your email, so we can reply"
ADDRESS_PLACEHOLDER = "you@example.org"
MESSAGE_LABEL = "Message"
FILES_LABEL = "Attachment (optional)"
FILES_HELP = f"One file, up to 5 MB: {', '.join(FILE_TYPES)}. It is checked for viruses before the team opens it."
SEND = "Send message"

SENT = "Sent. We will reply to {address}."
NOT_SENT = "Not sent: {why}"
BAD_ADDRESS = "your email address does not look right. Check it and send again."
EMPTY = "the message is empty."
EMPTY_SUGGESTED = "the message is empty. A suggestion in grey is not sent until you use it."
TOO_LONG = "the message is {length} characters long; the most is {limit}."
TOO_MANY_FILES = f"there are {{count}} attachments; the most is {FILES}."
FILES_TOO_LARGE = "the attachments are {size} MB in all; the most is 5 MB."
FILE_TYPE = "{name} is not a type the form accepts."
SESSION_WAIT ="you sent a message a moment ago. You can send another in {seconds} seconds."
CAP_WAIT = (f"many messages have arrived this hour. Try again in {{minutes}} minutes, "
            f"or write to {CONTACT_ADDRESS}.")
REFUSED = "the inbox refused it ({problem})."
NOT_SET_UP = f"the form is not set up right on our side. Please write to {CONTACT_ADDRESS}."
DAILY_FULL = f"the inbox is full for today. Please try again tomorrow, or write to {CONTACT_ADDRESS}."
NO_ANSWER = f"the inbox did not answer. Try again in a few minutes, or write to {CONTACT_ADDRESS}."

# Closing the contact dialog with something typed or attached asks first (ui/contact.py CLOSE_GUARD).
CLOSE_ASK = "Warning! Entered information will be cleared on exit."
CLOSE_SEND = "Send it instead"
CLOSE_CLEAR = "Close and clear"

# Where a figure is limited by data we do not have, one line under its card says which data would improve it and opens the
# contact dialog with a ready message (ui/contact.py data_wanted): {(the place on the page, the constellation): (the data,
# the message)}. One a card at most, and only for data shown missing: the source of that is beside each. A message must read
# well sent just as it is, in 160 characters or fewer, so the field shows all of it on a phone.
DATA_WANTED_LINE = "Data that would improve this: {data}"
DATA_WANTED = {
    # the Almanac holds "unknown" for the five of its ten that broadcast no navigation message; ISRO's list has no dates
    ("health", "NavIC"): (
        "a daily operating status for each NavIC satellite",
        "Hello. I have, or know of, a source that gives the operating status of each NavIC satellite day by day. "
        "Please write to me about it."),
    # the Almanac holds "unknown" for 3 of its 30 on 26 Dec 2026 (COSMOS 2433, 2436 and 2460)
    ("health", "GLONASS"): (
        "an independent daily status for each GLONASS satellite",
        "Hello. I have, or know of, an independent source that gives the status of each GLONASS satellite day by day. "
        "Please write to me about it."),
    # GPS's own ionosphere model stands in for NavIC's (ui/uere_settings.py IONO_MODEL_WORDS)
    ("position", "NavIC"): (
        "measured ionospheric delay over India",
        "Hello. I have, or know of, measurements of the ionospheric delay over India. Please write to me about them."),
    # GPS's published figure stands in for QZSS's, which we have not found (ui/uere_settings.py SIS_PUBLISHED_FROM)
    ("position", "QZSS"): (
        "a measured orbit and clock error for QZSS",
        "Hello. I have, or know of, a measured orbit and clock error for the QZSS satellites. Please write to me about it."),
    # registry/bus_budgets.csv has no row: the years left are worked out from a budget assumed for the satellite's class.
    # One line for all on the page, since one card holds every constellation shown
    ("propellant", ""): (
        "each satellite's propellant budget at launch",
        "Hello. I have, or know of, the propellant budget at launch of one or more NavIC, QZSS or BeiDou-3 satellites. "
        "Please write to me about it."),
    # none of the stations whose files we read tracks NavIC's S band or L1 (ui/home_settings.py, "Signals against the declared list")
    ("signals", "NavIC"): (
        "observations from a ground station that tracks NavIC's S band and L1",
        "Hello. I have, or know of, a ground station that tracks NavIC's S band or L1 signals. "
        "Please write to me about its observations."),
}
# Under the message while the suggestion is grey, and once it is used. Only the button shows on a phone: it has no Tab key.
SUGGEST_TAB = "Press Tab to complete"
SUGGEST_HEARD, SUGGEST_ESCAPE = "Suggested message: {message}", "Typing replaces it, Escape leaves it out"   # for a screen reader
SUGGEST_USE = "Use this message"
SUGGEST_USED = "Filled in. Edit it as you like."
