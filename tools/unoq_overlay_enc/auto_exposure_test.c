// auto_exposure.h の試験。カメラの模型（露出・ゲインが数コマ遅れて効く、明るさはガンマ2.2、白=255か、本物と同じ240で頭打ち）を相手に、
// 明るい日・もっと明るい日・トンネルの出入り・夜で、収まるまでの速さ・行ったり来たりしないこと・白飛びの量を見る。
// カメラの模型は2通り：露出もゲインも同じに遅れる／本物のELPと同じくゲインが露出より2コマ早く効く（2026-12-06の霧の林道で分かった）。
// 霧の林道（露出が10〜30msの刻みを何度もまたぐ明るさ）で、コマからコマへ窓の明るさが跳ねない（白く光る・暗く沈む2コマが出ない）ことも見る
// ビルド・実行（WSLか本体）: gcc -O2 -Wall -o auto_exposure_test auto_exposure_test.c -lm && ./auto_exposure_test
#include "auto_exposure.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("NG: "); printf(__VA_ARGS__); printf("\n"); } } while (0)

#define IW 1280
#define IH 720
static uint8_t img[IW * IH];
static uint8_t scene[IW * IH];  // 窓の範囲の明るさの分布（道=1、空=6、ミラー=0.15、白い車=4）の何番か
static const double kind[4] = { 1, 6, .15, 4 };

static void make_scene(void) {
    unsigned s = 12345;
    for (int i = 0; i < IW * IH; i++) {
        s = s * 1103515245 + 12345; int r = (s >> 16) % 100;
        scene[i] = r < 60 ? 0 : r < 80 ? 1 : r < 95 ? 2 : 3;
    }
}

// 明るさ S の景色を、明るさ total（100µs単位の露出×ゲイン）で写した絵
static double white = 255;  // カメラの白（本物のELPは240前後で頭打ち）
static void shoot(double S, double total) {
    uint8_t v[4];
    for (int j = 0; j < 4; j++) {
        double lin = kind[j] * S * total * .018;  // 道（1）が total=10（1ms）のとき0.18 → 117
        double x = white * pow(lin > 1 ? 1 : lin, 1 / 2.2);
        v[j] = (uint8_t)(x > 255 ? 255 : x);
    }
    for (int i = 0; i < IW * IH; i++) img[i] = v[scene[i]];
}

// カメラの模型：送った露出・ゲインが、それぞれ何コマあとに写る絵から効くか
static int lag_e = 3, lag_g = 1;  // 本物のELP：ゲインが露出より2コマ早く効く

struct run { int changes_last60, frames_to_settle; float mean, hi, clip; int exp, gain; float max_jump; int jumps; };

#define MAXF 4000
// 明るさ S(f) の景色をframes枚写す。st は前の場面から続ける。送り方は overlay_rec.c と同じ
// （測るのは period コマごと。ゲインを遅らせて送るあいだは測らない。gain_wait コマあとにゲインを送る）
static struct run run_scene_f(struct ae_state *st, const struct ae_cfg *c, const struct ae_cam *k, double (*S)(int), int frames) {
    struct run R = {0}; R.frames_to_settle = -1;
    static int he[MAXF + 8], hg[MAXF + 8];  // f コマ目の処理のあとにカメラへ送ってある値（8コマ前から）
    for (int i = 0; i < 8; i++) { he[i] = st->exp; hg[i] = st->gain; }
    int cam_e = st->exp, cam_g = st->gain, due = -1, due_g = 0;
    int last_change = 0; double prev = -1;
    for (int f = 0; f < frames && f < MAXF; f++) {
        const int e = he[f + 8 - lag_e], g = hg[f + 8 - lag_g];  // この絵に効いている値
        shoot(S(f), e * ae_gain_factor(c, k, g));
        struct ae_stats s; ae_measure(img, IW, IW, IH, c, &s);
        if (prev > 0) {  // コマからコマへの窓の平均の跳ね（景色はゆっくり変わるので、跳ねるのは露出とゲインの食い違い）
            const float jmp = (float)(s.mean > prev ? s.mean / prev : prev / s.mean);
            if (jmp > R.max_jump) R.max_jump = jmp;
            if (jmp > 1.08f) R.jumps++;
        }
        prev = s.mean;
        const int pending = due >= 0;
        if (pending && f >= due) { cam_g = due_g; due = -1; }
        if (!pending && f % c->period == 0) {
            if (ae_update(st, c, k, &s)) {
                last_change = f; if (f >= frames - 60) R.changes_last60++;
                cam_e = st->exp;
                if (st->gain_wait > 0) { due = f + st->gain_wait; due_g = st->gain; } else cam_g = st->gain;
            }
            R.mean = s.mean; R.hi = s.hi;
        }
        he[f + 8] = cam_e; hg[f + 8] = cam_g;
        CHECK(st->exp <= c->max_ms * 10 && st->exp >= k->exp_min, "露出 %d が範囲の外", st->exp);
        if (c->flicker_hz > 0 && st->exp >= 100) CHECK(st->exp % 100 == 0, "露出 %d が10msの倍数でない", st->exp);
    }
    R.frames_to_settle = last_change;
    int clip = 0, n = 0;
    for (int j = (int)(c->roi[1] * IH); j < (int)(c->roi[3] * IH); j++)
        for (int i = (int)(c->roi[0] * IW); i < (int)(c->roi[2] * IW); i++) { clip += img[j * IW + i] >= white - 2; n++; }
    R.clip = 100.f * clip / n; R.exp = st->exp; R.gain = st->gain;
    return R;
}

