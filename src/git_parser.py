"""Git data extraction layer.

Responsibility: run Git CLI commands against a repository and turn their raw
output into plain Python data structures (commits, authors, changed files).

This module talks to Git and nothing else. It does not compute statistics;
that belongs in ``analyzer``. Keeping the boundary strict means the analyzer
can be tested with hand-built data, without a real repository.

Not implemented yet: scheduled for the Git parsing phase.
"""
