package forge.ai;

import java.util.List;

import forge.ai.simulation.FlatMonteCarloPicker;
import forge.game.Game;
import forge.game.ability.ApiType;
import forge.game.card.Card;
import forge.game.cost.Cost;
import forge.game.cost.CostPart;
import forge.game.cost.CostPartMana;
import forge.game.cost.CostSacrifice;
import forge.game.keyword.Keyword;
import forge.game.phase.PhaseHandler;
import forge.game.phase.PhaseType;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.zone.ZoneType;

/**
 * "Pay N, sacrifice this: draw a card" (Clues and the like). Forge's strong AI built a dozen Clues and cracked about one
 * (8 cracks in 60 games, Dec 23): the Monte Carlo evaluator scores any noncreature permanent at 50 points and a card in
 * hand at 5, so cracking always looked like a loss, and on its own turn the heuristics only cracked with an empty hand.
 * The owner's rule (Dec 23): spend mana that would otherwise go unused on them, at the end of the turn before ours and in
 * our second main phase when nothing in hand is worth casting, keeping mana for instant-speed interaction in hand.
 * A W/U flicker deck also spent every second main phase flickering its Clue maker, so with three or more Clues out the
 * cracks come before abilities that make more of them (see last).
 * Forge's own classes call this through the edits in sim/ai-code-edits.json.
 */
public final class ClueCrack {
    /** What the evaluator scores such a token at: a little under the card it turns into (a card in hand scores 5). */
    public static final int VALUE = 4;

    private ClueCrack() { }

    /** A noncreature, nonland permanent's ability that costs only mana and sacrificing itself, and draws for us. */
    public static boolean isCrack(final SpellAbility sa) {
        if (sa == null || sa.getApi() != ApiType.Draw || sa.usesTargeting() || sa.getSubAbility() != null
                || !"You".equals(sa.getParamOrDefault("Defined", "You"))) {
            return false;
        }
        final Card host = sa.getHostCard();
        final Cost cost = sa.getPayCosts();
        // a token and nothing more (Clue): Commander's Sphere or a Curse that sacrifices to draw is kept for what it does
        if (host == null || cost == null || !host.isToken() || host.isCreature() || host.isLand()
                || !host.getManaAbilities().isEmpty() || !host.isInZone(ZoneType.Battlefield)) {
            return false;
        }
        boolean sacSelf = false;
        for (final CostPart part : cost.getCostParts()) {
            if (part instanceof CostSacrifice && part.payCostFromSource()) {
                sacSelf = true;
            } else if (!(part instanceof CostPartMana)) {
                return false; // a discard (Blood), a tap or life is another trade
            }
        }
        return sacSelf;
    }

    /** A token that is nothing but such an ability: worth about the card it becomes, not a 50-point permanent. */
    public static boolean isSpareDraw(final Card c) {
        if (!c.isToken() || c.isCreature() || c.isLand() || !c.getStaticAbilities().isEmpty() || !c.getTriggers().isEmpty()
                || !c.getManaAbilities().isEmpty()) {
            return false;
        }
        boolean crack = false;
        for (final SpellAbility sa : c.getSpellAbilities()) {
            if (!isCrack(sa)) {
                return false;
            }
            crack = true;
        }
        return crack;
    }

    /** From this many, cracking comes before making more of them: Clues that are never cracked are worth nothing. */
    static final int PILE = 3;

    /**
     * In our second main phase the cracks come after the spells in hand, so they only happen once nothing there was worth
     * casting. With a pile of them they also come before abilities that make more Clues (investigating, or flickering a
     * creature that investigates as it enters: a deck that did that every turn tapped out making Clues it never cracked);
     * with fewer they go last.
     */
    public static void last(final Player ai, final List<SpellAbility> sorted) {
        if (!ai.getGame().getPhaseHandler().is(PhaseType.MAIN2, ai)) {
            return;
        }
        final List<SpellAbility> cracks = new java.util.ArrayList<>();
        sorted.removeIf(sa -> isCrack(sa) && cracks.add(sa));
        if (cracks.isEmpty()) {
            return;
        }
        int pile = 0;
        for (final Card c : ai.getCardsIn(ZoneType.Battlefield)) {
            for (final SpellAbility sa : c.getSpellAbilities()) {
                if (isCrack(sa)) {
                    pile++;
                    break;
                }
            }
        }
        if (pile < PILE) {
            sorted.addAll(cracks);
            return;
        }
        final boolean blinkMakes = blinkMakesClues(ai);
        final List<SpellAbility> makers = new java.util.ArrayList<>();
        sorted.removeIf(sa -> !sa.isSpell() && !sa.isManaAbility() && makesClues(sa, blinkMakes) && makers.add(sa));
        sorted.addAll(cracks);
        sorted.addAll(makers);
    }

