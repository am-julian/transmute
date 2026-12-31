package forge.ai;

import java.util.ArrayList;
import java.util.List;

import forge.game.card.Card;
import forge.game.cost.Cost;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.zone.ZoneType;

/**
 * Cumulative upkeep. Forge pays it whenever it can, so a W/U deck paid six mana a turn to keep Mystic Remora while
 * holding a castable Sol Ring and creatures (game 20261223-141336-0-000, turn 33). The owner's rule (Dec 23): such a
 * permanent is worth keeping, so pay while it's cheap, and let it go once the upkeep stops us casting what we'd cast this
 * turn or grows past a sensible share of our mana, unless there is nothing in hand to cast anyway.
 *  - one mana: always pay;
 *  - nothing castable this turn (hand, commander with tax, graveyard, exile): pay (the mana has no other use);
 *  - four or more, or more than half our mana: let it go;
 *  - otherwise pay when it costs none of this turn's spells, or (at two) when we still cast something after paying.
 * Only mana upkeeps are decided here; others are left to Forge. Called from SpellAbilityAi.willPayUnlessCost (see
 * sim/ai-code-edits.json).
 */
public final class UpkeepCap {
    static final int CAP = 4;

    private UpkeepCap() { }

    public static boolean pays(final Player ai, final SpellAbility sa, final Cost cost) {
        final int n = cost.getTotalMana().getCMC();
        if (n <= 1) {
            return true;
        }
        final int mana = ComputerUtilMana.getAvailableManaEstimate(ai, true);
        if (n > mana) {
            return false;
        }
        final List<Integer> spells = castable(ai, mana);
        if (spells.isEmpty()) {
            return true;
        }
        if (n >= CAP || 2 * n > mana) {
            return false;
        }
        final int all = spend(spells, mana);
        final int after = spend(spells, mana - n);
        return after == all || n == 2 && after > 0;
    }

    /** What the cards we could cast this turn cost (the cheapest way to cast each), with this much mana or less. */
    static List<Integer> castable(final Player ai, final int mana) {
        final List<Integer> out = new ArrayList<>();
        for (final int cost : spellCosts(ai, false).values()) {
            if (cost <= mana) {
                out.add(cost);
            }
        }
        return out;
    }

    /**
     * Every card we could cast this turn with the mana we have now (colours included, timing aside; no X spells or spells
     * with nothing to target), with what it would cost now: the hand, our commander in
     * the command zone (with its tax), and cards we may cast from the graveyard or exile (flashback, foretell, "you may cast
     * it"). The cheapest way to cast each card counts. Without instant-speed interaction when that is held back anyway.
     */
    public static java.util.Map<Card, Integer> spellCosts(final Player ai, final boolean skipInteraction) {
        final java.util.Map<Card, Integer> out = new java.util.HashMap<>();
        final List<Card> cards = new ArrayList<>(ai.getCardsIn(ZoneType.Hand));
        for (final Card c : ai.getCardsIn(ZoneType.Command)) {
            if (c.isCommander()) {
                cards.add(c);
            }
        }
        cards.addAll(ai.getCardsIn(ZoneType.Graveyard));
        cards.addAll(ai.getGame().getCardsIn(ZoneType.Exile));
        for (final Card c : cards) {
            if (c.isLand()) {
                continue;
            }
            final boolean fromHand = c.isInZone(ZoneType.Hand);
            for (final SpellAbility sa : c.getAllPossibleAbilities(ai, false)) {
                if (!sa.isSpell()) {
                    continue;
                }
                try {
                    sa.setActivatingPlayer(ai);
                    if (!fromHand && (!sa.getRestrictions().checkZoneRestrictions(c, sa)
                            || !sa.getRestrictions().checkActivatorRestrictions(c, sa))) {
                        continue;
                    }
                    if (skipInteraction && (c.isInstant() || c.hasKeyword(forge.game.keyword.Keyword.FLASH))
                            && forge.ai.simulation.FlatMonteCarloPicker.isInteraction(sa)) {
                        continue;
                    }
                    if (sa.costHasManaX() || sa.usesTargeting() && !sa.getTargetRestrictions().hasCandidates(sa)
                            || !ComputerUtilMana.canPayManaCost(sa, ai, 0, false)) {
                        continue; // an X spell, nothing to target, or mana (colours included) we don't have
                    }
                    final int cost = ComputerUtilMana.calculateManaCost(sa.getPayCosts(), sa, ai, true, 0, false)
                            .getConvertedManaCost();
                    out.merge(c, cost, Math::min);
                } catch (final RuntimeException e) {
                    // a cost that can't be worked out here: leave the card out
                }
            }
        }
        return out;
    }

    /** The most mana these spells can use within the budget (a small subset sum: hands are small). */
    static int spend(final List<Integer> costs, final int budget) {
        if (budget <= 0) {
            return 0;
        }
        final boolean[] can = new boolean[budget + 1];
        can[0] = true;
        for (final int c : costs) {
            for (int m = budget; m >= c; m--) {
                can[m] |= can[m - c];
            }
        }
        for (int m = budget; m > 0; m--) {
            if (can[m]) {
                return m;
            }
        }
        return 0;
    }
}
