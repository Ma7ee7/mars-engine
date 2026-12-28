// Lazy-SMP principal variation search.
#pragma once
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <iostream>
#include <memory>
#include <mutex>
#include <thread>
#include "nnue.h"

namespace mars {

using chess::Board;
using chess::Move;
using chess::Movelist;
using Clock = std::chrono::steady_clock;

constexpr int MATE = 30000, INF = 32000, MAXPLY = 128, MATE_BOUND = MATE - 512;
constexpr int VALUE[7] = {100, 320, 330, 500, 950, 0, 0};
enum Bound : uint8_t { NONE = 0, LOWER = 1, UPPER = 2, EXACT = 3 };

struct TTData {
    uint16_t move = 0;
    int score = 0, eval = 0, depth = 0;
    Bound bound = NONE;
};

// Shared, lock-free: the stored key is xored with the data so torn writes are rejected on probe.
class TT {
    struct Slot {
        std::atomic<uint64_t> key{0}, data{0};
    };
    struct alignas(64) Cluster {
        Slot slot[4];
    };
    std::unique_ptr<Cluster[]> table;
    size_t count = 0;
    uint8_t age = 0;

    static uint64_t pack(const TTData& d, uint8_t age) {
        return uint64_t(d.move) | uint64_t(uint16_t(d.score)) << 16 | uint64_t(uint16_t(d.eval)) << 32 |
               uint64_t(uint8_t(d.depth)) << 48 | uint64_t(uint8_t(d.bound | (age << 2))) << 56;
    }
    Cluster& cluster(uint64_t key) const {
        // High bits of key * count without 128-bit arithmetic.
        return table[size_t(((key >> 32) * uint64_t(count)) >> 32)];
    }

public:
    void resize(int mb) {
        const size_t wanted = std::max<size_t>(1, size_t(mb) * 1024 * 1024 / sizeof(Cluster));
        std::unique_ptr<Cluster[]> fresh(new Cluster[wanted]);
        table.swap(fresh);
        count = wanted;
    }
    void clear() {
        for (size_t i = 0; i < count; ++i)
            for (auto& s : table[i].slot) s.key.store(0, std::memory_order_relaxed), s.data.store(0, std::memory_order_relaxed);
        age = 0;
    }
    void newSearch() { age = (age + 1) & 63; }

    bool probe(uint64_t key, TTData& out) const {
        for (auto& s : cluster(key).slot) {
            const uint64_t data = s.data.load(std::memory_order_relaxed);
            if ((s.key.load(std::memory_order_relaxed) ^ data) != key || !data) continue;
            out.move = uint16_t(data);
            out.score = int16_t(data >> 16);
            out.eval = int16_t(data >> 32);
            out.depth = uint8_t(data >> 48);
            out.bound = Bound((data >> 56) & 3);
            return true;
        }
        return false;
    }
    void store(uint64_t key, TTData d) {
        Cluster& c = cluster(key);
        Slot* best = nullptr;
        int worst = 1 << 30;
        for (auto& s : c.slot) {
            const uint64_t data = s.data.load(std::memory_order_relaxed);
            if ((s.key.load(std::memory_order_relaxed) ^ data) == key && data) {
                if (!d.move) d.move = uint16_t(data);
                if (d.bound != EXACT && d.depth + 4 < int(uint8_t(data >> 48)) && int(data >> 58) == age) return;
                best = &s;
                break;
            }
            const int quality = data ? int(uint8_t(data >> 48)) - 8 * ((age - int(data >> 58)) & 63) : -1000;
            if (quality < worst) worst = quality, best = &s;
        }
        const uint64_t data = pack(d, age);
        best->data.store(data, std::memory_order_relaxed);
        best->key.store(key ^ data, std::memory_order_relaxed);
    }
};

struct Limits {
    int depth = MAXPLY - 8;
    int64_t soft = -1, hard = -1;  // milliseconds, -1 = none
    uint64_t nodes = 0;            // total over all threads, 0 = none
    std::vector<uint16_t> searchMoves;
    bool restrictRoot = false;
    bool allows(Move m) const {
        return !restrictRoot || std::find(searchMoves.begin(), searchMoves.end(), m.move()) != searchMoves.end();
    }
};

struct Shared {
    std::atomic<bool> stop{false};
    TT tt;
    Limits limits;
    Clock::time_point start;
    uint64_t clockCheckMask = 1023;
    std::atomic<bool> pondering{false};
    std::atomic<bool> ponderHit{false};
    std::atomic<int64_t> ponderedMs{0};  // the hard limit counts from ponderhit: it guards the clock
    std::atomic<int64_t> target{-1};     // current soft target, -1 until a depth has completed
    int64_t timed() const { return elapsed() - ponderedMs.load(std::memory_order_relaxed); }
    bool outOfTime(int64_t limit) const {
        return limit >= 0 && !pondering.load(std::memory_order_acquire) && timed() >= limit;
    }
    // The soft target counts from the start of the search, pondering included.
    bool targetReached() const {
        const int64_t t = target.load(std::memory_order_relaxed);
        return t >= 0 && !pondering.load(std::memory_order_acquire) && elapsed() >= t;
    }
    int64_t elapsed() const {
        return std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now() - start).count();
    }
};

