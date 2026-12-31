package forge.ai;

import java.util.List;

import forge.game.ability.ApiType;
import forge.game.card.Card;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.trigger.Trigger;
import forge.game.trigger.TriggerType;

/**
 * What one more copy of a creature is worth, for Auras that copy what they enchant (Springheart Nantuko). Nothing here
 * names a card. The owner's rule (Dec 22): put it on whatever you'd want the most copies of. A copy is worth its enters
 * triggers plus what it adds for good (a land, mana, a body, abilities). A copy of a legendary creature is lost to the
 * legend rule, so only its enters triggers count, and they have to be good enough by themselves.
 * Forge's own classes call this through the edits in sim/ai-code-edits.json.
 */
public final class CopyValue {
    static final double WORTH_ENCHANTING = 1.5;    // less than this and Nantuko is better cast as a creature
    static final double WORTH_LOSING_THE_COPY = 3; // enters triggers this good are worth {1}{G}, even if the copy dies

    private CopyValue() { }

    /** Does this permanent have a trigger that copies the creature it's attached to? */
    public static boolean copiesEnchanted(final Card aura) {
        for (final Trigger t : aura.getTriggers()) {
            for (SpellAbility sa = t.ensureAbility(); sa != null; sa = sa.getSubAbility()) {
                if (sa.getApi() == ApiType.CopyPermanent && "Enchanted".equals(sa.getParam("Defined"))) {
                    return true;
                }
            }
        }
        return false;
    }

    /** The creature we'd most want copies of, or null when none is worth it. */
    public static Card best(final Player ai, final List<Card> options) {
        Card best = null;
        double top = 0;
        for (final Card c : options) {
            if (!c.isCreature() || !ai.equals(c.getController())) {
                continue;
            }
            final double v = value(c);
            if (v >= WORTH_ENCHANTING && v > top) {
                top = v;
                best = c;
            }
        }
        return best;
    }

    /** Pay for a copy the legend rule will take away? Only for its enters triggers. */
    public static boolean worthLosing(final Card legend) {
        return enters(legend) >= WORTH_LOSING_THE_COPY;
    }

    /** Under the legend rule, keep the one wearing the Aura, so it goes on making copies. Null: no preference. */
    public static Card legendToKeep(final Iterable<Card> options) {
        for (final Card c : options) {
            for (final Card aura : c.getEnchantedBy()) {
                if (c.getController().equals(aura.getController()) && copiesEnchanted(aura)) {
                    return c;
                }
            }
        }
        return null;
    }

    static double value(final Card c) {
        final boolean copyDies = c.getType().isLegendary() && !c.ignoreLegendRule();
        return enters(c) + (copyDies ? 0 : lasting(c));
    }

    static boolean isEnters(final Trigger t) {
        return t.getMode() == TriggerType.ChangesZone && "Battlefield".equals(t.getParam("Destination"))
                && t.getParamOrDefault("ValidCard", "").contains("Card.Self");
    }

    static double enters(final Card c) {
        double v = 0;
        for (final Trigger t : c.getTriggers()) {
            if (isEnters(t)) {
                for (SpellAbility sa = t.ensureAbility(); sa != null; sa = sa.getSubAbility()) {
                    v += effect(sa);
                }
            }
        }
        return v;
    }

    static double effect(final SpellAbility sa) {
        final ApiType api = sa.getApi();
        if (api == null) {
            return 0;
        }
        switch (api) {
            case Draw:
                return 2.5 * number(sa.getParamOrDefault("NumCards", "1"));
            case ChangeZone:
                return "Battlefield".equals(sa.getParam("Destination")) ? 4 : 2.5; // ramp or reanimation; else a tutor or removal
            case Earthbend:
            case Destroy:
            case CopyPermanent:
                return 3;
            case Token:
                return 2.5;
            case Mana:
                return 2;
            case Sacrifice:
                return sa.hasParam("Defined") ? 1.5 : 0; // with nobody named, it is its own drawback
            case Cleanup:
                return 0;
            default:
                return 1.5;
        }
    }

    static int number(final String n) {
        try {
            return Math.min(4, Integer.parseInt(n));
        } catch (final NumberFormatException e) {
            return 1; // X: count it as one
        }
    }

    /** What a copy adds for good. Counters aren't copied, so an earthbent land's copy is just a land: ramp and a landfall. */
    static double lasting(final Card c) {
        double v = Math.min(4, 0.5 * Math.max(0, c.getBasePower()));
        if (c.isLand() && c.getBaseToughness() <= 0) {
            v += 4;
        } else if (!c.getManaAbilities().isEmpty()) {
            v += 3;
        }
        int abilities = c.getStaticAbilities().size();
        for (final Trigger t : c.getTriggers()) {
            abilities += isEnters(t) ? 0 : 1;
        }
        return v + Math.min(3, 1.5 * abilities);
    }
}