static double S_now;
static double S_const(int f) { (void)f; return S_now; }
static struct run run_scene(struct ae_state *st, const struct ae_cfg *c, const struct ae_cam *k, double S, int frames) {
    S_now = S; return run_scene_f(st, c, k, S_const, frames);
}

// 霧の林道：明るさが道に13ms〜40msぶん（露出10〜30msの刻みをまたぐ所）を、約10秒（300コマ）でゆっくり行き来する
static double S_fog(int f) { return pow(2, -3.7 - 1.6 * (0.5 + 0.5 * sin(f * 2 * M_PI / 300))); }

static void show(const char *name, struct run R) {
    printf("%-28s 露出=%5.1fms ゲイン=%3d 平均=%5.1f 上位5%%=%5.1f 白飛び=%4.1f%% 最後に変えたコマ=%d 終わり60コマの変更=%d 跳ね最大=%.3f倍（8%%超%d回）\n",
           name, R.exp / 10.0, R.gain, R.mean, R.hi, R.clip, R.frames_to_settle, R.changes_last60, R.max_jump, R.jumps);
}

// 霧の林道を約30秒走る。返すのは跳ねの最大（何倍）
static struct run fog(const char *name, const struct ae_cfg *c, const struct ae_cam *k) {
    struct ae_state st; ae_init(&st, c, k, 200);
    run_scene(&st, c, k, S_fog(0), 120);  // まず合わせる
    struct run R = run_scene_f(&st, c, k, S_fog, 900);
    show(name, R);
    return R;
}

static void sequence(const struct ae_cfg *cp, const struct ae_cam *kp) {
    const struct ae_cfg c = *cp; const struct ae_cam k = *kp;
    printf("-- カメラの白=%.0f・露出は%dコマ、ゲインは%dコマ遅れて効く・ゲインを%dコマ遅らせて送る\n", white, lag_e, lag_g, c.gain_delay);
    struct ae_state st; ae_init(&st, &c, &k, 300);  // 始めは30ms（屋内の明るさ）
    struct run R;
    R = run_scene(&st, &c, &k, 1, 150); show("明るい日（道に1ms）", R);
    CHECK(R.frames_to_settle >= 0 && R.frames_to_settle < 60, "明るい日に収まるのが遅い（%dコマ目）", R.frames_to_settle);
    CHECK(R.changes_last60 == 0, "明るい日に行ったり来たり（%d回）", R.changes_last60);
    CHECK(R.clip < 6, "明るい日の白飛び %.1f%%", R.clip);
    CHECK(R.mean > 80 && R.mean < 140, "明るい日の平均 %.1f", R.mean);
    R = run_scene(&st, &c, &k, 4, 150); show("とても明るい日（×4）", R);
    CHECK(R.frames_to_settle < 60 && R.changes_last60 == 0 && R.clip < 6, "とても明るい日");
    R = run_scene(&st, &c, &k, 1 / 40.0, 150); show("トンネル（÷40）", R);
    CHECK(R.frames_to_settle < 90 && R.changes_last60 == 0, "トンネルで収まらない");
    CHECK(R.exp == 300 || R.exp % 100 == 0, "トンネルの露出 %d", R.exp);
    CHECK(R.mean > 80 && R.mean < 140, "トンネルの平均 %.1f", R.mean);
    R = run_scene(&st, &c, &k, 1, 150); show("トンネルの出口（×40）", R);
    CHECK(R.frames_to_settle < 60 && R.changes_last60 == 0 && R.clip < 6, "トンネルの出口");
    R = run_scene(&st, &c, &k, 1 / 2000.0, 150); show("夜（÷2000、足りなくて暗い）", R);
    CHECK(R.exp == 300 && R.gain == 100, "夜は露出30ms・ゲイン最大のはず（%d・%d）", R.exp, R.gain);

}