struct Halt {};

class Worker {
    struct Frame {
        Move killers[2];
        int move = -1;  // piece*64+to of the move made at this ply, -1 for none or null
        int eval = 0;
        uint64_t key = 0;  // position the move at this ply was made from
        Move excluded{Move::NO_MOVE};
    };

    Shared& shared;
    Accumulators acc;
    Board board;
    Frame frames[MAXPLY + 4];
    int16_t history[2][64][64];
    int16_t captureHistory[12][64][6];
    std::vector<int16_t> continuation;  // [previous piece-to][piece-to], 768 x 768
    int16_t correction[2][16384];
    int reductions[64][64];

public:
    int id = 0;
    std::atomic<uint64_t> nodes{0};
    std::vector<std::unique_ptr<Worker>>* peers = nullptr;
    Move bestMove{Move::NO_MOVE};
    int bestScore = 0, completed = 0;
    bool forcedMove = false;

    Worker(Shared& s, const Network& net) : shared(s), acc(net), continuation(768 * 768) {
        for (int d = 0; d < 64; ++d)
            for (int m = 0; m < 64; ++m)
                reductions[d][m] = d && m ? int(0.8 + std::log(double(d)) * std::log(double(m)) / 2.3) : 0;
        clear();
    }
    void clear() {
        std::memset(history, 0, sizeof(history));
        std::memset(captureHistory, 0, sizeof(captureHistory));
        std::memset(correction, 0, sizeof(correction));
        std::fill(continuation.begin(), continuation.end(), int16_t(0));
    }

    void prepare(const Board& b) {
        board = b;
        acc.reset(board);
        nodes = 0;
        completed = 0;
        bestScore = 0;
        for (auto& f : frames) f = Frame{};
        Movelist ml;
        chess::movegen::legalmoves(ml, board);
        forcedMove = ml.size() == 1 && !shared.limits.restrictRoot;
        bestMove = Move(Move::NO_MOVE);
        for (const Move m : ml)
            if (shared.limits.allows(m)) {
                bestMove = m;
                break;
            }
    }

    // ---- evaluation -------------------------------------------------------
    static int distance(int a, int b) { return std::max(std::abs(a % 8 - b % 8), std::abs(a / 8 - b / 8)); }

    size_t pawnIndex() const {
        const uint64_t w = board.pieces(chess::PieceType::PAWN, chess::Color(0)).getBits();
        const uint64_t b = board.pieces(chess::PieceType::PAWN, chess::Color(1)).getBits();
        return size_t((w * 0x9e3779b97f4a7c15ull ^ b * 0xc2b2ae3d27d4eb4full) >> 50);
    }

    // Against a bare king a saturated network gives no gradient, so add an explicit mop-up term.
    int staticEval() {
        for (int c = 0; c < 2; ++c) {
            const chess::Color strong(c), weak(c ^ 1);
            if (board.us(weak).count() != 1) continue;
            const int q = board.pieces(chess::PieceType::QUEEN, strong).count();
            const int r = board.pieces(chess::PieceType::ROOK, strong).count();
            const auto bishops = board.pieces(chess::PieceType::BISHOP, strong).getBits();
            const bool pair = (bishops & 0xAA55AA55AA55AA55ull) && (bishops & 0x55AA55AA55AA55AAull);
            if (!q && !r && !pair) continue;
            const int k = board.kingSq(weak).index(), a = board.kingSq(strong).index();
            const int file = k % 8, rank = k / 8;
            const int edge = std::min({file, 7 - file, rank, 7 - rank});
            const int corner = std::min(file, 7 - file) + std::min(rank, 7 - rank);
            const int men = board.us(strong).count() - 1;
            const int v = 2000 + 900 * q + 500 * r + 40 * men + 40 * (3 - edge) + 15 * (6 - corner) +
                          25 * (7 - distance(a, k));
            return board.sideToMove() == strong ? v : -v;
        }
        return std::clamp(acc.evaluate(board), -MATE_BOUND + 1, MATE_BOUND - 1);
    }

    int corrected(int raw) const {
        const int shrink = 200 - std::min(100, int(board.halfMoveClock()));
        const int v = raw * shrink / 200 + correction[int(board.sideToMove())][pawnIndex()] / 64;
        return std::clamp(v, -MATE_BOUND + 1, MATE_BOUND - 1);
    }

