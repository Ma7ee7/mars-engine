// KSN4 v1 inference (Mars 0.1 network format). The reference definition is the
// original Kestrel V4 training specification, train/kestrel4/spec.py.
#pragma once
#include <cstdint>
#include <cstring>
#include <fstream>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>
#ifdef __AVX2__
#include <immintrin.h>
#endif
#include "chess.hpp"

#if defined(__AVX512BW__) && defined(MARS_USE_AVX512)  // also needs AVX512-VNNI (Zen 4, Ice Lake or newer)
#define MARS_AVX512
#endif

namespace mars {

constexpr int QA = 255, QB = 4096, SCALE = 400, KING_BUCKETS = 8, OUTPUT_BUCKETS = 8, PLANE = 768;
constexpr int MAX_L = 1536, STACK_SIZE = 140;

struct Network {
    int L = 0;
    uint8_t kbmap[32]{};
    std::vector<int16_t> ft, ftBias, outHi, outLo;  // output weight = 128 * hi + lo
    int32_t outBias[OUTPUT_BUCKETS]{};

    void load(const std::string& path) {
        std::ifstream f(path, std::ios::binary | std::ios::ate);
        if (!f) throw std::runtime_error("cannot open network " + path);
        const int64_t size = f.tellg();
        f.seekg(0);
        char magic[4]{};
        uint32_t h[7]{};
        f.read(magic, 4);
        f.read(reinterpret_cast<char*>(h), sizeof(h));
        f.read(reinterpret_cast<char*>(kbmap), 32);
        if (!f || std::memcmp(magic, "KSN4", 4) != 0) throw std::runtime_error("not a KSN4 network");
        const int width = int(h[1]);
        if (h[0] != 1 || (width != 256 && width != 512 && width != 768 && width != 1024 && width != 1536) ||
            h[2] != KING_BUCKETS || h[3] != OUTPUT_BUCKETS || h[4] != QA || h[5] != QB || h[6] != SCALE)
            throw std::runtime_error("unsupported KSN4 header");
        const int64_t expected = 64 + int64_t(PLANE) * KING_BUCKETS * width * 2 + width * 2 +
                                 int64_t(OUTPUT_BUCKETS) * 2 * width * 2 + OUTPUT_BUCKETS * 4;
        if (size != expected) throw std::runtime_error("wrong KSN4 file length");
        for (uint8_t b : kbmap)
            if (b >= KING_BUCKETS) throw std::runtime_error("bad king bucket map");
        L = width;
        ft.resize(size_t(PLANE) * KING_BUCKETS * L);
        ftBias.resize(L);
        std::vector<int16_t> outW(size_t(OUTPUT_BUCKETS) * 2 * L);
        f.read(reinterpret_cast<char*>(ft.data()), ft.size() * 2);
        f.read(reinterpret_cast<char*>(ftBias.data()), ftBias.size() * 2);
        f.read(reinterpret_cast<char*>(outW.data()), outW.size() * 2);
        f.read(reinterpret_cast<char*>(outBias), sizeof(outBias));
        if (!f) throw std::runtime_error("truncated network");
        for (auto* v : {&ft, &ftBias})
            for (int16_t x : *v)
                if (x > 505 || x < -505) throw std::runtime_error("feature weight exceeds accumulator bound");
        outHi.resize(outW.size());
        outLo.resize(outW.size());
        for (size_t i = 0; i < outW.size(); ++i) {
            const int w = outW[i];
            if (w > 127 * 128 || w < -127 * 128) throw std::runtime_error("output weight exceeds SIMD bound");
            const int hi = (w + 64) >> 7;  // hi in [-127,127], lo in [-64,63]
            outHi[i] = int16_t(hi);
            outLo[i] = int16_t(w - hi * 128);
        }
    }
};

// out = in + rows[adds] - rows[subs]
inline void applyRows(int16_t* out, const int16_t* in, const int16_t* const* adds, int na,
                      const int16_t* const* subs, int ns, int L) {
#ifdef MARS_AVX512
    for (int i = 0; i < L; i += 32) {
        __m512i x = _mm512_loadu_si512(in + i);
        for (int k = 0; k < na; ++k) x = _mm512_add_epi16(x, _mm512_loadu_si512(adds[k] + i));
        for (int k = 0; k < ns; ++k) x = _mm512_sub_epi16(x, _mm512_loadu_si512(subs[k] + i));
        _mm512_storeu_si512(out + i, x);
    }
#elif defined(__AVX2__)
    for (int i = 0; i < L; i += 16) {
        __m256i x = _mm256_loadu_si256(reinterpret_cast<const __m256i*>(in + i));
        for (int k = 0; k < na; ++k)
            x = _mm256_add_epi16(x, _mm256_loadu_si256(reinterpret_cast<const __m256i*>(adds[k] + i)));
        for (int k = 0; k < ns; ++k)
            x = _mm256_sub_epi16(x, _mm256_loadu_si256(reinterpret_cast<const __m256i*>(subs[k] + i)));
        _mm256_storeu_si256(reinterpret_cast<__m256i*>(out + i), x);
    }
#else
    for (int i = 0; i < L; ++i) {
        int x = in[i];
        for (int k = 0; k < na; ++k) x += adds[k][i];
        for (int k = 0; k < ns; ++k) x -= subs[k][i];
        out[i] = int16_t(x);
    }
#endif
}

// Σ clamp(a,0,QA)^2 * w over one perspective. Each 32-bit lane stays below 1.6e9.
inline int64_t screluDot(const int16_t* a, const int16_t* w, int L) {
#ifdef __AVX2__
    const __m256i zero = _mm256_setzero_si256(), top = _mm256_set1_epi16(QA);
    __m256i sum = zero;
    for (int i = 0; i < L; i += 16) {
        __m256i v = _mm256_loadu_si256(reinterpret_cast<const __m256i*>(a + i));
        v = _mm256_min_epi16(_mm256_max_epi16(v, zero), top);
        const __m256i vw = _mm256_mullo_epi16(v, _mm256_loadu_si256(reinterpret_cast<const __m256i*>(w + i)));
        sum = _mm256_add_epi32(sum, _mm256_madd_epi16(vw, v));
    }
    alignas(32) int32_t lanes[8];
    _mm256_store_si256(reinterpret_cast<__m256i*>(lanes), sum);
    int64_t total = 0;
    for (int32_t x : lanes) total += x;
    return total;
#else
    int64_t total = 0;
    for (int i = 0; i < L; ++i) {
        const int v = a[i] < 0 ? 0 : a[i] > QA ? QA : a[i];
        total += int64_t(v * v) * w[i];
    }
    return total;
#endif
}

// 128 * screluDot(a, hi) + screluDot(a, lo).
inline int64_t screluDotSplit(const int16_t* a, const int16_t* hi, const int16_t* lo, int L) {
#ifdef MARS_AVX512
    // One pass for both halves. A 32-bit lane takes half as many terms as with AVX2, so it cannot overflow.
    const __m512i zero = _mm512_setzero_si512(), top = _mm512_set1_epi16(QA);
    __m512i sumHi = zero, sumLo = zero;
    for (int i = 0; i < L; i += 32) {
        const __m512i v = _mm512_min_epi16(_mm512_max_epi16(_mm512_loadu_si512(a + i), zero), top);
        sumHi = _mm512_dpwssd_epi32(sumHi, _mm512_mullo_epi16(v, _mm512_loadu_si512(hi + i)), v);
        sumLo = _mm512_dpwssd_epi32(sumLo, _mm512_mullo_epi16(v, _mm512_loadu_si512(lo + i)), v);
    }
    alignas(64) int32_t h[16], l[16];
    _mm512_store_si512(h, sumHi);
    _mm512_store_si512(l, sumLo);
    int64_t totalHi = 0, totalLo = 0;
    for (int i = 0; i < 16; ++i) totalHi += h[i], totalLo += l[i];
    return 128 * totalHi + totalLo;
#else
    return 128 * screluDot(a, hi, L) + screluDot(a, lo, L);
#endif
}

// Incremental accumulator stack. One per search thread.
class Accumulators {
    struct Delta {
        uint8_t piece, square;
    };
    struct alignas(64) Entry {
        int16_t acc[2][MAX_L];
        Delta add[2], sub[2];
        int na = 0, ns = 0;
        int king[2]{};
        bool computed[2]{};
        uint64_t boards[12]{};
    };
    struct Cache {
        int16_t acc[MAX_L];
        uint64_t boards[12];
    };

