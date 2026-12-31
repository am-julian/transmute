package forge.ai;

import java.util.EnumSet;
import java.util.Set;

import forge.ai.simulation.FlatMonteCarloPicker;
import forge.game.ability.ApiType;
import forge.game.card.Card;
import forge.game.card.CardLists;
import forge.game.combat.CombatUtil;
import forge.game.phase.PhaseHandler;
import forge.game.phase.PhaseType;
import forge.game.player.Player;
import forge.game.replacement.ReplacementEffect;
import forge.game.replacement.ReplacementType;
import forge.game.spellability.SpellAbility;
import forge.game.staticability.StaticAbility;
import forge.game.trigger.Trigger;
import forge.game.trigger.TriggerType;
import forge.game.zone.ZoneType;

/**
 * Attack first, cast afterwards. Forge's strong AI cast 81% of its spells before combat on turns it attacked (144 games,
 * Dec 22), tapping the creatures that should have attacked. The owner's rules (Dec 22); nothing here names a card:
 *  - with something ready to attack, a sorcery-speed spell waits for the second main phase, unless it helps the attack
 *    (removal, a pump, haste, counters, a trigger in play that grows something, a body to saddle with), amplifies it
 *    (Ouroboroid's start of combat trigger, Isshin doubling attack triggers, a damage doubler) or makes mana;
 *  - a big creature that taps for mana (an earthbent land) isn't tapped for it before attackers are declared.
 * Forge's own classes call this through the edits in sim/ai-code-edits.json.
 */
public final class CombatFirst {
    static final int BIG = 3; // power from which a mana source is an attacker first

    private static final Set<ApiType> HELPS_ATTACK = EnumSet.of(ApiType.Pump, ApiType.PumpAll, ApiType.PutCounter,
            ApiType.PutCounterAll, ApiType.MultiplyCounter, ApiType.MoveCounter, ApiType.Proliferate, ApiType.Earthbend,
            ApiType.Animate, ApiType.AnimateAll, ApiType.Attach, ApiType.Protection, ApiType.ProtectionAll, ApiType.Untap,
            ApiType.UntapAll, ApiType.GainControl, ApiType.AddPhase, ApiType.Tap, ApiType.TapAll, ApiType.Fight,
            ApiType.Destroy, ApiType.DealDamage, ApiType.Goad, ApiType.Mana);
    private static final Set<ApiType> WIPES = EnumSet.of(ApiType.DestroyAll, ApiType.DamageAll, ApiType.SacrificeAll,
            ApiType.ChangeZoneAll);
    private static final Set<TriggerType> COMBAT_TRIGGERS = EnumSet.of(TriggerType.Attacks, TriggerType.AttackersDeclared,
            TriggerType.DamageDone, TriggerType.DamageDoneOnce, TriggerType.AttackerUnblocked);

    private CombatFirst() { }

    static boolean beforeAttack(final Player ai) {
        final PhaseHandler ph = ai.getGame().getPhaseHandler();
        return ph.isPlayerTurn(ai) && ph.getPhase() != null && ph.getPhase().isBefore(PhaseType.COMBAT_DECLARE_ATTACKERS);
    }

    static boolean canAttack(final Card c) {
        return c.isCreature() && c.getNetPower() > 0 && CombatUtil.canAttack(c);
    }

    /** Is this mana source worth more as an attacker this turn? */
    public static boolean holds(final Player ai, final Card source) {
        if (!source.isInZone(ZoneType.Battlefield) || !source.isCreature() || source.getNetPower() < BIG
                || !beforeAttack(ai) || !canAttack(source)) {
            return false;
        }
        int mana = 0;
        for (final SpellAbility m : source.getManaAbilities()) {
            m.setActivatingPlayer(ai);
            mana = Math.max(mana, m.amountOfManaGenerated(true));
        }
        return source.getNetPower() > 2 * mana;
    }