    // ---- static exchange evaluation (ignores pins) -------------------------
    bool see(Move m, int threshold) const {
        if (m.typeOf() != Move::NORMAL) return 0 >= threshold;
        const int from = m.from().index(), to = m.to().index();
        const auto target = board.at(m.to());
        int swap = (target == chess::Piece::NONE ? 0 : VALUE[int(target.type())]) - threshold;
        if (swap < 0) return false;
        const int mover = int(board.at(m.from()).type());
        swap = (mover == 5 ? 20000 : VALUE[mover]) - swap;
        if (swap <= 0) return true;
        using PT = chess::PieceType;
        chess::Bitboard occ = board.occ();
        occ &= chess::Bitboard(~((1ull << from) | (1ull << to)));
        const chess::Square sq(to);
        const auto diag = board.pieces(PT::BISHOP) | board.pieces(PT::QUEEN);
        const auto line = board.pieces(PT::ROOK) | board.pieces(PT::QUEEN);
        auto attackers = (chess::attacks::pawn(chess::Color(1), sq) & board.pieces(PT::PAWN, chess::Color(0))) |
                         (chess::attacks::pawn(chess::Color(0), sq) & board.pieces(PT::PAWN, chess::Color(1))) |
                         (chess::attacks::knight(sq) & board.pieces(PT::KNIGHT)) |
                         (chess::attacks::bishop(sq, occ) & diag) | (chess::attacks::rook(sq, occ) & line) |
                         (chess::attacks::king(sq) & board.pieces(PT::KING));
        int side = int(board.sideToMove());
        bool result = true;
        while (true) {
            side ^= 1;
            attackers &= occ;
            const auto mine = attackers & board.us(chess::Color(side));
            if (!mine) break;
            result = !result;
            int type = 0;
            chess::Bitboard pick;
            for (; type < 6; ++type) {
                pick = mine & board.pieces(PT(PT::underlying(type)));
                if (pick) break;
            }
            if (type == 5)  // a king may only recapture if nothing else defends
                return (attackers & board.us(chess::Color(side ^ 1))) ? !result : result;
            swap = VALUE[type] - swap;
            if (swap < int(result)) break;
            occ &= chess::Bitboard(~(1ull << pick.lsb()));
            if (type == 0 || type == 2 || type == 4) attackers |= chess::attacks::bishop(sq, occ) & diag;
            if (type == 3 || type == 4) attackers |= chess::attacks::rook(sq, occ) & line;
        }
        return result;
    }

    // ---- move ordering -----------------------------------------------------
    bool isCapture(Move m) const { return board.isCapture(m); }
    bool isQuiet(Move m) const { return !board.isCapture(m) && m.typeOf() != Move::PROMOTION; }
    int pieceTo(Move m) const { return int(board.at(m.from())) * 64 + m.to().index(); }
    int victimOf(Move m) const {
        if (m.typeOf() == Move::ENPASSANT) return 0;
        const auto p = board.at(m.to());
        return p == chess::Piece::NONE ? 5 : int(p.type());
    }
    int quietHistory(Move m, int ply) const {
        const int pt = pieceTo(m);
        int score = history[int(board.sideToMove())][m.from().index()][m.to().index()];
        for (int back : {1, 2})
            if (ply >= back && frames[ply - back].move >= 0) score += continuation[size_t(frames[ply - back].move) * 768 + pt];
        return score;
    }
    static void gravity(int16_t& h, int bonus) {
        bonus = std::clamp(bonus, -2000, 2000);
        h = int16_t(h + bonus - h * std::abs(bonus) / 16384);
    }
    void updateQuiet(Move m, int ply, int bonus) {
        const int pt = pieceTo(m);
        gravity(history[int(board.sideToMove())][m.from().index()][m.to().index()], bonus);
        for (int back : {1, 2})
            if (ply >= back && frames[ply - back].move >= 0)
                gravity(continuation[size_t(frames[ply - back].move) * 768 + pt], bonus);
    }
    void updateCapture(Move m, int bonus) {
        gravity(captureHistory[int(board.at(m.from()))][m.to().index()][victimOf(m)], bonus);
    }

