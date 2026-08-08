"""Single source of truth for every business constant in ResumeInsight.

Iron rule 6: the frontend defines no thresholds/weights of its own — all
judgement values live here and travel to the UI inside API JSON.
"""

# --- scoring ---------------------------------------------------------------
GOOD_THRESHOLD = 0.55
HARD_MEET_THRESHOLD = 0.60

# --- coverage --------------------------------------------------------------
OVERLOAD_N = 3
REDUNDANT_T = 0.35
MINE_THRESHOLD = 0.50

# --- review loop -----------------------------------------------------------
MAX_REVIEW_ROUNDS = 2

# --- weights ---------------------------------------------------------------
WEIGHT_HARD = 1.0
WEIGHT_NICE = 0.5

# --- models ----------------------------------------------------------------
CHAT_MODEL = "qwen2.5:14b"
EMBED_MODEL = "bge-m3"
EMBED_DIM = 1024

# --- call tolerance --------------------------------------------------------
TIMEOUT_S = 120
MAX_RETRIES = 2
JSON_RETRY = 1

# The model-server base URL deliberately lives in pipeline/llm_client.py, not
# here: iron rule 4 requires the provider name and port to appear in that one
# file only, and appendix 2 marks the value "used by llm_client.py only".