    /** An activated ability that makes more Clues: it investigates, or flickers while something of ours investigates on entering. */
    static boolean makesClues(final SpellAbility sa, final boolean blinkMakes) {
        for (SpellAbility a = sa; a != null; a = a.getSubAbility()) {
            if (a.getApi() == ApiType.Investigate) {
                return true;
            }
            if (blinkMakes && a.getApi() == ApiType.ChangeZone && "Battlefield".equals(a.getParam("Origin"))
                    && "Exile".equals(a.getParam("Destination"))) {
                return true;
            }
        }
        return false;
    }

    /** Do we control a permanent whose enters trigger investigates? */
    static boolean blinkMakesClues(final Player ai) {
        for (final Card c : ai.getCardsIn(ZoneType.Battlefield)) {
            for (final forge.game.trigger.Trigger t : c.getTriggers()) {
                if (CopyValue.isEnters(t)) {
                    for (SpellAbility a = t.ensureAbility(); a != null; a = a.getSubAbility()) {
                        if (a.getApi() == ApiType.Investigate) {
                            return true;
                        }
                    }
                }
            }
        }
        return false;
    }

    /** Crack now? Null when this isn't such an ability (Forge's own logic decides). */
    public static AiAbilityDecision decide(final Player ai, final SpellAbility sa) {
        if (!isCrack(sa)) {
            return null;
        }
        final Game game = ai.getGame();
        final PhaseHandler ph = game.getPhaseHandler();
        final int cost = sa.getPayCosts().getTotalMana().getCMC();
        if (!game.getStack().isEmpty() || spare(ai) < cost) {
            return new AiAbilityDecision(0, AiPlayDecision.AnotherTime);
        }
        if (!ph.isPlayerTurn(ai)) {
            // the mana untaps in a moment anyway
            return ph.is(PhaseType.END_OF_TURN) && ph.isPlayerNextTurn(ai)
                    ? new AiAbilityDecision(100, AiPlayDecision.WillPlay) : new AiAbilityDecision(0, AiPlayDecision.AnotherTime);
        }
        if (ph.is(PhaseType.MAIN2)) {
            // under Monte Carlo the crack is a candidate next to the spells, whatever the order: a spell we can still cast
            // comes first, so the crack waits for the mana that is left over
            final int spare = spare(ai);
            for (final int c : UpkeepCap.spellCosts(ai, true).values()) {
                if (c <= spare) {
                    return new AiAbilityDecision(0, AiPlayDecision.AnotherTime);
                }
            }
            return new AiAbilityDecision(90, AiPlayDecision.WillPlay);
        }
        if (ph.getPhase().isAfter(PhaseType.DRAW) && ai.getCardsIn(ZoneType.Hand).isEmpty()) {
            return new AiAbilityDecision(90, AiPlayDecision.WillPlay); // last in the list (see last): nothing better to cast
        }
        return new AiAbilityDecision(0, AiPlayDecision.AnotherTime);
    }

    /** Untapped mana, less what the dearest instant-speed answer in hand needs. */
    static int spare(final Player ai) {
        int keep = 0;
        for (final Card c : ai.getCardsIn(ZoneType.Hand)) {
            if (c.isLand() || !c.isInstant() && !c.hasKeyword(Keyword.FLASH)) {
                continue;
            }
            for (final SpellAbility s : c.getSpells()) {
                s.setActivatingPlayer(ai);
                if (FlatMonteCarloPicker.isInteraction(s)) {
                    keep = Math.max(keep, s.getPayCosts().getTotalMana().getCMC());
                }
            }
        }
        return ComputerUtilMana.getAvailableManaEstimate(ai, true) - keep;
    }
}
