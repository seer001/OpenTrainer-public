"""Training-analytics layer for the Garmin tracker.

Pure metric core (`metrics`, `athlete`, `constants`) is IO-free and unit-testable.
`db` owns SQLite loading + timezone conversion; the FastAPI layer is the only view.
"""
