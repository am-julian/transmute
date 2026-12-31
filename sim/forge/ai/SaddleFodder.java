package forge.ai;

import java.util.List;

import forge.game.ability.ApiType;
import forge.game.card.Card;
import forge.game.card.CardLists;
import forge.game.cost.CostPart;
import forge.game.cost.CostSacrifice;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.staticability.StaticAbility;
import forge.game.trigger.Trigger;
import forge.game.trigger.TriggerType;
import forge.game.zone.ZoneType;

/**
 * Who saddles a mount that sacrifices its saddler for cards (Gitrog). Forge taps its worst creature, which decides the
 * sacrifice before anyone thinks about it. The owner's rule (Dec 22): it is a trade. Would I turn this creature into X cards
 * and maybe X lands, where X is its power? A big plain body, always; a Lotus Cobra, for two cards when there are lands to
 * drop; a Sheoldred, only when the lands or an empty hand make it worth it. Saddle with the best trade, or not at all.
 * Values are in cards.
 */
public final class SaddleFodder {
    static final double LAND_DROP = 0.7;  // putting a land onto the battlefield, on top of having the card
    static final double LAND_SHARE = 0.38; // lands among the cards drawn
    static final int HAND = 7;            // cards past a full hand are worth less
    static final double EXTRA_CARD = 0.4;
    static final double EMPTY_HAND = 1.5; // extra reason to draw with at most one card in hand

    private SaddleFodder() { }

    /** Does this mount have a trigger that sacrifices what saddled it? */
    public static boolean eatsSaddlers(final Card mount) {
        for (final Trigger t : mount.getTriggers()) {
            final SpellAbility sa = t.ensureAbility();
            if (sa == null || sa.getPayCosts() == null) {
                continue;
            }
            for (final CostPart part : sa.getPayCosts().getCostParts()) {
                if (part instanceof CostSacrifice && part.getType().contains("SaddledThisTurn")) {
                    return true;
                }
            }
        }
        return false;
    }

    /** The creature to saddle with and then sacrifice, or null when no trade is good (so don't saddle). */
    public static Card pick(final Player ai, final List<Card> options, final int needed) {
        Card best = null;
        double top = 0;
        for (final Card c : options) {
            final double v = c.getNetPower() >= needed ? trade(ai, c) : 0;
            if (v > top) {
                top = v;
                best = c;
            }
        }
        return best;
    }

    /** What sacrificing this creature is worth, in cards; 0 or less means keep it. */
    static double trade(final Player ai, final Card c) {
        final int x = c.getNetPower();
        if (x < 1 || x >= ai.getCardsIn(ZoneType.Library).size() / 2) {
            return 0; // it draws that many: don't deck yourself
        }
        return gain(ai, x) - cost(c);
    }

    /**
     * Would this creature, cast now, be the one to saddle with? Saddling doesn't need an untapped turn on the battlefield,
     * so a big body cast before combat feeds the mount the same turn; cast after combat it is a turn late.
     */
    static boolean feeds(final Player ai, final Card creature) {
        if (!creature.isCreature() || CardLists.count(ai.getCreaturesInPlay(),
                m -> !m.isSaddled() && CombatFirst.canAttack(m) && eatsSaddlers(m)) == 0) {
            return false;
        }
        double top = 0;
        for (final Card c : ai.getCreaturesInPlay()) {
            if (!c.isTapped() && !eatsSaddlers(c)) {
                top = Math.max(top, trade(ai, c));
            }
        }
        return trade(ai, creature) > top;
    }

    /** X cards, and up to X lands from hand onto the battlefield. */
    static double gain(final Player ai, final int x) {
        final int hand = ai.getCardsIn(ZoneType.Hand).size();
        final int landsInHand = CardLists.count(ai.getCardsIn(ZoneType.Hand), Card::isLand);
        final double drops = Math.min(x, landsInHand + LAND_SHARE * x);
        return Math.min(x, HAND) + EXTRA_CARD * Math.max(0, x - HAND) + LAND_DROP * drops + (hand <= 1 ? EMPTY_HAND : 0);
    }

    /** The card itself, its body, and what it would go on doing. */
    static double cost(final Card c) {
        int good = 0;
        for (final Trigger t : c.getTriggers()) {
            final boolean dies = t.getMode() == TriggerType.ChangesZone && "Graveyard".equals(t.getParam("Destination"))
                    && t.getParamOrDefault("ValidCard", "").contains("Card.Self");
            final boolean eaten = t.getMode() == TriggerType.Sacrificed && t.getParamOrDefault("ValidCard", "").contains("Card.Self");
            // A keyword's own trigger (ascend, decayed) is not something the creature does for us every turn
            if (t.getKeyword() == null && !CopyValue.isEnters(t) && !dies && !eaten && !drawback(t.ensureAbility())) {
                good++;
            }
        }
        for (final StaticAbility st : c.getStaticAbilities()) {
            if (!st.getParamOrDefault("Affected", "").contains("Card.Self") && !st.getParamOrDefault("ValidCard", "").contains("Card.Self")) {
                good++; // helps more than itself
            }
        }
        return (c.isToken() ? 0 : 1) + c.getNetPower() / 3.0 + Math.min(2, good) * (0.5 + 0.4 * c.getCMC())
                + (c.getManaAbilities().isEmpty() ? 0 : 1);
    }

    /** "Discard a card", "sacrifice a creature": what a big body pays for its size. */
    static boolean drawback(final SpellAbility sa) {
        if (sa == null) {
            return true;
        }
        final ApiType api = sa.getApi();
        final boolean you = "You".equals(sa.getParamOrDefault("Defined", "You")) && !sa.usesTargeting();
        return you && sa.getSubAbility() == null
                && (api == ApiType.Discard || api == ApiType.Sacrifice || api == ApiType.LoseLife || api == ApiType.DealDamage);
    }
}
