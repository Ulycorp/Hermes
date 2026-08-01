"""Passerelles vers les systemes externes.

`gateways/execution/` est le **seul** composant autorise a ecrire chez le
broker (MASTER section 22). Aucun agent, aucun moteur, aucun service metier
ne contourne cette frontiere.
"""
