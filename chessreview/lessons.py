"""Short lessons: one per tactic theme, the blunder-check habit, and guides to the openings you play.

Each lesson has: what it is, how to spot it, how to use it (or defend against it), and a
checklist to practise with. Examples come from your own games at runtime (training.py).
Opening guides give the ideas and plans only; the concrete moves come from your games and
Stockfish (the drill positions and your main line).
"""
from __future__ import annotations

from typing import Optional

TACTICS: dict[str, dict] = {
    "safety": {
        "title": "Blunder check",
        "what": "Most games at club level are decided by a piece left undefended or a simple tactic allowed, "
                "not by deep combinations. A blunder check is a two-second routine before you let go of the piece.",
        "spot": ["What did your opponent's last move attack? What does it threaten next?",
                 "Which of your pieces are undefended (loose)? Loose pieces drop off.",
                 "After the move you want to play: which squares and pieces does it stop defending?"],
        "use": ["Look at every check, capture and threat your opponent will have after your move.",
                "If a piece is attacked more times than it is defended, it can be taken.",
                "In blitz, keep the check short but never skip it in sharp positions: spend the time here, "
                "and save it on obvious recaptures."],
        "checklist": ["Their last move: what does it attack?", "My move: what does it leave undefended?",
                      "Their checks, captures and threats after my move?"],
    },
    "free-capture": {
        "title": "Free material",
        "what": "A piece that is attacked and not defended enough can simply be taken. Spotting these is the most "
                "common tactic of all, on both sides: taking what your opponent leaves, and not leaving your own.",
        "spot": ["Count attackers and defenders on each attacked piece: more attackers than defenders wins it.",
                 "Check pieces that just moved, and pieces that were defended by the piece that just moved.",
                 "Trades change counts: after a capture-recapture, is something left hanging?"],
        "use": ["Before taking, check that the piece really is free: is there a recapture, an in-between check, "
                "or a bigger threat against you?",
                "Take with the least valuable piece that keeps the material.",
                "When nothing is free, look for a move that attacks a loose piece and something else at the same "
                "time: that turns into a fork."],
        "checklist": ["Which enemy pieces are attacked?", "Defended enough?", "Any recapture or in-between move?"],
    },
    "fork": {
        "title": "Forks",
        "what": "One piece attacks two targets at once; the opponent can only save one. Knights are the classic "
                "forkers, but queens, pawns and even kings fork too.",
        "spot": ["Look for two loose or valuable targets (king, queen, rooks, undefended pieces) that one of your "
                 "pieces could hit from the same square.",
                 "For knight forks: the targets are on squares of the same colour, a knight's jump apart from one square.",
                 "Checks that also attack something are the strongest forks: the king must move first."],
        "use": ["If the fork square is defended, look for a move that removes or distracts the defender first.",
                "To avoid being forked: don't leave your king and queen (or two rooks) a knight's move apart from "
                "a square the enemy knight can reach, and keep pieces defended."],
        "checklist": ["Two targets?", "A square that hits both?", "Is that square safe, or can I make it safe?"],
    },
    "pin": {
        "title": "Pins",
        "what": "A piece can't move (or shouldn't) because a more valuable piece stands behind it on the same "
                "line. Against the king it's absolute: the pinned piece can't legally move.",
        "spot": ["Look along files, ranks and diagonals: an enemy piece with the king, queen or a rook behind it.",
                 "Bishops pin knights to queens and kings; rooks pin along open files."],
        "use": ["Attack the pinned piece again, ideally with a pawn: it can't run away.",
                "A pinned piece doesn't really defend: pieces 'protected' by it may be free.",
                "Against you: don't line up your king and queen on a diagonal or file the enemy can reach; break pins "
                "by moving the piece behind, blocking, or attacking the pinner."],
        "checklist": ["What's behind the piece?", "Can I attack it again?", "What does the pinned piece no longer defend?"],
    },
    "skewer": {
        "title": "Skewers",
        "what": "A reverse pin: you attack a valuable piece and when it moves, the piece behind it on the same "
                "line is taken.",
        "spot": ["King or queen on the same line as another piece, with an empty line to it.",
                 "Checks along ranks, files and diagonals in the endgame are a common source."],
        "use": ["Check first if you can: the king must move, and the piece behind falls.",
                "Against you: avoid lining up your king with a rook or queen on an open line."],
        "checklist": ["Valuable piece in front?", "Something behind it on the line?", "Can I check along that line?"],
    },
    "discovered": {
        "title": "Discovered attacks",
        "what": "Moving one piece uncovers an attack by the piece behind it. Two attackers move at once: the piece "
                "that moves can make its own threat (or give check) while the line opens.",
        "spot": ["Your bishop, rook or queen aimed through one of your own pieces at something valuable.",
                 "Discovered check is the strongest: the king must answer, and the moving piece is free to take anything."],
        "use": ["Move the front piece with a threat of its own: a capture, a check or an attack on the queen.",
                "Against you: watch for enemy pieces lined up through one of their own pieces at your king or queen."],
        "checklist": ["Lined-up pieces?", "Where can the front piece go with a threat?", "Is the uncovered attack decisive?"],
    },
    "mate": {
        "title": "Checkmate",
        "what": "Look for mates before material: a forced mate in two or three beats winning a queen.",
        "spot": ["Checks first: every check, then every capture, then every threat.",
                 "Count the king's escape squares: which are covered, which are blocked by its own pieces?",
                 "Common patterns: back-rank mate, queen and bishop on h7/h2, smothered mate with a knight, "
                 "two rooks on the 7th and 8th ranks."],
        "use": ["Sacrifices are fine if every move is a check or a mate threat and you have seen the end.",
                "If the king has one escape square, a quiet move that covers it can be stronger than a check."],
        "checklist": ["All checks?", "Escape squares?", "Which piece covers the last square?"],
    },
    "mate-threat": {
        "title": "Mating attacks",
        "what": "A move that threatens mate forces your opponent to defend; if that same move also threatens "
                "something else, they can't parry both.",
        "spot": ["Pieces aimed at the enemy king with few defenders around it.",
                 "Squares next to the king that only the king defends."],
        "use": ["Combine a mate threat with an attack on a loose piece: a double threat.",
                "Against you: after your opponent's move, ask 'is there a mate threat?' before anything else."],
        "checklist": ["Can I threaten mate?", "What else does that move attack?", "Their only defence?"],
    },
    "back-rank": {
        "title": "Back-rank mates",
        "what": "A king behind its own unmoved pawns has no escape: a rook or queen check on the back rank mates.",
        "spot": ["The enemy king on its back rank with pawns in front and no 'luft' (h6/h3 or g6/g3).",
                 "Back-rank defenders that are overloaded: one rook guarding the rank and something else."],
        "use": ["Deflect or exchange the defender of the back rank, then check.",
                "For yourself: make luft (h3/h6) at a quiet moment once the heavy pieces come off."],
        "checklist": ["King boxed in?", "Who guards the back rank?", "Can I deflect or trade that piece?"],
    },
    "sacrifice": {
        "title": "Sacrifices",
        "what": "Giving material to open the king, deflect a defender or set up a bigger tactic.",
        "spot": ["A key defender (often a knight or a pawn in front of the king) that holds everything together.",
                 "Your pieces aimed at the king but blocked by one piece."],
        "use": ["Calculate forcing moves to the end: checks, captures and threats. If you can't see the payoff, "
                "don't sacrifice in blitz.",
                "Against you: when your opponent offers material, ask what it opens."],
        "checklist": ["What does the sacrifice open?", "Forcing follow-up?", "Do I end up with more than I gave?"],
    },
    "trapped": {
        "title": "Trapped pieces",
        "what": "A piece with no safe squares can be won by attacking it.",
        "spot": ["Knights on the edge, bishops that grabbed a pawn on a7/h7/a2/h2, a queen that took the b2/b7 pawn.",
                 "Count the safe squares of the enemy piece: if every one is covered, attack it."],
        "use": ["Attack it with a pawn or a less valuable piece.",
                "For yourself: before grabbing a pawn deep in enemy territory, check your way back."],
        "checklist": ["Safe squares left?", "Can a pawn attack it?", "Can it get back?"],
    },
}