    void score(Movelist& ml, int* scores, uint16_t hint, int ply) const {
        for (int i = 0; i < ml.size(); ++i) {
            const Move m = ml[i];
            if (m.move() == hint)
                scores[i] = 1 << 30;
            else if (!isQuiet(m)) {
                const int victim = victimOf(m);
                const int gain = victim == 5 ? 0 : VALUE[victim];
                const int hist = victim == 5 && m.typeOf() != Move::PROMOTION
                                     ? 0
                                     : captureHistory[int(board.at(m.from()))][m.to().index()][victim];
                if (m.typeOf() == Move::PROMOTION && m.promotionType() != chess::PieceType::QUEEN)
                    scores[i] = -(1 << 29) + gain;
                else if (see(m, -hist / 32))
                    scores[i] = (1 << 28) + gain * 16 + hist + (m.typeOf() == Move::PROMOTION ? 20000 : 0);
                else
                    scores[i] = -(1 << 28) + gain * 16 + hist;
            } else if (m == frames[ply].killers[0])
                scores[i] = (1 << 27) + 1;
            else if (m == frames[ply].killers[1])
                scores[i] = 1 << 27;
            else
                scores[i] = quietHistory(m, ply);
        }
    }
    static Move pickNext(Movelist& ml, int* scores, int i) {
        int best = i;
        for (int j = i + 1; j < ml.size(); ++j)
            if (scores[j] > scores[best]) best = j;
        std::swap(scores[i], scores[best]);
        std::swap(ml[i], ml[best]);
        return ml[i];
    }

    // ---- tree --------------------------------------------------------------
    void countNode() {
        const uint64_t n = nodes.load(std::memory_order_relaxed) + 1;
        nodes.store(n, std::memory_order_relaxed);
        if (shared.stop.load(std::memory_order_relaxed)) throw Halt{};
        if (shared.limits.nodes && totalNodesAtLeast(n)) shared.stop = true, throw Halt{};
        if (id == 0 && (n & shared.clockCheckMask) == 0 && shared.outOfTime(shared.limits.hard))
            shared.stop = true, throw Halt{};
    }
    uint64_t totalNodes() const {
        uint64_t total = 0;
        for (const auto& w : *peers) total += w->nodes.load(std::memory_order_relaxed);
        return total;
    }
    bool totalNodesAtLeast(uint64_t mine) const {
        if (peers->size() == 1) return mine > shared.limits.nodes;
        return (mine & 63) == 0 && totalNodes() >= shared.limits.nodes;
    }

    // Positions before a null move cannot be repeated by real play, so stop the scan there.
    bool isRepeated(int ply) const {
        for (int n = ply - 1; n >= 0; --n) {
            if (frames[n].move >= 0) continue;
            for (int i = ply - 2; i > n; i -= 2)
                if (frames[i].key == board.hash()) return true;
            return false;
        }
        return board.isRepetition(ply ? 1 : 2);
    }

    // Evaluations are scaled by the fifty-move counter, but the stored one is unscaled, so nearby
    // counters can share an entry. Near the limit the buckets keep scores that depend on it apart.
    static uint64_t ttKey(const Board& b) {
        const uint64_t half = b.halfMoveClock();
        const uint64_t clock = half < 20 ? 0 : (half - 12) / 8;
        return b.hash() ^ (clock * 0x9e3779b97f4a7c15ull);
    }

    // True if the side to move has a move. Only used when not in check.
    bool hasLegalMove() const {
        const auto us = board.sideToMove();
        const int king = board.kingSq(us).index();
        const uint64_t occupied = board.occ().getBits(), ours = board.us(us).getBits();
        chess::Bitboard pieces(ours & ~(1ull << king));
        while (pieces) {
            const int sq = pieces.pop();
            const int df = std::abs(sq % 8 - king % 8), dr = std::abs(sq / 8 - king / 8);
            if (df == 0 || dr == 0 || df == dr) continue;  // might be pinned; leave to the full generator
            const chess::Square from(sq);
            uint64_t to = 0;
            switch (int(board.at(from).type())) {
                case 0: to = (int(us) ? 1ull << (sq - 8) : 1ull << (sq + 8)) & ~occupied; break;
                case 1: to = chess::attacks::knight(from).getBits() & ~ours; break;
                case 2: to = chess::attacks::bishop(from, board.occ()).getBits() & ~ours; break;
                case 3: to = chess::attacks::rook(from, board.occ()).getBits() & ~ours; break;
                default: to = chess::attacks::queen(from, board.occ()).getBits() & ~ours; break;
            }
            if (to) return true;
        }
        return chess::movegen::anylegalmoves(board);
    }

    bool givesCheck(Move m) const { return board.givesCheck(m) != chess::CheckType::NO_CHECK; }

    bool isDraw(int ply) {
        if (board.isInsufficientMaterial() || isRepeated(ply)) return true;
        if (!board.isHalfMoveDraw()) return false;
        if (!board.inCheck()) return true;
        Movelist ml;  // checkmate on the hundredth half-move takes precedence
        chess::movegen::legalmoves(ml, board);
        return !ml.empty();
    }

