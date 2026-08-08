"""Interface-level constants for the backend (upload limits, polling)."""

PDF_MAX_MB = 10
JD_MAX_CHARS = 10000
JD_MAX_COUNT = 10
PROJECTS_MAX_MB = 1

POLL_INTERVAL_S = 2
# how long the scheme C worker sleeps when the queue is empty
WORKER_POLL_S = 1

# derived byte limits
PDF_MAX_BYTES = PDF_MAX_MB * 1024 * 1024
PROJECTS_MAX_BYTES = PROJECTS_MAX_MB * 1024 * 1024

ALLOWED_PROJECT_SUFFIXES = (".txt", ".md")

# task lifecycle stages
STAGES = ("queued", "parsing", "scoring", "advising", "done", "failed")