# Opening guides: ideas and plans only. Matched by group (1.Nf3 d5, 1.e4 b6...) and your colour.
OPENINGS: dict[str, dict] = {
    "reti": {
        "title": "1.Nf3 (Réti / Zukertort)",
        "idea": "1.Nf3 develops a piece, controls e5 and d4, and keeps your centre pawns flexible: you choose a "
                "structure after seeing Black's reply.",
        "plans": ["Against 1...d5: 2.g3 and Bg2, O-O, then c4 (Réti) or d3, Nbd2 and e4 (King's Indian Attack); "
                  "or 2.d4 for Queen's Pawn structures. All three are solid; pick one and learn it well.",
                  "2.e4 is the Tennison Gambit: a pawn for quick play against f7 with Ng5. It works against "
                  "careless replies but Stockfish rates it as costing winning chances against good defence (see the "
                  "numbers in the drills).",
                  "After 2...dxe4 3.Ng5 Nf6 play 4.Bc4, not 4.d3: against 4.Bc4 almost every Black move but 4...e6 "
                  "loses to Bxf7+ or Nxf7, while 4.d3 lets Black equalise with 4...Bg4. The Openings tab has the "
                  "full Tennison course, every line with notes and drills.",
                  "A known trap in the old 4.d3 line: 4...exd3 5.Bxd3 h6? 6.Nxf7! Kxf7 7.Bg6+! Kxg6 8.Qxd8, "
                  "winning the queen. Know it, but don't count on it."],
        "watch": ["Don't play every game on autopilot: against ...c5, ...e6 and ...Nf6 the best plans differ.",
                  "Castle early in KIA setups; your attack comes with e4-e5 and f4 or a kingside pawn storm."],
    },
    "owen": {
        "title": "1...b6 against 1.e4 (Owen's Defence)",
        "idea": "Black fianchettoes the queen's bishop on b7, aimed at e4 and down the long diagonal, and fights "
                "for the centre with pawns later (...e6, ...c5, ...d5 or ...f5).",
        "plans": ["Typical setup: ...b6, ...Bb7, ...e6, ...c5, ...Nf6, with ...Bb4 to pin a knight on c3 and "
                  "add pressure on e4.",
                  "Strike at White's centre with ...c5 or ...d5 once your pieces are out: waiting lets White build "
                  "a big centre and attack."],
        "watch": ["White usually gets more space: develop quickly and castle before opening lines.",
                  "Early ...f5 to hit e4 opens the e8-h5 diagonal: with a White bishop on d3 and queen able to check "
                  "on h5, it often loses on the spot.",
                  "Stockfish rates 1...b6 as a small concession already (see the advice above)."],
    },
    "b6-d4": {
        "title": "1...b6 against 1.d4",
        "idea": "The same ...Bb7 plan: control e4 and stop White from playing it freely.",
        "plans": ["...b6, ...Bb7, ...e6 and ...Nf6: the knight and bishop together hold e4.",
                  "If White plays c4, ...Bb4+ trades or pins, and ...c5 or ...f5 challenges the centre."],
        "watch": ["If White gets e4 in with tempo, your bishop bites on granite: keep pressure on e4.",
                  "Don't fall behind in development grabbing pawns."],
    },
    "modern": {
        "title": "1...g6 (Modern Defence)",
        "idea": "Black lets White build a centre, fianchettoes the king's bishop on g7, and then attacks that "
                "centre with pawns: ...c5, ...e5 or ...c6 and ...d5. ...Nf6 turns it into a Pirc.",
        "plans": ["Setup: ...g6, ...Bg7, ...d6, then ...c6 with ...b5, or ...Nc6 with ...e5.",
                  "The g7 bishop is your best piece: keep it, and open the long diagonal with ...c5 or ...e5."],
        "watch": ["If you never challenge the centre, White's pawns on e5 and f4 cramp you.",
                  "Against Be3, Qd2 and Bh6 (trading your g7 bishop and attacking), hit the centre before you castle "
                  "into the attack."],
    },
}


def opening_guide(group: Optional[str], color: Optional[str]) -> Optional[dict]:
    """The guide for a group like '1.Nf3 d5' (you White) or '1.e4 b6' (you Black)."""
    if not group:
        return None
    first, _, reply = group.partition(" ")
    if color == "white" and first == "1.Nf3":
        return OPENINGS["reti"]
    if color == "black":
        if reply == "b6":
            return OPENINGS["owen"] if first == "1.e4" else OPENINGS["b6-d4"]
        if reply == "g6":
            return OPENINGS["modern"]
    return None