    void make(Move m, int ply) {
        frames[ply].move = pieceTo(m);
        frames[ply].key = board.hash();
        acc.push(board, m);
        board.makeMove<true>(m);
    }
    void unmake(Move m) {
        board.unmakeMove(m);
        acc.pop();
    }

    static int toTT(int v, int ply) { return v > MATE_BOUND ? v + ply : v < -MATE_BOUND ? v - ply : v; }
    static int fromTT(int v, int ply) { return v > MATE_BOUND ? v - ply : v < -MATE_BOUND ? v + ply : v; }

    int qsearch(int alpha, int beta, int ply) {
        countNode();
        if (isDraw(ply)) return 0;
        const bool check = board.inCheck();
        if (ply >= MAXPLY - 1) return check ? 0 : corrected(staticEval());

        TTData tt;
        const uint64_t key = ttKey(board);
        const bool hit = shared.tt.probe(key, tt);
        // Stalemate must be ruled out before any score is returned (finding 1).
        if (!check && !hasLegalMove()) return 0;
        if (hit && beta - alpha == 1) {
            const int s = fromTT(tt.score, ply);
            if (tt.bound == EXACT || (tt.bound == LOWER && s >= beta) || (tt.bound == UPPER && s <= alpha)) return s;
        }
        int raw = 0, best = -INF;
        if (!check) {
            raw = hit ? tt.eval : staticEval();
            best = corrected(raw);
            if (best >= beta) return best;
            alpha = std::max(alpha, best);
        }
        Movelist ml;
        if (check) {
            chess::movegen::legalmoves(ml, board);
            if (ml.empty()) return -MATE + ply;
        } else {
            chess::movegen::legalmoves<chess::movegen::MoveGenType::CAPTURE>(ml, board);
            const auto us = board.sideToMove();
            const auto promoting = board.pieces(chess::PieceType::PAWN, us).getBits() &
                                   (int(us) ? 0x000000000000FF00ull : 0x00FF000000000000ull);
            if (promoting) {
                Movelist pushes;
                chess::movegen::legalmoves<chess::movegen::MoveGenType::QUIET>(pushes, board, chess::PieceGenType::PAWN);
                for (const Move m : pushes)
                    if (m.typeOf() == Move::PROMOTION &&
                        (m.promotionType() == chess::PieceType::QUEEN ||
                         (m.promotionType() == chess::PieceType::KNIGHT && givesCheck(m))))
                        ml.add(m);
            }
        }
        int scores[256];
        score(ml, scores, hit ? tt.move : 0, ply);
        Move bestCapture(Move::NO_MOVE);
        const int entry = alpha;
        for (int i = 0; i < ml.size(); ++i) {
            const Move m = pickNext(ml, scores, i);
            if (!check && best > -MATE_BOUND && !see(m, 0) && !givesCheck(m)) continue;
            make(m, ply);
            const int v = -qsearch(-beta, -alpha, ply + 1);
            unmake(m);
            if (v > best) {
                best = v;
                if (v > alpha) alpha = v, bestCapture = m;
                if (v >= beta) break;
            }
        }
        if (best == -INF) return -MATE + ply;
        shared.tt.store(key, {bestCapture.move(), toTT(best, ply), raw, 0,
                              best >= beta ? LOWER : (best > entry ? EXACT : UPPER)});
        return best;
    }