int main(void) {
    make_scene();
    struct ae_cfg c; ae_defaults(&c);
    const struct ae_cam k = { 1, 5000, 0, 100 };

    // ---- 測り方：決まった絵で平均と上位の値
    memset(img, 100, sizeof img);
    for (int j = 0; j < IH; j++) for (int i = 0; i < IW; i++) if ((i / 8 + j / 8) % 10 == 0) img[j * IW + i] = 250;  // 1割を250
    struct ae_stats s; ae_measure(img, IW, IW, IH, &c, &s);
    CHECK(s.n > 4000, "測った点が少ない %d", s.n);
    CHECK(fabsf(s.mean - 115) < 2, "平均 %.1f（115のはず）", s.mean);
    CHECK(s.hi == 250, "上位5%%の値 %.0f（250のはず）", s.hi);

    // ---- 場面の続き：屋内から出て、明るい日→とても明るい日→トンネル→出口→夜（白=255と、本物と同じ240）
    //      本物のELP（ゲインが2コマ早い）にゲインを2コマ遅らせて送る形と、前の模型（同じに遅れる）に同時に送る形
    white = 255; sequence(&c, &k);
    white = 240; sequence(&c, &k);
    struct ae_cfg c0 = c; c0.gain_delay = 0;
    lag_e = lag_g = 2; sequence(&c0, &k);

    // ---- 霧の林道（12/6）：露出が10ms・20ms・30msの刻みを何度もまたぐ
    {
        struct run R;
        lag_e = 3; lag_g = 1;
        R = fog("霧・ELP・同時に送る（前の版）", &c0, &k);
        CHECK(R.max_jump > 1.12f && R.jumps >= 3, "前の版の光る・沈むが模型で出ない（跳ね%.3f倍・%d回）。模型が本物と違う", R.max_jump, R.jumps);
        R = fog("霧・ELP・ゲインを2コマ遅らせる", &c, &k);
        CHECK(R.max_jump < 1.08f && R.jumps == 0, "霧で窓の明るさが跳ねた（%.3f倍・%d回）", R.max_jump, R.jumps);
        CHECK(R.mean > 80 && R.mean < 160, "霧の平均 %.1f", R.mean);
        lag_e = lag_g = 3;
        R = fog("霧・同じに遅れる模型・同時", &c0, &k);
        CHECK(R.max_jump < 1.08f && R.jumps == 0, "同じに遅れる模型で同時に送って跳ねた（%.3f倍・%d回）", R.max_jump, R.jumps);
        lag_e = 3; lag_g = 1;
    }

    struct ae_state st; struct run R;
    // ---- ゲインが無いカメラ、ちらつき合わせ無し
    struct ae_cam k2 = { 1, 5000, 0, 0 }; struct ae_cfg c2 = c; c2.flicker_hz = 0;
    ae_init(&st, &c2, &k2, 50);
    R = run_scene(&st, &c2, &k2, 1 / 10.0, 150); show("ゲイン無し・暗め（÷10）", R);
    CHECK(R.changes_last60 == 0 && R.gain == 0 && R.mean > 80 && R.mean < 140, "ゲイン無し");

    // ---- 設定ファイル
    struct ae_cfg p; ae_defaults(&p); char err[128];
    CHECK(ae_parse(&p, "# 注釈\nmode = camera\nroi = 0.1 0.2 0.9 0.6  # 窓\r\ntarget=100\n\nmax_ms = 20\n", err, sizeof err), "読めない：%s", err);
    CHECK(!p.own && p.roi[0] == .1f && p.roi[3] == .6f && p.target == 100 && p.max_ms == 20 && p.hi_target == 225, "読んだ値が違う");
    struct ae_cfg q = p;
    CHECK(!ae_parse(&q, "target = 300\n", err, sizeof err) && q.target == 100, "範囲の外を受け付けた");
    CHECK(!ae_parse(&q, "speed = 1\n", err, sizeof err), "知らない名前を受け付けた");
    CHECK(!ae_parse(&q, "roi = 0.5 0.5 0.4 0.9\n", err, sizeof err), "逆さのroiを受け付けた");
    CHECK(!ae_parse(&q, "mode = auto\n", err, sizeof err), "mode=autoを受け付けた");
    CHECK(ae_parse(&q, "gain_delay = 0\n", err, sizeof err) && q.gain_delay == 0, "gain_delay=0を読めない：%s", err);
    CHECK(!ae_parse(&q, "gain_delay = 1.5\n", err, sizeof err) && !ae_parse(&q, "gain_delay = 11\n", err, sizeof err), "gain_delayの範囲の外・端数を受け付けた");
    CHECK(p.gain_delay == 2, "gain_delayの既定が2でない（%d）", p.gain_delay);

    printf(fails ? "NG %d件\n" : "全部OK\n", fails);
    return fails != 0;
}
