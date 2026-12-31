package forge.ai;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

import forge.game.ability.ApiType;
import forge.game.card.Card;
import forge.game.card.CardLists;
import forge.game.card.CounterEnumType;
import forge.game.keyword.Keyword;
import forge.game.player.Player;
import forge.game.spellability.AbilitySub;
import forge.game.spellability.SpellAbility;
import forge.game.zone.ZoneType;

/**
 * "Choose two" sweepers whose modes each destroy a kind of permanent (Austere Command). Forge approves a "choose two" only
 * when each mode on its own passes the board-wipe check, so a mode that also hits our artifacts or small creatures sinks
 * the pair and the spell is never cast: a W/U deck held one for many turns with 7-9 lands while "creatures with mana
 * value 4 or greater" plus another mode would have killed the opponents' threats and kept its own small creatures
 * (20261223-141849-2-000). The owner's rule (Dec 23): weigh the best pair of modes as everything of the opponents' it
 * destroys minus everything of ours, and cast when that is clearly positive. Called from CharmAi and DestroyAllAi
 * through sim/ai-code-edits.json.
 */
public final class ModalSweep {
    static final double OURS = 1.5;      // our own losses weigh more: three opponents share the gain
    static final int MIN_NET = 300;      // about two good creatures
    static final int MEANINGFUL = 160;   // a creature better than a vanilla 2/2 (~150)
    static final int THREAT = 260;       // one creature worth a sweeper on its own

    private ModalSweep() { }

    /** A charm that picks at least two of several modes, every one of them a "destroy all ..." without targets. */
    public static boolean applies(final SpellAbility sa, final List<AbilitySub> choices, final int num, final int min) {
        if (sa.getApi() != ApiType.Charm || sa.isEntwine() || num < 2 || min != num || choices.size() <= num) {
            return false;
        }
        for (final AbilitySub sub : choices) {
            if (sub.getApi() != ApiType.DestroyAll || !sub.hasParam("ValidCards") || sub.usesTargeting()) {
                return false;
            }
        }
        return true;
    }

    /** The modes choose() picked: only these skip the single-mode check, not a list another branch of CharmAi made. */
    static final class Picked extends ArrayList<AbilitySub> {
        private static final long serialVersionUID = 1L;

        Picked(final List<AbilitySub> modes) {
            super(modes);
        }
    }

    /** Was this mode chosen by choose() for the spell it belongs to? Then the set was already weighed. */
    public static boolean chosen(final SpellAbility sub) {
        if (!(sub instanceof AbilitySub)) {
            return false;
        }
        final SpellAbility root = sub.getRootAbility();
        return root != sub && root.getChosenList() instanceof Picked && !root.getChosenList().isEmpty();
    }

    /** The best set of modes, or an empty list when no set is clearly worth the card. */
    public static List<AbilitySub> choose(final Player ai, final SpellAbility sa, final List<AbilitySub> choices, final int num) {
        List<AbilitySub> best = new ArrayList<>();
        double top = Double.NEGATIVE_INFINITY;
        for (final List<AbilitySub> pick : combinations(choices, num)) {
            final Set<Card> hit = new HashSet<>();
            for (final AbilitySub sub : pick) {
                sub.setActivatingPlayer(ai);
                hit.addAll(CardLists.getValidCards(ai.getGame().getCardsIn(ZoneType.Battlefield), sub.getParam("ValidCards"),
                        ai, sa.getHostCard(), sub));
            }
            double theirs = 0, ours = 0;
            int good = 0, biggest = 0;
            for (final Card c : hit) {
                if (!dies(c)) {
                    continue;
                }
                final int v = value(c);
                if (c.getController().equals(ai) || !c.getController().isOpponentOf(ai)) {
                    ours += v;
                } else {
                    theirs += v;
                    if (c.isCreature()) {
                        good += v >= MEANINGFUL ? 1 : 0;
                        biggest = Math.max(biggest, v);
                    }
                }
            }
            final double net = theirs - OURS * ours;
            if (net >= MIN_NET && (good >= 2 || biggest >= THREAT) && ours * 2 <= theirs && net > top) {
                top = net;
                best = pick;
            }
        }
        return best.isEmpty() ? new ArrayList<>() : new Picked(best);
    }

    static boolean dies(final Card c) {
        return !c.hasKeyword(Keyword.INDESTRUCTIBLE) && c.getCounters(CounterEnumType.SHIELD) == 0 && !c.hasSVar("SacMe")
                && c.canBeDestroyed();
    }

    /** Creatures by Forge's creature score; a bare token (Clue, Treasure) a little; other permanents by mana value. */
    static int value(final Card c) {
        if (c.isCreature()) {
            return ComputerUtilCard.evaluateCreature(c);
        }
        if (c.isLand()) {
            return 120;
        }
        if (c.isToken() && c.getCMC() == 0) {
            return 20;
        }
        return 50 + 30 * c.getCMC() + (c.isPlaneswalker() ? 100 : 0);
    }

    static List<List<AbilitySub>> combinations(final List<AbilitySub> from, final int k) {
        final List<List<AbilitySub>> out = new ArrayList<>();
        combine(from, k, 0, new ArrayList<>(), out);
        return out;
    }

    private static void combine(final List<AbilitySub> from, final int k, final int start, final List<AbilitySub> cur,
                                final List<List<AbilitySub>> out) {
        if (cur.size() == k) {
            out.add(new ArrayList<>(cur));
            return;
        }
        for (int i = start; i < from.size(); i++) {
            cur.add(from.get(i));
            combine(from, k, i + 1, cur, out);
            cur.remove(cur.size() - 1);
        }
    }
}