    int search(int depth, int alpha, int beta, int ply, bool cut) {
        if (depth <= 0) return qsearch(alpha, beta, ply);
        countNode();
        const bool root = ply == 0, pv = beta - alpha > 1;
        const bool check = board.inCheck();
        if (!root) {
            if (isDraw(ply)) return 0;
            if (ply >= MAXPLY - 1) return check ? 0 : corrected(staticEval());
            alpha = std::max(alpha, -MATE + ply);
            beta = std::min(beta, MATE - ply - 1);
            if (alpha >= beta) return alpha;
        }
        Frame& f = frames[ply];
        const Move excluded = f.excluded;
        const bool excluding = excluded != Move(Move::NO_MOVE);
        frames[ply + 2].killers[0] = frames[ply + 2].killers[1] = Move(Move::NO_MOVE);

        TTData tt;
        const uint64_t key = ttKey(board);
        const bool hit = !excluding && shared.tt.probe(key, tt);
        const int ttScore = hit ? fromTT(tt.score, ply) : 0;
        if (hit && !pv && tt.depth >= depth &&
            (tt.bound == EXACT || (tt.bound == LOWER && ttScore >= beta) || (tt.bound == UPPER && ttScore <= alpha)))
            return ttScore;

        int raw = 0, eval = 0;
        if (!check) {
            raw = hit ? tt.eval : staticEval();
            eval = corrected(raw);
            f.eval = eval;
            if (hit && (tt.bound == EXACT || (tt.bound == LOWER && ttScore > eval) ||
                        (tt.bound == UPPER && ttScore < eval)))
                eval = ttScore;
        } else
            f.eval = -INF;
        const bool improving = !check && ply >= 2 && f.eval > frames[ply - 2].eval;
        const auto us = board.sideToMove();
        const bool material = board.us(us).count() > board.pieces(chess::PieceType::PAWN, us).count() + 1;

        if (!pv && !check && !excluding && std::abs(beta) < MATE_BOUND) {
            if (depth <= 7 && eval - 80 * (depth - improving) >= beta && std::abs(eval) < MATE_BOUND)
                return hasLegalMove() ? eval : 0;
            if (depth <= 3 && eval + 250 * depth <= alpha) {
                if (!hasLegalMove()) return 0;
                const int v = qsearch(alpha, alpha + 1, ply);
                if (v <= alpha) return v;
            }
            if (depth >= 3 && eval >= beta && material && ply > 0 && frames[ply - 1].move >= 0) {
                if (!hasLegalMove()) return 0;
                const int r = 3 + depth / 4 + std::min(3, (eval - beta) / 200);
                f.move = -1;
                f.key = board.hash();
                acc.push(board, Move(Move::NULL_MOVE));
                board.makeNullMove();
                const int v = -search(depth - r, -beta, -beta + 1, ply + 1, !cut);
                board.unmakeNullMove();
                acc.pop();
                if (v >= beta) return v > MATE_BOUND ? beta : v;
            }
        }
        if (depth >= 4 && !excluding && (!hit || !tt.move) && (pv || cut)) --depth;

        // Early cutoffs only need to establish that the position is not stalemate.
        Movelist ml;
        chess::movegen::legalmoves(ml, board);
        if (ml.empty()) return check ? -MATE + ply : 0;

        int scores[256];
        score(ml, scores, hit ? tt.move : 0, ply);
        const int original = alpha;
        int best = -INF, moves = 0;
        Move bestHere(Move::NO_MOVE);
        Move quiets[64], captures[32];
        int nq = 0, nc = 0;
        for (int i = 0; i < ml.size(); ++i) {
            const Move m = pickNext(ml, scores, i);
            if (m == excluded || (root && !shared.limits.allows(m))) continue;
            const bool quiet = isQuiet(m);
            const int hist = quiet ? quietHistory(m, ply) : 0;
            ++moves;

            if (!root && best > -MATE_BOUND && material) {
                const bool pruneQuiet = quiet && !check &&
                    ((!pv && moves > (3 + depth * depth) / (improving ? 1 : 2) + 2) ||
                     (depth <= 6 && eval + 120 + 90 * depth + hist / 256 <= alpha));
                if (pruneQuiet || depth <= 8) {
                    if (!givesCheck(m) && (pruneQuiet || !see(m, quiet ? -60 * depth : -90 * depth))) continue;
                }
            }

            int extension = 0;
            if (!root && !excluding && depth >= 8 && hit && m.move() == tt.move && tt.depth >= depth - 3 &&
                (tt.bound & LOWER) && std::abs(ttScore) < MATE_BOUND && ply < 2 * depth + 8) {
                const int singularBeta = ttScore - 2 * depth;
                f.excluded = m;
                const int v = search((depth - 1) / 2, singularBeta - 1, singularBeta, ply, cut);
                f.excluded = Move(Move::NO_MOVE);
                if (v < singularBeta)
                    extension = 1;
                else if (singularBeta >= beta)
                    return singularBeta;
                else if (ttScore >= beta)
                    extension = -1;
            }

            make(m, ply);
            const bool givesCheck = board.inCheck();
            if (givesCheck && extension == 0 && ply < 2 * depth + 8) extension = 1;
            const int next = depth - 1 + extension;
            int v;
            if (moves == 1)
                v = -search(next, -beta, -alpha, ply + 1, pv ? false : !cut);
            else {
                int r = 0;
                if (depth >= 3 && moves > 1 + 2 * root && (quiet || cut)) {
                    r = reductions[std::min(depth, 63)][std::min(moves, 63)];
                    r += !pv + cut - improving - givesCheck - hist / 12000;
                    if (quiet && (m == f.killers[0] || m == f.killers[1])) --r;
                    if (!quiet) r /= 2;
                    r = std::clamp(r, 0, std::max(0, next - 1));
                }
                v = -search(next - r, -alpha - 1, -alpha, ply + 1, true);
                if (r && v > alpha) v = -search(next, -alpha - 1, -alpha, ply + 1, !cut);
                if (pv && v > alpha && v < beta) v = -search(next, -beta, -alpha, ply + 1, false);
            }
            unmake(m);

            if (v > best) {
                best = v;
                if (v > alpha) {
                    alpha = v;
                    bestHere = m;
                    if (root) bestMove = m;
                    if (v >= beta) break;
                }
            }
            if (quiet && nq < 64) quiets[nq++] = m;
            if (!quiet && nc < 32) captures[nc++] = m;
        }
        if (moves == 0) return alpha;  // only the excluded move was legal
        if (best == -INF) return alpha;

        if (best >= beta && bestHere != Move(Move::NO_MOVE)) {
            const int bonus = std::min(1800, 160 * depth - 80);
            if (isQuiet(bestHere)) {
                if (bestHere != f.killers[0]) f.killers[1] = f.killers[0], f.killers[0] = bestHere;
                updateQuiet(bestHere, ply, bonus);
                for (int i = 0; i < nq; ++i)
                    if (quiets[i] != bestHere) updateQuiet(quiets[i], ply, -bonus);
            } else
                updateCapture(bestHere, bonus);
            for (int i = 0; i < nc; ++i)
                if (captures[i] != bestHere) updateCapture(captures[i], -bonus);
        }
        const Bound bound = best >= beta ? LOWER : best > original ? EXACT : UPPER;
        // A restricted root search must not publish its bound as the value of the position.
        if (!excluding && !(root && shared.limits.restrictRoot)) {
            if (!check && std::abs(best) < MATE_BOUND && (bestHere == Move(Move::NO_MOVE) || isQuiet(bestHere)) &&
                !(bound == LOWER && best <= f.eval) && !(bound == UPPER && best >= f.eval)) {
                int16_t& c = correction[int(us)][pawnIndex()];
                const int weight = std::min(16, depth + 1);
                const int target = std::clamp((best - f.eval) * 64, -8192, 8192);
                c = int16_t(std::clamp((c * (128 - weight) + target * weight) / 128, -8192, 8192));
            }
            shared.tt.store(key, {bestHere.move(), toTT(best, ply), raw, std::min(depth, 255), bound});
        }
        return best;
    }

