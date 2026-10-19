"""Metadata for irradpy2 irradiance separation models."""

MODEL_LABELS = {
    "boland": "Boland",
    "disc": "DISC",
    "erbs": "Erbs",
    "engerer2": "Engerer2",
    "orgill_hollands": "Orgill-Hollands",
    "yang4": "Yang4",
    "louche": "Louche",
}

MODEL_ALIASES = {
    "boland2001": "boland",
    "discmaxwell": "disc",
    "maxwelldisc": "disc",
    "erbs1982": "erbs",
    "engerer": "engerer2",
    "orgillhollands": "orgill_hollands",
    "orgillandhollands": "orgill_hollands",
    "yang": "yang4",
    "yang2021": "yang4",
    "louche1991": "louche",
}

# Supported input temporal resolutions [minutes].
# Models not listed here can use the current input resolution or a user-requested coarser resolution.
SUPPORTED_AVERAGING_PERIODS = {
    "boland": {15, 60},
    "engerer2": {1, 5, 10, 15, 30, 60, 1440},
    "yang4": {1},
}