    const Network& net;
    std::unique_ptr<Entry[]> stack;
    std::unique_ptr<Cache[]> cache;  // [perspective][mirror][king bucket]
    int top = 0;

    static void snapshot(const chess::Board& b, uint64_t* out) {
        for (int p = 0; p < 12; ++p)
            out[p] = b.pieces(chess::PieceType(chess::PieceType::underlying(p % 6)), chess::Color(p / 6)).getBits();
    }
    // Which refresh table entry (mirror, bucket) a king square selects.
    int kingKey(int perspective, int king) const {
        const int k = king ^ (perspective ? 56 : 0);
        const int mirror = (k & 7) >= 4;
        return mirror * KING_BUCKETS + net.kbmap[(k >> 3) * 4 + ((k ^ (mirror ? 7 : 0)) & 7)];
    }
    const int16_t* row(int perspective, int key, int piece, int square) const {
        const int flip = (perspective ? 56 : 0) ^ (key >= KING_BUCKETS ? 7 : 0);
        const int relative = (piece / 6 != perspective) * 6 + piece % 6;
        return net.ft.data() + size_t((key % KING_BUCKETS) * PLANE + relative * 64 + (square ^ flip)) * net.L;
    }
    void refresh(Entry& e, int p) {
        const int key = kingKey(p, e.king[p]);
        Cache& c = cache[p * 2 * KING_BUCKETS + key];
        const int16_t* adds[32];
        const int16_t* subs[32];
        int na = 0, ns = 0;
        for (int piece = 0; piece < 12; ++piece) {
            chess::Bitboard gained(e.boards[piece] & ~c.boards[piece]), lost(c.boards[piece] & ~e.boards[piece]);
            while (gained) {
                adds[na++] = row(p, key, piece, gained.pop());
                if (na == 32) applyRows(c.acc, c.acc, adds, na, subs, 0, net.L), na = 0;
            }
            while (lost) {
                subs[ns++] = row(p, key, piece, lost.pop());
                if (ns == 32) applyRows(c.acc, c.acc, adds, 0, subs, ns, net.L), ns = 0;
            }
            c.boards[piece] = e.boards[piece];
        }
        applyRows(c.acc, c.acc, adds, na, subs, ns, net.L);
        std::memcpy(e.acc[p], c.acc, size_t(net.L) * 2);
        e.computed[p] = true;
    }
    void ensure(int p) {
        if (stack[top].computed[p]) return;
        const int key = kingKey(p, stack[top].king[p]);
        int i = top;
        while (i > 0 && !stack[i].computed[p] && kingKey(p, stack[i - 1].king[p]) == key) --i;
        if (!stack[i].computed[p]) {
            refresh(stack[top], p);
            return;
        }
        for (++i; i <= top; ++i) {
            Entry& e = stack[i];
            const int16_t* adds[2];
            const int16_t* subs[2];
            for (int k = 0; k < e.na; ++k) adds[k] = row(p, key, e.add[k].piece, e.add[k].square);
            for (int k = 0; k < e.ns; ++k) subs[k] = row(p, key, e.sub[k].piece, e.sub[k].square);
            applyRows(e.acc[p], stack[i - 1].acc[p], adds, e.na, subs, e.ns, net.L);
            e.computed[p] = true;
        }
    }

public:
    explicit Accumulators(const Network& n)
        : net(n), stack(new Entry[STACK_SIZE]), cache(new Cache[2 * 2 * KING_BUCKETS]) {}