    std::string principalVariation(Move first, int length) {
        Board b = board;
        std::string out = chess::uci::moveToUci(first);
        b.makeMove<true>(first);
        for (int i = 1; i < length; ++i) {
            TTData tt;
            if (!shared.tt.probe(ttKey(b), tt) || !tt.move || b.isRepetition(1)) break;
            const Move m(tt.move);
            Movelist ml;
            chess::movegen::legalmoves(ml, b);
            if (std::find(ml.begin(), ml.end(), m) == ml.end()) break;
            out += " " + chess::uci::moveToUci(m);
            b.makeMove<true>(m);
        }
        return out;
    }

    int quiesce() { return qsearch(-INF, INF, 0); }

    // One UCI info line for the deepest completed iteration.
    void report() {
        const int64_t ms = std::max<int64_t>(1, shared.elapsed());
        const uint64_t total = totalNodes();
        std::cout << "info depth " << completed << " score ";
        if (std::abs(bestScore) > MATE_BOUND)
            std::cout << "mate " << (bestScore > 0 ? (MATE - bestScore + 1) / 2 : -(MATE + bestScore) / 2);
        else
            std::cout << "cp " << bestScore;
        std::cout << " nodes " << total << " nps " << total * 1000 / ms << " time " << ms << " pv "
                  << principalVariation(bestMove, completed) << std::endl;
    }

    void iterate() {
        if (bestMove == Move(Move::NO_MOVE)) {
            if (id == 0 && !chess::movegen::anylegalmoves(board))
                std::cout << "info depth 0 score "
                          << (board.inCheck() ? "mate 0" : "cp 0") << " nodes 0" << std::endl;
            return;
        }
        if (forcedMove && shared.limits.soft >= 0) return;
        const Board rootBoard = board;
        Move completedMove = bestMove;
        int stable = 0;
#ifdef MARS_CLOCK2
        int scores[MAXPLY] = {};
#endif
        for (int depth = 1; depth <= shared.limits.depth; ++depth) {
            // Helpers skip some depths so that threads explore different trees.
            if (id && depth > 2 && (depth + id) % 4 == 0) continue;
            if (depth > 1 && shared.outOfTime(shared.limits.hard)) break;
            int window = 20, alpha = -INF, beta = INF, score = 0;
            if (depth >= 5 && std::abs(bestScore) < MATE_BOUND) alpha = bestScore - window, beta = bestScore + window;
            try {
                while (true) {
                    score = search(depth, alpha, beta, 0, false);
                    if (score <= alpha)
                        beta = (alpha + beta) / 2, alpha = std::max(-INF, score - window);
                    else if (score >= beta)
                        beta = std::min(INF, score + window);
                    else
                        break;
                    window += window / 2;
                }
            } catch (const Halt&) {
                board = rootBoard;  // the stack is abandoned mid-line
                break;
            }
            stable = bestMove == completedMove ? stable + 1 : 0;
            completedMove = bestMove;
            bestScore = score;
            completed = depth;
            if (id) continue;
            report();  // bestMove is completedMove here
            double factor = stable >= 6 ? 0.6 : stable >= 3 ? 0.8 : stable >= 1 ? 1.0 : 1.4;
#ifdef MARS_CLOCK2
            // Think longer when the position turns out worse than it looked a few depths ago.
            scores[depth] = score;
            if (depth > 8) factor *= 1.0 + std::clamp(scores[depth - 4] - score, 0, 50) / 50.0;
#endif
            if (shared.limits.soft >= 0) {
                shared.target = int64_t(shared.limits.soft * factor);
                if (shared.targetReached()) break;
            }
        }
        bestMove = completedMove;
    }
};

