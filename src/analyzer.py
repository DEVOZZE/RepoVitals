"""Insight computation layer.

Responsibility: take the structured data produced by ``git_parser`` and derive
insights such as contributor activity, file hotspots, and repository health.

This module never calls Git directly. It works only on parsed data, which
keeps it fast, deterministic, and easy to unit test.

Not implemented yet: scheduled for the analysis phases.
"""