    void reset(const chess::Board& b) {
        for (int i = 0; i < 2 * 2 * KING_BUCKETS; ++i) {
            std::memcpy(cache[i].acc, net.ftBias.data(), size_t(net.L) * 2);
            std::memset(cache[i].boards, 0, sizeof(cache[i].boards));
        }
        top = 0;
        Entry& e = stack[0];
        e.na = e.ns = 0;
        e.computed[0] = e.computed[1] = false;
        snapshot(b, e.boards);
        for (int c = 0; c < 2; ++c) e.king[c] = b.kingSq(chess::Color(c)).index();
    }

    // Call with the board BEFORE the move is made.
    void push(const chess::Board& b, chess::Move m) {
        const Entry& prev = stack[top];
        Entry& e = stack[++top];
        e.na = e.ns = 0;
        e.computed[0] = e.computed[1] = false;
        e.king[0] = prev.king[0];
        e.king[1] = prev.king[1];
        std::memcpy(e.boards, prev.boards, sizeof(e.boards));
        if (m == chess::Move(chess::Move::NULL_MOVE)) return;
        auto add = [&](int piece, int sq) {
            e.add[e.na++] = {uint8_t(piece), uint8_t(sq)};
            e.boards[piece] |= 1ull << sq;
        };
        auto sub = [&](int piece, int sq) {
            e.sub[e.ns++] = {uint8_t(piece), uint8_t(sq)};
            e.boards[piece] &= ~(1ull << sq);
        };
        const int from = m.from().index(), to = m.to().index();
        const int piece = int(b.at(m.from()));
        const int color = piece / 6;
        if (m.typeOf() == chess::Move::CASTLING) {  // encoded as king takes own rook
            const int rank = from & 56;
            const int kingTo = rank + (to > from ? 6 : 2), rookTo = rank + (to > from ? 5 : 3);
            const int rook = color * 6 + 3;
            sub(piece, from);
            sub(rook, to);
            add(piece, kingTo);
            add(rook, rookTo);
            e.king[color] = kingTo;
            return;
        }
        if (m.typeOf() == chess::Move::ENPASSANT)
            sub((1 - color) * 6, to ^ 8);
        else if (b.at(m.to()) != chess::Piece::NONE)
            sub(int(b.at(m.to())), to);
        sub(piece, from);
        add(m.typeOf() == chess::Move::PROMOTION ? color * 6 + int(m.promotionType()) : piece, to);
        if (piece % 6 == 5) e.king[color] = to;
    }
    void pop() { --top; }

    // Raw network output in centipawns for the side to move.
    int evaluate(const chess::Board& b) {
        ensure(0);
        ensure(1);
        const int stm = int(b.sideToMove());
        const int bucket = (b.occ().count() - 2) / 4;
        const size_t at = size_t(bucket) * 2 * net.L;
        int64_t sum = 0;
        for (int half = 0; half < 2; ++half) {
            const int16_t* a = stack[top].acc[stm ^ half];
            const size_t o = at + size_t(half) * net.L;
            sum += screluDotSplit(a, net.outHi.data() + o, net.outLo.data() + o, net.L);
        }
        const int64_t y = sum / QA + net.outBias[bucket];
        return int(y * SCALE / (QA * QB));
    }
};

}  // namespace mars