    /** Should this spell wait for the second main phase? */
    public static boolean waits(final Player ai, final SpellAbility sa) {
        final Card host = sa.getHostCard();
        if (host == null || !sa.isSpell() || host.isInstant() || !ai.getManaPool().isEmpty()
                || CardLists.count(ai.getCreaturesInPlay(), CombatFirst::canAttack) == 0) {
            return false;
        }
        for (SpellAbility a = sa; a != null; a = a.getSubAbility()) {
            if (a.getApi() != null && WIPES.contains(a.getApi())) {
                return true; // hit first, then sweep
            }
        }
        if (FlatMonteCarloPicker.isInteraction(sa) || helps(sa) || boardReacts(ai, sa) || SaddleFodder.feeds(ai, host)) {
            return false;
        }
        if (host.isPermanent()) {
            return !makesManaNow(host) && !permanentHelps(host) && !ComputerUtil.castPermanentInMain1(ai, sa);
        }
        return !ComputerUtil.castSpellInMain1(ai, sa);
    }

    static boolean helps(final SpellAbility first) {
        for (SpellAbility a = first; a != null; a = a.getSubAbility()) {
            if (a.getApi() != null && HELPS_ATTACK.contains(a.getApi())) {
                return true;
            }
        }
        return false;
    }

    static boolean makesManaNow(final Card c) {
        return !c.isCreature() && !c.getManaAbilities().isEmpty();
    }

    /** An enters trigger that helps, an anthem, or something that rewards or amplifies this turn's attack. */
    static boolean permanentHelps(final Card c) {
        for (final Trigger t : c.getTriggers()) {
            if (t.getParamOrDefault("AttackingPlayer", "").contains("Opponent") || t.getParamOrDefault("ValidPlayer", "").contains("Opponent")
                    || t.getParamOrDefault("ValidAttackers", "").contains("attackingYou")) {
                continue; // about their attacks, not ours
            }
            final boolean self = t.getParamOrDefault("ValidCard", t.getParamOrDefault("ValidSource", "")).contains("Card.Self");
            if (CopyValue.isEnters(t) ? helps(t.ensureAbility()) : !self && (COMBAT_TRIGGERS.contains(t.getMode())
                    || t.getMode() == TriggerType.Phase && t.getParamOrDefault("Phase", "").contains("BeginCombat"))) {
                return true;
            }
        }
        for (final StaticAbility st : c.getStaticAbilities()) {
            if (st.getParamOrDefault("Affected", "").contains("YouCtrl") && (st.hasParam("AddPower") || st.hasParam("AddKeyword"))) {
                return true;
            }
            final String again = st.getParamOrDefault("ValidMode", ""); // these triggers happen an additional time
            if (again.contains("Attack") || again.contains("Damage")) {
                return true;
            }
        }
        for (final ReplacementEffect re : c.getReplacementEffects()) {
            if (re.getMode() == ReplacementType.DamageDone && re.getParamOrDefault("ValidSource", "").contains("YouCtrl")) {
                return true; // our damage is doubled or tripled
            }
        }
        return false;
    }

    /** Does casting this, or the land it fetches, set off something in play that helps the attack (Toph earthbends)? */
    static boolean boardReacts(final Player ai, final SpellAbility sa) {
        final Card host = sa.getHostCard();
        boolean land = false;
        for (SpellAbility a = sa; a != null; a = a.getSubAbility()) {
            land |= a.getApi() == ApiType.ChangeZone && "Library".equals(a.getParam("Origin"))
                    && "Battlefield".equals(a.getParam("Destination"));
        }
        for (final Card c : ai.getCardsIn(ZoneType.Battlefield)) {
            for (final Trigger t : c.getTriggers()) {
                final String valid = t.getParamOrDefault("ValidCard", "Card");
                final boolean cast = t.getMode() == TriggerType.SpellCast
                        && !t.getParamOrDefault("ValidActivatingPlayer", "You").contains("Opponent")
                        && host.isValid(valid.split(","), ai, c, sa);
                final boolean enters = t.getMode() == TriggerType.ChangesZone && !CopyValue.isEnters(t)
                        && "Battlefield".equals(t.getParam("Destination"))
                        && (land && valid.contains("Land") || host.isPermanent() && host.isValid(valid.split(","), ai, c, sa));
                if ((cast || enters) && helps(t.ensureAbility())) {
                    return true;
                }
            }
        }
        return false;
    }
}
