"""Unattended benchmark campaign: frozen manifests, receipts, isolated grading and ratings.

The plan this package implements is docs/CAMPAIGN_PLAN.md. One coordinator (runner.run_campaign)
prepares data, runs paired baselines, compares development candidates, grades in isolation and
publishes reports without human input. Nothing here deploys, merges or applies a repair package.
"""
