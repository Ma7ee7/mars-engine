// Mars 0.4.1 (Mars Engine) by Kane: UCI front end and test modes.
// Network and search are search unchanged from Kestrel V4, network fine-tuned from it.
#include <filesystem>
#include <iostream>
#include <sstream>
#include "search.h"

using namespace mars;

static uint64_t perft(Board& b, int depth) {
    if (!depth) return 1;
    Movelist ml;
    chess::movegen::legalmoves(ml, b);
    if (depth == 1) return ml.size();
    uint64_t n = 0;
    for (const Move m : ml) {
        b.makeMove(m);
        n += perft(b, depth - 1);
        b.unmakeMove(m);
    }
    return n;
}

// Every node: incremental accumulators (lazy, so only some plies are evaluated) vs a fresh refresh.
static uint64_t verifyTree(Board& b, Accumulators& inc, Accumulators& fresh, int depth, uint64_t& failures) {
    uint64_t checked = 0;
    if ((b.hash() & 3) != 0 || depth == 0) {
        fresh.reset(b);
        if (inc.evaluate(b) != fresh.evaluate(b)) ++failures;
        ++checked;
    }
    if (!depth) return checked;
    Movelist ml;
    chess::movegen::legalmoves(ml, b);
    for (const Move m : ml) {
        inc.push(b, m);
        b.makeMove(m);
        checked += verifyTree(b, inc, fresh, depth - 1, failures);
        b.unmakeMove(m);
        inc.pop();
    }
    if (!b.inCheck() && depth >= 2) {
        inc.push(b, Move(Move::NULL_MOVE));
        b.makeNullMove();
        checked += verifyTree(b, inc, fresh, depth - 2, failures);
        b.unmakeNullMove();
        inc.pop();
    }
    return checked;
}

// Rejects positions the engine cannot search safely.
static bool setPosition(Board& b, const std::string& fen) {
    if (!b.setFen(fen)) return false;
    for (int c = 0; c < 2; ++c)
        if (b.pieces(chess::PieceType::KING, chess::Color(c)).count() != 1) return false;
    if (b.occ().count() > 32) return false;
    if (b.pieces(chess::PieceType::PAWN).getBits() & 0xff000000000000ffull) return false;
    const auto stm = b.sideToMove();
    return !b.isAttacked(b.kingSq(~stm), stm);
}

static bool isGoKeyword(const std::string& word) {
    constexpr std::string_view keywords[]{"binc", "btime", "depth", "infinite", "mate", "movestogo",
                                          "movetime", "nodes", "ponder", "searchmoves", "winc", "wtime"};
    return std::find(std::begin(keywords), std::end(keywords), word) != std::end(keywords);
}

static const char* BENCH_FENS[] = {
    chess::constants::STARTPOS,
    "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3",
    "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
    "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
    "6k1/5pp1/7p/8/3R4/6P1/5PKP/1r6 w - - 0 40",
};

