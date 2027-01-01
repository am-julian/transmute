import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.TimeUnit;
import java.util.stream.Collectors;
import java.util.zip.GZIPOutputStream;

import com.google.common.eventbus.Subscribe;
import forge.deck.Deck;
import forge.deck.io.DeckSerializer;
import forge.game.*;
import forge.game.card.Card;
import forge.game.event.GameEventCardChangeZone;
import forge.game.event.GameEventTurnBegan;
import forge.game.event.GameEventTurnPhase;
import forge.game.phase.PhaseType;
import forge.game.player.Player;
import forge.game.player.RegisteredPlayer;
import forge.game.zone.PlayerZone;
import forge.game.zone.ZoneType;
import forge.model.FModel;
import forge.player.GamePlayerUtil;
import forge.util.MyRandom;
import forge.view.TimeLimitedCodeBlock;

/**
 * Plays Commander games between Forge AI players for Transmute's simulated-games batch (JUL-60).
 *
 * Usage: java -cp forge.jar:. TransmuteSim <pods file> [--mc] [--timeout SECONDS]
 * Each line of the pods file is one game: game id|seed|log path|deck.dck|deck.dck|... (2 to 4 decks, in seat order).
 * A last field hand=SEAT=+Card;-Card sets that seat's opening hand after mulligans: + cards are swapped in from the
 * library, - cards are swapped out, each for a card of the same kind (land or not) where there is one, so the hand keeps
 * its size and mostly its lands. The OPEN line shows the hand the game was really played with.
 * Each game's log (gzipped) holds every player's hand and board at the start and end of each of their turns, then
 * Forge's full game log, so any game can be audited. One line per game goes to stdout:
 *   RESULT <game id> <winning seat, 0-based, or -1 for a draw> <turns, all players together> <seconds>
 *   ERROR <game id> <what went wrong>        (a deck that won't load, an engine crash: not a result)
 * and before each RESULT, for every seat, the cards it saw (any of its cards that reached its hand, the stack or the
 * battlefield; not tokens or its commander) and its opening hand after mulligans, ';'-separated, printed names:
 *   SEEN <game id> <seat> <card;card;...>
 *   OPEN <game id> <seat> <card;card;...>
 *   EARLY <game id> <seat> <card;card;...>   (seen before its owner's 5th turn: the opening hand and 4 turns' draws)
 * A game that runs past the timeout is a draw, and the JVM then exits with status 3: Forge doesn't reliably stop a
 * game thread, so a stuck game could otherwise keep playing into the next game's log. The caller restarts the
 * remaining games in a fresh JVM.
 */
public class TransmuteSim {
    final Game game;
    final PrintStream out;
    final Map<Player, Set<String>> seen = new HashMap<>();
    final Map<Player, List<String>> open = new HashMap<>();
    final Map<Player, Set<String>> early = new HashMap<>();
    static final int EARLY_ROUNDS = 4;

    /** Before the owner's 5th turn: counted per player, so eliminations and extra turns don't stretch anyone's window. */
    static boolean isEarly(Player owner) { return owner.getTurn() <= EARLY_ROUNDS; }

    TransmuteSim(Game game, PrintStream out) { this.game = game; this.out = out; }

    boolean started = false;
    int seededSeat = -1;
    String[] seededCards = {};

    static boolean named(Card c, String name) { return paperName(c).equals(name) || c.getName().equals(name); }

    static void swap(PlayerZone hand, PlayerZone lib, Card out, Card in) {
        int at = lib.getCards().indexOf(in);
        lib.remove(in);
        hand.remove(out);
        hand.add(in);
        lib.add(out, at);
    }

