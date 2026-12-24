"""惰性の計算（glide.py）の試験。python -m unittest test_glide"""
import json
import unittest
from pathlib import Path

import glide

PARITY = Path(__file__).resolve().parents[1] / 'dev' / 'parity' / 'glide.json'
TARGET = 25.32   # 2026-10-24の目標の平均


class CycleTest(unittest.TestCase):
    def test_by_hand(self):
        # 10〜11 km/hに惰性3秒＋加速1秒、11〜12に1＋1秒：6秒、平均 (10.5×4 + 11.5×2) / 6
        avg, seconds, metres = glide.cycle(((3, 1), (1, 1)), 12, 10)
        self.assertAlmostEqual(seconds, 6)
        self.assertAlmostEqual(avg, 65 / 6)
        self.assertAlmostEqual(metres, 65 / 3.6)

    def test_part_of_a_step_and_outside_the_table(self):
        avg, seconds, _ = glide.cycle(((3, 1), (1, 1)), 10.75, 10.25)
        self.assertAlmostEqual(seconds, 2)
        self.assertAlmostEqual(avg, 10.5)
        self.assertAlmostEqual(glide.cycle(((3, 1), (1, 1)), 14, 8)[1], 4 * 3 + 2 * 3)

    def test_no_cycle(self):
        for stop, restart in ((15, 15), (15, 20), (20, -1)):
            self.assertIsNone(glide.cycle(glide.MAJESTA, stop, restart))


class RestartTest(unittest.TestCase):
    def test_the_answer_gives_the_target_back(self):
        for stop in (34, 36, 38.5, 41):
            restart = glide.restart_for(glide.MAJESTA, stop, TARGET)
            self.assertAlmostEqual(glide.cycle(glide.MAJESTA, stop, restart)[0], TARGET, places=6)

    def test_the_analysis_of_the_practice(self):
        """2026-10-24夜の解析の3組。表の作り方の細部が違うので約0.3 km/h高く出るが、平均にすると0.2 km/h以内"""
        for stop, restart in ((38, 15.2), (36, 16.5), (40, 13.8)):
            self.assertAlmostEqual(glide.restart_for(glide.MAJESTA, stop, TARGET), restart, delta=0.4)
            self.assertAlmostEqual(glide.cycle(glide.MAJESTA, stop, restart)[0], TARGET, delta=0.2)

    def test_out_of_reach(self):
        for stop, target in ((38, 15.0), (38, 37.9), (11, 10.5), (9, 9)):
            self.assertIsNone(glide.restart_for(glide.MAJESTA, stop, target))


class TableTest(unittest.TestCase):
    def test_a_made_up_run_gives_its_own_table(self):
        """惰性2秒/(km/h)・加速0.5秒/(km/h)で9〜30 km/hを往復する走り → その表と平均が出る"""
        rows, t, v, down = [(0.0, 9.0, 0)], 0.0, 9.0, False
        for _ in range(4000):
            t, v = t + 0.1, v + (-0.05 if down else 0.2)
            down = True if v >= 30 else False if v <= 9 else down
            rows.append((round(t, 1), v, 1))
        table = glide.make_table(rows)
        for coast, power in table[5:15]:   # 山と谷のそば（ならしが効く所）は除く
            self.assertAlmostEqual(coast, 2.0, delta=0.05)
            self.assertAlmostEqual(power, 0.5, delta=0.05)
        for _, real, guess in glide.check(table, rows):
            self.assertAlmostEqual(guess, real, delta=0.3)

    def test_too_few_passes(self):
        with self.assertRaises(ValueError):
            glide.make_table([(i / 10, 20.0, 1) for i in range(50)])


@unittest.skipUnless(PARITY.is_file(), '見本はリポジトリの中だけにある')
class ParityTest(unittest.TestCase):
    def test_the_samples(self):
        data = json.loads(PARITY.read_text(encoding='utf-8'))
        self.assertEqual((data['first_kmh'], [tuple(r) for r in data['table']]), (glide.FIRST_KMH, list(glide.MAJESTA)))
        for c in data['cycles']:
            got = glide.cycle(glide.MAJESTA, c['stop'], c['restart'])
            if c['expect'] is None:
                self.assertIsNone(got)
            else:
                for a, b in zip(got, (c['expect'][k] for k in ('avg_kmh', 'seconds', 'metres'))):
                    self.assertAlmostEqual(a, b, places=5)
        for c in data['restarts']:
            got = glide.restart_for(glide.MAJESTA, c['stop'], c['target'])
            self.assertEqual(got is None, c['restart_kmh'] is None)
            if got is not None:
                self.assertAlmostEqual(got, c['restart_kmh'], places=5)


if __name__ == '__main__':
    unittest.main()