int main(int argc, char** argv) {
    std::ios::sync_with_stdio(false);
    try {
        const std::string first = argc > 1 ? argv[1] : "";
        if (first == "perft") {
            Board b(argc > 3 ? argv[3] : chess::constants::STARTPOS);
            std::cout << perft(b, std::stoi(argv[2])) << std::endl;
            return 0;
        }
        const std::string path = argc > 1 ? first
                                          : (std::filesystem::path(argv[0]).parent_path() / "mars-0.4.ksn4").string();
        Network net;
        net.load(path);
        const std::string mode = argc > 2 ? argv[2] : "";

        if (mode == "eval") {  // raw network output, one FEN per input line
            Accumulators acc(net);
            std::string fen;
            while (std::getline(std::cin, fen)) {
                Board b;
                if (!setPosition(b, fen)) throw std::runtime_error("bad FEN: " + fen);
                acc.reset(b);
                std::cout << acc.evaluate(b) << "\n";
            }
            return 0;
        }
        if (mode == "verify") {
            const int depth = argc > 3 ? std::stoi(argv[3]) : 3;
            Accumulators inc(net), fresh(net);
            uint64_t checked = 0, failures = 0;
            const char* extra[] = {"r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
                                   "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8",
                                   "8/8/1k6/2b5/2pP4/8/5K2/8 b - d3 0 1", "3k4/8/8/8/8/8/8/R3K2R w KQ - 0 1"};
            std::vector<std::string> fens(std::begin(BENCH_FENS), std::end(BENCH_FENS));
            fens.insert(fens.end(), std::begin(extra), std::end(extra));
            for (const auto& fen : fens) {
                Board b(fen);
                inc.reset(b);
                checked += verifyTree(b, inc, fresh, depth, failures);
            }
            std::cout << "checked " << checked << " failures " << failures << std::endl;
            return failures ? 1 : 0;
        }

        Engine engine(net);
        if (mode == "qsearch") {  // quiescence score per input FEN
            std::string fen;
            while (std::getline(std::cin, fen)) {
                Board b;
                if (!setPosition(b, fen)) throw std::runtime_error("bad FEN: " + fen);
                std::cout << engine.quiesce(b) << "\n";
            }
            return 0;
        }
        if (mode == "bench") {  // bench [depth] [threads] [hashMB]
            Limits limits;
            limits.depth = argc > 3 ? std::stoi(argv[3]) : 10;
            engine.setThreads(argc > 4 ? std::stoi(argv[4]) : 1);
            engine.setHash(argc > 5 ? std::stoi(argv[5]) : 64);
            uint64_t total = 0;
            const auto start = Clock::now();
            for (const char* fen : BENCH_FENS) {
                engine.newGame();
                engine.go(Board(fen), limits, false, false);
                engine.wait();
                total += engine.nodes();
            }
            const auto ms = std::max<int64_t>(
                1, std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now() - start).count());
            std::cout << "nodes " << total << " time " << ms << " nps " << total * 1000 / ms << std::endl;
            return 0;
        }

        engine.setHash(256);  // UCI defaults, matching the options advertised below
        engine.setThreads(4);
        Board board;
        std::string line;
        while (std::getline(std::cin, line)) {
            std::istringstream s(line);
            std::string cmd;
            s >> cmd;
            if (cmd == "uci")
                std::cout << "id name Mars 0.4.1\nid author Kane\n"
                             "option name Hash type spin default 256 min 1 max 4096\n"
                             "option name Threads type spin default 4 min 1 max 256\n"
                             "option name Ponder type check default false\nuciok"
                          << std::endl;
            else if (cmd == "isready")
                std::cout << "readyok" << std::endl;
            else if (cmd == "ucinewgame") {
                engine.newGame();
                board = Board();
            } else if (cmd == "setoption") {
                std::string word, name, value;
                s >> word >> name >> word >> value;
                try {
                    if (name == "Hash") engine.setHash(std::clamp(std::stoi(value), 1, 4096));
                    if (name == "Threads") engine.setThreads(std::clamp(std::stoi(value), 1, 256));
                } catch (const std::exception& e) {
                    std::cout << "info string ignored option: " << e.what() << std::endl;
                }
            } else if (cmd == "position") {
                engine.stop();
                std::string word;
                s >> word;
                Board candidate;
                if (word == "fen") {
                    std::string fen, part;
                    while (s >> part && part != "moves") fen += (fen.empty() ? "" : " ") + part;
                    if (!setPosition(candidate, fen)) {
                        std::cout << "info string rejected position" << std::endl;
                        continue;
                    }
                } else if (word != "startpos")
                    continue;
                bool ok = true;
                while (s >> word) {
                    if (word == "moves") continue;
                    const Move m = chess::uci::uciToMove(candidate, word);
                    Movelist ml;
                    chess::movegen::legalmoves(ml, candidate);
                    if (std::find(ml.begin(), ml.end(), m) == ml.end()) {
                        ok = false;
                        break;
                    }
                    candidate.makeMove<true>(m);
                }
                if (ok) board = candidate;
            } else if (cmd == "go") {
                Limits limits;
                int64_t wtime = -1, btime = -1, winc = 0, binc = 0, movestogo = 0, movetime = -1;
                bool infinite = false, ponder = false;
                std::string word;
                bool listing = false;
                while (s >> word) {
                    if (word == "searchmoves") {
                        limits.restrictRoot = true;
                        listing = true;
                        continue;
                    }
                    if (listing && !isGoKeyword(word)) {
                        Movelist ml;
                        chess::movegen::legalmoves(ml, board);
                        const auto match = std::find_if(ml.begin(), ml.end(), [&](Move move) {
                            return chess::uci::moveToUci(move) == word;
                        });
                        if (match != ml.end()) limits.searchMoves.push_back(match->move());
                        continue;
                    }
                    listing = false;
                    if (word == "ponder") ponder = true;
                    else if (word == "depth") s >> limits.depth;
                    else if (word == "mate") {
                        int moves = 0;
                        if (s >> moves) limits.depth = 2 * std::clamp(moves, 1, (MAXPLY - 8) / 2) - 1;
                    }
                    else if (word == "nodes") s >> limits.nodes;
                    else if (word == "movetime") s >> movetime;
                    else if (word == "wtime") s >> wtime;
                    else if (word == "btime") s >> btime;
                    else if (word == "winc") s >> winc;
                    else if (word == "binc") s >> binc;
                    else if (word == "movestogo") s >> movestogo;
                    else if (word == "infinite") infinite = true;
                }
                limits.depth = std::clamp(limits.depth, 1, MAXPLY - 8);
                const bool white = board.sideToMove() == chess::Color::WHITE;
                const int64_t remain = white ? wtime : btime, inc = white ? winc : binc;
                if (movetime >= 0)
                    limits.hard = std::max<int64_t>(1, movetime - 5);
                else if (wtime >= 0 || btime >= 0) {
                    const int64_t left = std::max<int64_t>(1, remain - 30);
#ifdef MARS_CLOCK2
                    const int64_t base = left / (movestogo > 0 ? std::min<int64_t>(movestogo, 40) : 20) + inc * 3 / 4;
                    const int64_t share = 7;
#else
                    const int64_t base = left / (movestogo > 0 ? std::min<int64_t>(movestogo, 40) : 25) + inc * 3 / 4;
                    const int64_t share = 6;
#endif
                    // Leave more of the last quarter-second for returning and sending the move.
                    const int64_t ceiling = left < 250 ? left / 3 : left * 7 / 10;
                    limits.hard = std::max<int64_t>(1, std::min(base * 3, ceiling));
                    limits.soft = std::clamp<int64_t>(base * share / 10, 1, limits.hard);
                }
                engine.go(board, limits, infinite, true, ponder);
            } else if (cmd == "ponderhit")
                engine.ponderhit();
            else if (cmd == "stop")
                engine.stop();
            else if (cmd == "quit")
                break;
        }
    } catch (const std::exception& e) {
        std::cerr << e.what() << std::endl;
        return 1;
    }
    return 0;
}