    void seedHand(Player p) {
        PlayerZone hand = p.getZone(ZoneType.Hand), lib = p.getZone(ZoneType.Library);
        for (String want : seededCards) {
            String name = want.substring(1);
            boolean add = want.charAt(0) == '+';
            PlayerZone from = add ? lib : hand, to = add ? hand : lib;
            if (add && hand.contains((Card c) -> named(c, name))) continue;
            Card move = null;
            for (Card c : from.getCards()) if (named(c, name)) { move = c; break; }
            if (move == null) continue;
            final Card moving = move;
            List<Card> other = to.getCards().stream()
                    .filter(c -> Arrays.stream(seededCards).noneMatch(s -> named(c, s.substring(1)))).collect(Collectors.toList());
            List<Card> alike = other.stream().filter(c -> c.isLand() == moving.isLand()).collect(Collectors.toList());
            if (!alike.isEmpty()) other = alike;
            if (other.isEmpty()) continue;
            Card swapped = other.get(MyRandom.getRandom().nextInt(other.size()));
            if (add) swap(hand, lib, swapped, moving); else swap(hand, lib, moving, swapped);
        }
    }

    static String names(Collection<Card> cs) {
        return cs.stream().map(c -> c.getName() + (c.isLand() ? "" : "(" + c.getCMC() + ")")).sorted()
                .collect(Collectors.joining(", "));
    }

    static String paperName(Card c) {  // the printed name: front face for double-faced cards, "A // B" for split cards
        return c.getPaperCard() != null ? c.getPaperCard().getName() : c.getName();
    }

    /** A card seen by its owner: one that reaches their hand, the stack or the battlefield, from anywhere. */
    @Subscribe
    public void onZone(GameEventCardChangeZone ev) {
        if (ev.to() == null) return;
        ZoneType to = ev.to().zoneType();
        if (to != ZoneType.Hand && to != ZoneType.Stack && to != ZoneType.Battlefield) return;
        Card c = game.findByView(ev.card());
        if (c == null || c.isToken() || c.isCommander() || c.getOwner() == null) return;
        seen.computeIfAbsent(c.getOwner(), k -> new TreeSet<>()).add(paperName(c));
        if (started && isEarly(c.getOwner())) early.computeIfAbsent(c.getOwner(), k -> new TreeSet<>()).add(paperName(c));
    }

    /** The first turn begins after mulligans and before anyone draws: that is each player's opening hand. */
    @Subscribe
    public void onTurn(GameEventTurnBegan ev) {
        if (!started) {
            started = true;
            for (Player q : game.getPlayers())
                if (q.getName().startsWith("P" + seededSeat + "-")) seedHand(q);
            for (Player q : game.getPlayers()) {
                List<String> hand = q.getCardsIn(ZoneType.Hand).stream().map(TransmuteSim::paperName).sorted()
                        .collect(Collectors.toList());
                open.put(q, hand);
                seen.put(q, new TreeSet<>(hand));  // drop cards mulliganed away
                early.put(q, new TreeSet<>(hand));
            }
        }
    }

    @Subscribe
    public void onPhase(GameEventTurnPhase ev) {
        if (ev.phase() != PhaseType.MAIN1 && ev.phase() != PhaseType.CLEANUP) return;
        Player p = game.getPhaseHandler().getPlayerTurn();
        int turn = game.getPhaseHandler().getTurn();
        List<Card> bf = new ArrayList<>(p.getCardsIn(ZoneType.Battlefield));
        long lands = bf.stream().filter(Card::isLand).count();
        String tag = ev.phase() == PhaseType.MAIN1 ? "START" : "END  ";
        out.printf("T%d %s %s | lands %d | hand: %s%n", turn, tag, p.getName(), lands, names(p.getCardsIn(ZoneType.Hand)));
        if (ev.phase() == PhaseType.CLEANUP)
            out.printf("        board: %s | life %d%n",
                    names(bf.stream().filter(c -> !c.isLand()).collect(Collectors.toList())), p.getLife());
    }

