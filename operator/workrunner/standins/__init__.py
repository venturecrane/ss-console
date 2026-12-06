"""File-backed stand-ins for every port, at no cost.

Each records every call in an SQLite file of its own (never the runner's), so a
duplicate send or call stays visible after the runner's process is killed.
"""