class Engine {
    const Network& net;
    Shared shared;
    std::vector<std::unique_ptr<Worker>> workers;
    std::thread master;
    std::mutex bestMoveMutex;
    std::condition_variable bestMoveGate;
    bool stopRequested = false;

public:
    explicit Engine(const Network& n) : net(n) {
        shared.tt.resize(32);
        setThreads(1);
    }
    ~Engine() { stop(); }
    void setHash(int mb) { stop(); shared.tt.resize(mb); }
    void setThreads(int n) {
        stop();
        std::vector<std::unique_ptr<Worker>> fresh;
        for (int i = 0; i < n; ++i) {
            fresh.push_back(std::make_unique<Worker>(shared, net));
            fresh.back()->id = i;
            fresh.back()->peers = &workers;
        }
        workers.swap(fresh);
    }
    void newGame() {
        stop();
        shared.tt.clear();
        for (auto& w : workers) w->clear();
    }
    void stop() {
        shared.stop = true;
        {
            std::lock_guard<std::mutex> lock(bestMoveMutex);
            stopRequested = true;
        }
        bestMoveGate.notify_one();
        wait();
    }
    void wait() {
        if (master.joinable()) master.join();
    }
    // Quiescence value of a position, for tests.
    int quiesce(const Board& board) {
        stop();
        shared.stop = false;
        shared.limits = Limits{};
        shared.tt.clear();
        workers[0]->prepare(board);
        return workers[0]->quiesce();
    }
    uint64_t nodes() const { return workers[0]->totalNodes(); }

    void ponderhit() {
        {
            std::lock_guard<std::mutex> lock(bestMoveMutex);
            if (!shared.pondering) return;
            shared.ponderedMs = shared.elapsed();
            shared.ponderHit = true;
            shared.pondering.store(false, std::memory_order_release);
            // Already searched for as long as this move was worth: answer now.
            if (shared.targetReached()) shared.stop = true;
        }
        bestMoveGate.notify_one();
    }

    void go(const Board& board, const Limits& limits, bool infinite, bool print = true, bool ponder = false) {
        stop();
        stopRequested = false;
        shared.stop = false;
        shared.limits = limits;
        shared.clockCheckMask = limits.hard >= 0 && limits.hard <= 40 ? 127 : 1023;
        shared.start = Clock::now();
        shared.ponderedMs = 0;
        shared.target = -1;
        shared.ponderHit = false;
        shared.pondering = ponder;
        shared.tt.newSearch();
        for (auto& w : workers) w->prepare(board);
        master = std::thread([this, infinite, print] {
            std::vector<std::thread> helpers;
            for (size_t i = 1; i < workers.size(); ++i) helpers.emplace_back([this, i] { workers[i]->iterate(); });
            workers[0]->iterate();
            shared.stop = true;
            for (auto& t : helpers) t.join();
            {
                std::unique_lock<std::mutex> lock(bestMoveMutex);
                bestMoveGate.wait(lock, [&] { return stopRequested || (!infinite && !shared.pondering); });
            }
            const Move best = workers[0]->bestMove;
            if (print) {
                // After a ponderhit the move may come with no new depth, and a GUI that drops
                // the lines printed while pondering would be left without a score.
                if (shared.ponderHit && workers[0]->completed > 0) workers[0]->report();
                // Name the expected reply too, so that the GUI can ponder on it.
                std::string line = "0000";
                if (best != Move(Move::NO_MOVE)) line = workers[0]->principalVariation(best, 2);
                const size_t space = line.find(' ');
                if (space != std::string::npos) line.replace(space, 1, " ponder ");
                std::cout << "bestmove " << line << std::endl;
            }
        });
    }
};

}  // namespace mars