    public static void main(String[] args) throws Exception {
        // With our Forge patch, seat 0 goes first: sim.py chooses the seat order to balance play order across games.
        System.setProperty("transmute.firstSeatGoesFirst", "true");
        boolean mc = Arrays.asList(args).contains("--mc");
        int timeout = 900;
        for (int i = 0; i < args.length - 1; i++) if (args[i].equals("--timeout")) timeout = Integer.parseInt(args[i + 1]);
        forge.gui.GuiBase.setInterface(new forge.GuiDesktop());
        FModel.initialize(null, null);
        for (String line : Files.readAllLines(Paths.get(args[0]))) {
            if (line.isBlank()) continue;
            String[] f = line.split("\\|");
            String gid = f[0];
            String seededHand = null;
            if (f[f.length - 1].startsWith("hand=")) {
                seededHand = f[f.length - 1].substring(5);
                f = Arrays.copyOf(f, f.length - 1);
            }
            PrintStream out = null;
            try {
                long seed = Long.parseLong(f[1]);
                MyRandom.setRandom(new Random(seed));
                GameRules rules = new GameRules(GameType.Commander);
                rules.setAppliedVariants(EnumSet.of(GameType.Commander));
                List<RegisteredPlayer> pp = new ArrayList<>();
                for (int i = 3; i < f.length; i++) {
                    Deck d = DeckSerializer.fromFile(new File(f[i]));
                    if (d == null) throw new IllegalArgumentException("deck won't load: " + f[i]);
                    RegisteredPlayer rp = RegisteredPlayer.forCommander(d);
                    rp.setPlayer(GamePlayerUtil.createAiPlayer("P" + (i - 3) + "-" + d.getName(), i - 3, ""));
                    pp.add(rp);
                }
                out = new PrintStream(new GZIPOutputStream(new FileOutputStream(f[2])), true, "UTF-8");
                out.println("GAME " + gid + " SEED " + seed + " MC " + mc);
                for (int i = 3; i < f.length; i++) out.println("SEAT " + (i - 3) + " " + f[i]);
                Match match = new Match(rules, pp, "Transmute");
                Game game = match.createGame();
                game.setNoGUIUser();
                if (mc) { game.AI_FLAT_MONTE_CARLO = true; game.AI_FLAT_MONTE_CARLO_MAX = true; }
                TransmuteSim watcher = new TransmuteSim(game, out);
                if (seededHand != null) {
                    int eq = seededHand.indexOf('=');
                    watcher.seededSeat = Integer.parseInt(seededHand.substring(0, eq));
                    watcher.seededCards = seededHand.substring(eq + 1).split(";");
                    out.println("HAND " + seededHand);
                }
                game.subscribeToEvents(watcher);
                long t0 = System.currentTimeMillis();
                boolean timedOut = false;
                try {
                    TimeLimitedCodeBlock.runWithTimeout(() -> match.startGame(game), timeout, TimeUnit.SECONDS);
                } catch (java.util.concurrent.TimeoutException e) {
                    timedOut = true;
                    out.println("STOPPED after " + timeout + "s: a draw");
                }
                int winner = -1;
                if (!timedOut && !game.getOutcome().isDraw()) {
                    String w = game.getOutcome().getWinningLobbyPlayer().getName();
                    winner = Integer.parseInt(w.substring(1, w.indexOf('-')));
                }
                if (!timedOut) {
                    List<GameLogEntry> log = game.getGameLog().getLogEntries(null);
                    Collections.reverse(log);
                    for (GameLogEntry l : log) out.println("LOG " + l);
                }
                int turns = game.getPhaseHandler().getTurn();
                long secs = (System.currentTimeMillis() - t0) / 1000;
                if (!timedOut) {
                    for (Player q : game.getRegisteredPlayers()) {
                        String n = q.getName();
                        int seat = Integer.parseInt(n.substring(1, n.indexOf('-')));
                        System.out.println("SEEN " + gid + " " + seat + " " + String.join(";", watcher.seen.getOrDefault(q, Set.of())));
                        System.out.println("EARLY " + gid + " " + seat + " " + String.join(";", watcher.early.getOrDefault(q, Set.of())));
                        System.out.println("OPEN " + gid + " " + seat + " " + String.join(";", watcher.open.getOrDefault(q, List.of())));
                    }
                }
                out.println("WINNER " + winner + " TURNS " + turns + " SECONDS " + secs);
                out.close();
                System.out.println("RESULT " + gid + " " + winner + " " + turns + " " + secs);
                System.out.flush();
                if (timedOut) System.exit(3);  // the stuck game thread may still be running: start clean
            } catch (Throwable e) {
                if (out != null) { out.println("ERROR " + e); out.close(); }
                System.out.println("ERROR " + gid + " " + String.valueOf(e).replace('\n', ' '));
                System.out.flush();
            }
        }
        System.exit(0);
    }
}
