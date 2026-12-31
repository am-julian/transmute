#!/usr/bin/env python3
"""Offline checks for pipeline/links.py: what it reads from a game log, and how hands are seeded. Needs no card data."""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import links  # noqa: E402
import sim  # noqa: E402

GITROG = "Whenever The Gitrog deals combat damage to a player, you may sacrifice a creature that saddled it this turn. If you do, draw X cards."
CASES = [  # (what, log lines, expected edges, expected offers)
    ("an opponent's wheel feeds our Tithe",
     ["Add To Stack: P1-b cast Wheel of Fortune", "Resolve Stack: Wheel of Fortune (9) - Each player discards their hand, then draws seven cards.",
      "Add To Stack: P0-a triggered Smothering Tithe", "Add To Stack: P0-a triggered Smothering Tithe",
      "Resolve Stack: Whenever an opponent draws a card, that player may pay {2}. [Player: P1-b]",
      "Resolve Stack: Whenever an opponent draws a card, that player may pay {2}. [Player: P1-b]"],
     {(0, "Smothering Tithe", 1, "Wheel of Fortune"): 2}, {}),
    ("a land drop, not the basic's name",
     ["Land: P0-a played Forest (3)", "Add To Stack: P0-a triggered Omnath, Locus of Rage",
      "Resolve Stack: Landfall - create a 5/5. [Zone Changer: Forest (3)]"],
     {(0, "Omnath, Locus of Rage", 0, links.LAND_DROP): 1}, {}),
    ("a land's own enters ability isn't a link",
     ["Land: P0-a played Bojuka Bog (3)", "Add To Stack: P0-a triggered Bojuka Bog",
      "Resolve Stack: When this land enters, exile target player's graveyard. [Zone Changer: Bojuka Bog (3)]"], {}, {}),
    ("a countered spell doesn't take the trigger's place",
     ["Add To Stack: P0-a triggered Blood Artist", "Add To Stack: P1-b cast Big Spell",
      "Resolve Stack: Whenever a creature dies, target player loses 1 life. [Zone Changer: Bear (4)]"],
     {(0, "Blood Artist", -1, "Bear"): 1}, {}),
    ("a new phase clears the cause",
     ["Add To Stack: P0-a cast Bear", "Resolve Stack: Bear - Creature 2 / 2", "Phase: P0-a's End step",
      "Add To Stack: P0-a triggered Clock", "Resolve Stack: At the beginning of your end step, draw a card. [Phase: P0-a]"], {}, {}),
    ("the AI declines Gitrog's sacrifice",
     ["Damage: The Gitrog (5) deals 6 combat damage to P1-b.", "Life: Life: P1-b 40 > 34", "Add To Stack: P0-a triggered The Gitrog",
      f"Resolve Stack: {GITROG} [Damage Source: The Gitrog (5), Damaged: P1-b]"], {}, {(0, "The Gitrog"): (1, 0)}),
    ("the AI takes it",
     ["Add To Stack: P0-a triggered The Gitrog", "Zone Change: Bear (4) was put into Graveyard from Battlefield.",
      f"Resolve Stack: {GITROG} [Damage Source: The Gitrog (5), Damaged: P1-b]"], {}, {(0, "The Gitrog"): (1, 1)}),
]


def main():
    bad = []
    for what, log, edges, offers in CASES:
        r = links.read_log(log)
        got = {tuple(e[:4]): e[4] for e in r["edges"]}, {tuple(o[:2]): tuple(o[2:]) for o in r["offers"]}
        if got != (edges, offers):
            bad.append(f"{what}: got {got}")

    r = links.read_log(["Turn: Turn 5 (P2-toph@1)", "Damage: Secret Tunnel (7) deals 12 combat damage to P0-a.",
                        "Damage: Bear (8) deals 2 damage to Secret Tunnel (7)."])
    if r["hits"] != [[2, "Secret Tunnel", 12]]:
        bad.append(f"combat damage to a player: got {r['hits']}")
    cmd = "Toph, Hardheaded Teacher"
    gs = [{"id": "g1", "seats": ["t", "x"], "winner": 0}, {"id": "g2", "seats": ["x", "t"], "winner": 0}]
    seen = {"g1": {"0": {"seen": ["Crop Rotation", "Hardened Scales"]}}, "g2": {"1": {"seen": ["Secret Tunnel"]}}}
    text = "\n".join(links.lines_section(gs, {"g1": {"hits": [[0, "Secret Tunnel", 12]]}}, seen, {"t": [cmd]}))
    if "every step: 1 games. Win rate 100% of 1, against 0% of 1" not in text or "hit a player in 1 games, for 12" not in text:
        bad.append(f"the Secret Tunnel line is misread:\n{text}")

    hand = {"seat": 0, "enabler": "Swordtooth", "payoff": "Gitrog", "arm": "both", "in": ["Swordtooth"], "out": []}
    text = "\n".join(links.seeded_section([{"id": "g", "seats": ["t"], "winner": 0, "hand": hand}], {},
                                          {"g": {"0": {"open": ["Swordtooth"], "seen": []}}}))
    if "| both | 1 | 100% | ? | 0 |" not in text:
        bad.append(f"a link with no triggers must show ?, not 0:\n{text}")

    data = json.loads(links.CURATED.read_text())
    ids = [l["id"] for l in data["links"]]
    if len(ids) != len(set(ids)):
        bad.append("data/links.json repeats a link id")
    link = next(l for l in data["links"] if l["id"] == "power-matters")
    a, b, cmd = link["enablers"][0], link["payoffs"][0], "The Gitrog, Ravenous Ride"
    deck = {"id": "d", "commanders": [cmd], "main": [(1, a), (1, b)]}
    kinds = {frozenset((t["enabler"], t["payoff"])): set(t["arms"]) for t in links.trials(deck)}
    if kinds.get(frozenset((a, b))) != {"both", "enabler", "payoff", "neither"}:
        bad.append("two main-deck cards should have four arms")
    if kinds.get(frozenset((a, cmd))) != {"both", "neither"}:
        bad.append("a link with the commander should have two arms")
    if any(t["link"] == "gitrog-spinner" for t in links.trials({**deck, "main": [(1, "Spinner of Souls")]})) != \
            any(l["id"] == "gitrog-spinner" and l["verdict"] != "proposed" for l in data["links"]):
        bad.append("proposed links must not get seeded games")
    other = {"id": "x", "commanders": ["Krenko, Mob Boss"], "main": [(1, a)]}
    hands = sim.seed_hands([[deck, other]] * 40 + [[other, other]] * 40, 0.3, [], random.Random(1), None)
    if len(hands) != 24 or any(i >= 40 or h["seat"] != 0 for i, h in hands.items()):
        bad.append(f"30% of 80 pods, only where a link can be tested: got {len(hands)}")
    if any(set(h["in"]) & set(h["out"]) for h in hands.values()):
        bad.append("a card is asked both in and out of a hand")
    if not links.seeded_ok({"in": ["A // B"], "out": ["C"]}, ["A", "D"]) or links.seeded_ok({"in": ["A"], "out": ["C"]}, ["A", "C"]):
        bad.append("seeded_ok misreads an opening hand")
    if sim.unseeded([{"id": 1}, {"id": 2, "hand": {}}, {"id": 3, "hand": {"seat": 0}}]) != [{"id": 1}, {"id": 2, "hand": {}}]:
        bad.append("seeded games must stay out of ratings")
    print("\n".join(bad) or "links_check: ok")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
