package forge.ai.ability;

import java.util.regex.Pattern;

import forge.ai.AiAbilityDecision;
import forge.ai.AiPlayDecision;
import forge.ai.ComputerUtilCard;
import forge.ai.ComputerUtilCost;
import forge.ai.SpellAbilityAi;
import forge.game.ability.AbilityUtils;
import forge.game.ability.ApiType;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.card.CardLists;
import forge.game.keyword.Keyword;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.zone.ZoneType;

/**
 * Which land Forge's AI earthbends. Replaces Forge's class of the same name (it comes first on the class path; see
 * sim.py), which always spreads counters over untapped basics. The owner's rules (Dec 22):
 *  - a small earthbend goes on a fetch land that can be cracked now: it comes back, for another landfall;
 *  - a deck where power matters (Toph) keeps growing one land, best of all one that can't be blocked (Secret Tunnel) or
 *    has vigilance (Rumble Arena);
 *  - any other deck (Badgermole Cub's) spreads out to more lands, as Forge does.
 */
public class EarthbendAi extends SpellAbilityAi {
    static final Pattern POWER_MATTERS = Pattern.compile(
            "greatest power|total power|power [4-9] or greater|(?:equal to|X is) [^.]{0,40}power", Pattern.CASE_INSENSITIVE);
    static final int POWER_DECK = 8;    // power-matters cards that make it the deck's plan
    static final int UNBLOCKABLE = 6;   // worth this much power when choosing which land to grow
    static final int VIGILANCE = 2;

    static boolean powerDeck(final Player ai) {
        return CardLists.count(ai.getAllCards(), c -> !c.isToken() && ai.equals(c.getOwner())
                && POWER_MATTERS.matcher(String.valueOf(c.getOracleText())).find()) >= POWER_DECK;
    }

    static boolean crackable(final Card land) {
        if (land.isCreature()) {
            return false; // earthbent already: crack it, don't grow it
        }
        for (final SpellAbility ab : land.getAllSpellAbilities()) {
            if (ab.isActivatedAbility() && ab.getApi() == ApiType.ChangeZone && "Library".equals(ab.getParam("Origin"))
                    && ComputerUtilCost.isSacrificeSelfCost(ab.getPayCosts()) && !ab.getPayCosts().hasManaCost()
                    && ComputerUtilCost.canPayCost(ab, land.getController(), false)) {
                return true;
            }
        }
        return false;
    }

    static int worthGrowing(final Card land) {
        int score = land.isCreature() ? land.getNetPower() : 0;
        if (String.valueOf(land.getOracleText()).contains("This land can't be blocked")) {
            score += UNBLOCKABLE;
        }
        if (land.hasKeyword(Keyword.VIGILANCE)) {
            score += VIGILANCE;
        }
        return score;
    }

    /** Earthbending makes a creature 0/0 plus counters, so one with power of its own (Ashaya makes them lands) shrinks. */
    static boolean shrinks(final Card land) {
        return land.isCreature() && land.getCurrentPower() > 0;
    }

    static Card choose(final Player ai, final CardCollection all, final int counters) {
        final CardCollection growing = CardLists.filter(all, c -> !shrinks(c));
        final CardCollection lands = growing.isEmpty() ? all : growing;
        final CardCollection fetches = CardLists.filter(lands, EarthbendAi::crackable);
        if (counters <= 2 && !fetches.isEmpty()) {
            return ComputerUtilCard.getBestLandToAnimate(fetches);
        }
        if (powerDeck(ai)) {
            int best = 0;
            for (final Card c : lands) {
                best = Math.max(best, worthGrowing(c));
            }
            final int top = best;
            return ComputerUtilCard.getBestLandToAnimate(CardLists.filter(lands, c -> worthGrowing(c) == top));
        }
        return ComputerUtilCard.getBestLandToAnimate(lands);
    }

    @Override
    protected AiAbilityDecision canPlay(final Player ai, final SpellAbility sa) {
        final CardCollection lands = CardLists.filter(ai.getCardsIn(ZoneType.Battlefield),
                c -> c.isLand() && c.canBeTargetedBy(sa));
        if (lands.isEmpty()) {
            return new AiAbilityDecision(0, AiPlayDecision.AnotherTime);
        }
        final int counters = AbilityUtils.calculateAmount(sa.getHostCard(), sa.getParamOrDefault("Num", "1"), sa);
        sa.resetTargets();
        sa.getTargets().add(choose(ai, lands, counters));
        return new AiAbilityDecision(100, AiPlayDecision.WillPlay);
    }

    @Override
    protected AiAbilityDecision doTriggerNoCost(final Player ai, final SpellAbility sa, final boolean mandatory) {
        return canPlay(ai, sa); // unwilling only when there is no land to target
    }
}
