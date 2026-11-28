"""The JLPT levels and the label languages, declared once for the pipeline,
the tools and the office."""

# Easiest first, the order levels are taught and listed in.
JLPT: tuple[str, ...] = ("N5", "N4", "N3", "N2", "N1")

# The languages sense labels are written in (content/sense_labels.json).
LABEL_LOCALES: tuple[str, ...] = ("en", "fr", "de")
