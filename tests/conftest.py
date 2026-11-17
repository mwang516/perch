import os

# Tests run against the built-in defaults, never the developer's own settings.toml. Set before config loads.
os.environ["PERCH_SETTINGS"] = os.devnull
